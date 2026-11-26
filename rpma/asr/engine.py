"""Moteur Whisper (faster-whisper / CTranslate2) : chargement, transcription, déchargement."""

from __future__ import annotations

import gc
import logging
import re
import threading
from dataclasses import dataclass, field

import numpy as np

log = logging.getLogger(__name__)

# Hallucinations classiques de Whisper en français sur du silence / de la musique.
HALLUCINATIONS = [
    r"sous-?titr(es|age|é)", r"amara\.org", r"merci d'avoir regardé", r"abonnez-vous",
    r"st' ?501", r"radio-canada", r"n'oubliez pas de vous abonner", r"à bientôt sur",
    r"^\W*(merci|merci\.)\W*$", r"^\W*\.\.\.\W*$", r"transcription (réalisée|faite) par",
]
_HALLU_RX = re.compile("|".join(HALLUCINATIONS), re.IGNORECASE)


def is_hallucination(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    if _HALLU_RX.search(t):
        return True
    # répétition pathologique (« le le le le le… »)
    words = t.lower().split()
    if len(words) >= 8 and len(set(words)) <= 2:
        return True
    return False


@dataclass
class Word:
    start: float
    end: float
    text: str
    prob: float = 1.0


@dataclass
class AsrSegment:
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    avg_logprob: float = 0.0
    no_speech_prob: float = 0.0


class WhisperEngine:
    def __init__(self, model: str, device: str = "cuda", compute_type: str = "float16",
                 cpu_threads: int = 4, download_root: str | None = None):
        self.model_name = model
        self.device = device
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads
        self.download_root = download_root
        self._model = None
        self._batched = None
        self._lock = threading.Lock()

    # -- cycle de vie -----------------------------------------------------------
    def load(self) -> "WhisperEngine":
        if self._model is not None:
            return self
        from faster_whisper import WhisperModel

        device, ctype = self.device, self.compute_type
        if device == "cuda" and not cuda_available():
            log.warning("CUDA indisponible pour CTranslate2 : repli sur CPU (int8), ce sera lent.")
            device, ctype = "cpu", "int8"
        log.info("Chargement Whisper %s (%s, %s)…", self.model_name, device, ctype)
        self._model = WhisperModel(self.model_name, device=device, compute_type=ctype,
                                   cpu_threads=self.cpu_threads, download_root=self.download_root)
        self.device, self.compute_type = device, ctype
        return self

    def unload(self) -> None:
        with self._lock:
            self._model = None
            self._batched = None
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def count_tokens(self, text: str) -> int:
        """Nombre de jetons Whisper (pour respecter le budget du prompt)."""
        self.load()
        try:
            return len(self._model.hf_tokenizer.encode(" " + text).ids)
        except Exception:
            return max(1, len(text) // 3)

    # -- transcription courte (direct) --------------------------------------------
    def transcribe_chunk(self, audio: np.ndarray, language: str = "fr", beam_size: int = 1,
                         initial_prompt: str | None = None, hotwords: str | None = None) -> str:
        self.load()
        with self._lock:
            segments, _info = self._model.transcribe(
                audio, language=language, beam_size=beam_size, best_of=1,
                vad_filter=False, condition_on_previous_text=False,
                initial_prompt=initial_prompt or None, hotwords=hotwords or None,
                without_timestamps=True, temperature=[0.0, 0.2, 0.4],
                no_speech_threshold=0.6, log_prob_threshold=-1.0,
            )
            texts = []
            for s in segments:
                if s.no_speech_prob > 0.8 and s.avg_logprob < -0.8:
                    continue
                texts.append(s.text.strip())
        text = " ".join(t for t in texts if t).strip()
        return "" if is_hallucination(text) else text

    # -- transcription complète (passe finale) ------------------------------------
    def transcribe_full(self, audio: np.ndarray, language: str = "fr", beam_size: int = 5,
                        batch_size: int = 16, initial_prompt: str | None = None,
                        hotwords: str | None = None, vad: dict | None = None,
                        progress=None) -> list[AsrSegment]:
        """Transcription horodatée au mot, avec VAD Silero intégré."""
        self.load()
        from faster_whisper.vad import VadOptions

        vad = vad or {}
        vad_opts = VadOptions(threshold=vad.get("seuil", 0.5),
                              min_speech_duration_ms=vad.get("duree_min_parole_ms", 250),
                              min_silence_duration_ms=vad.get("duree_min_silence_ms", 400),
                              speech_pad_ms=200)
        kwargs = dict(language=language, beam_size=beam_size, word_timestamps=True,
                      initial_prompt=initial_prompt or None, hotwords=hotwords or None,
                      vad_filter=True, vad_parameters=vad_opts, condition_on_previous_text=False,
                      temperature=[0.0, 0.2, 0.4, 0.6])
        with self._lock:
            if batch_size and batch_size > 1 and self.device == "cuda":
                from faster_whisper import BatchedInferencePipeline

                if self._batched is None:
                    self._batched = BatchedInferencePipeline(model=self._model)
                segments, info = self._batched.transcribe(audio, batch_size=batch_size, **kwargs)
            else:
                segments, info = self._model.transcribe(audio, **kwargs)
            out: list[AsrSegment] = []
            total = max(1e-6, len(audio) / 16000)
            for s in segments:
                text = s.text.strip()
                if is_hallucination(text):
                    continue
                words = [Word(w.start, w.end, w.word, w.probability) for w in (s.words or [])]
                out.append(AsrSegment(s.start, s.end, text, words, s.avg_logprob, s.no_speech_prob))
                if progress:
                    progress(min(1.0, s.end / total))
        return out


def cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False
