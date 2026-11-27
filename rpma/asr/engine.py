"""Moteur Whisper (faster-whisper / CTranslate2) : chargement, transcription, déchargement."""

from __future__ import annotations

import gc
import logging
import re
import threading
import time
from dataclasses import dataclass, field

import numpy as np

log = logging.getLogger(__name__)

# Mémoire de carte graphique EN PLUS du modèle chargé, au plus haut, selon la taille de lot de la passe finale
# (Whisper large-v3 float16, RTX 4080 SUPER, extraits de 5 min ; docs/BENCHMARKS.md, 27/11/2026), arrondie au-dessus.
BATCH_VRAM_GO = {16: 6.6, 8: 4.6, 4: 3.3, 2: 1.7}


def silence_cuts(audio: np.ndarray, chunk_s: float = 180.0, search_s: float = 15.0, rate: int = 16000) -> list[int]:
    """Bornes (en échantillons) de tranches d'environ `chunk_s` secondes, chacune coupée au moment le plus calme
    (énergie la plus basse sur 0,5 s) à ± `search_s` secondes de la cible : on ne coupe pas au milieu d'un mot."""
    n = len(audio)
    if n <= (chunk_s + search_s) * rate:
        return [0, n]
    hop = rate // 10                                    # trames de 0,1 s
    frames = n // hop
    energy = np.sqrt(np.mean(audio[:frames * hop].astype(np.float32).reshape(frames, hop) ** 2, axis=1))
    smooth = np.convolve(energy, np.ones(5) / 5, mode="same")
    cuts = [0]
    t = chunk_s
    while (t + search_s) * rate < n:
        lo, hi = int((t - search_s) * 10), min(frames, int((t + search_s) * 10))
        k = lo + int(np.argmin(smooth[lo:hi]))
        cuts.append(k * hop)
        t = k / 10 + chunk_s
    cuts.append(n)
    return cuts

# Hallucinations classiques de Whisper en français sur du silence / de la musique.
HALLUCINATIONS = [
    r"sous-?titr(es|age|é)", r"amara\.org", r"merci d'avoir regardé", r"abonnez-vous",
    r"st' ?501", r"radio-canada", r"n'oubliez pas de vous abonner", r"à bientôt sur",
    r"^\W*(merci|merci\.)\W*$", r"^\W*\.\.\.\W*$", r"transcription (réalisée|faite) par",
]
_HALLU_RX = re.compile("|".join(HALLUCINATIONS), re.IGNORECASE)


def is_hallucination(text: str) -> bool:
    t = text.strip()
    if not t or _HALLU_RX.search(t):
        return True
    # répétition pathologique (« le le le le le… »)
    words = t.lower().split()
    return len(words) >= 8 and len(set(words)) <= 2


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
        free_cuda_cache()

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

    # -- transcription complète (passe finale) ------------------------------------
    def fit_batch(self, wanted: int, margin_go: float = 0.4) -> int:
        """Taille de lot qui tient dans la mémoire LIBRE de la carte (à appeler une fois le modèle chargé).

        Si la carte est presque pleine (jeu resté ouvert), le pilote NVIDIA déborde en silence dans la mémoire
        vive : rien ne plante, mais la transcription devient 10 à 20 fois plus lente (mesuré : 1,2× le temps réel
        au lieu de 26×). Mieux vaut des lots plus petits, qui tiennent dans la carte."""
        if self.device != "cuda" or not wanted or wanted <= 1:
            return wanted
        try:
            import torch

            free_go = torch.cuda.mem_get_info()[0] / 2**30
        except Exception:
            return wanted
        for b in sorted(BATCH_VRAM_GO, reverse=True):
            if b <= wanted and free_go >= BATCH_VRAM_GO[b] + margin_go:
                return b
        return 1

    def transcribe_adaptive(self, audio: np.ndarray, batch_size: int = 16, chunk_s: float = 180.0,
                            slow_rtf: float = 4.0, progress=None, **kwargs) -> tuple[list[AsrSegment], list[int]]:
        """Passe finale par tranches (~3 min, coupées dans les silences), lot réévalué à chaque tranche.

        Un jeu resté ouvert prend de la mémoire de carte en cours de route : la mémoire libre est remesurée avant
        chaque tranche, et une tranche anormalement lente (débordement en mémoire vive : moins de `slow_rtf` fois
        le temps réel) divise le lot par deux pour la suite. Retourne (segments, lots utilisés)."""
        bounds = silence_cuts(audio, chunk_s)
        total = max(1e-6, len(audio) / 16000)
        cap = batch_size
        out: list[AsrSegment] = []
        used: list[int] = []
        for a, e in zip(bounds, bounds[1:]):
            piece = audio[a:e]
            off, dur = a / 16000, (e - a) / 16000
            b = min(cap, self.fit_batch(batch_size))
            t0 = time.perf_counter()
            segs = self.transcribe_full(
                piece, batch_size=b, **kwargs,
                progress=(lambda f, off=off, dur=dur: progress(min(1.0, (off + f * dur) / total))) if progress else None)
            dt = time.perf_counter() - t0
            if b > 1 and dt > 0 and dur / dt < slow_rtf:
                cap = max(1, b // 2)
                log.warning("Transcription lente (%.1f× le temps réel, lots de %d) : carte graphique saturée, "
                            "lots de %d pour la suite", dur / dt, b, cap)
            used.append(b)
            for s in segs:
                out.append(AsrSegment(s.start + off, s.end + off, s.text,
                                      [Word(w.start + off, w.end + off, w.text, w.prob) for w in s.words],
                                      s.avg_logprob, s.no_speech_prob))
        if progress:
            progress(1.0)
        return out, used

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


def free_cuda_cache() -> None:
    """Rend au pilote la VRAM libérée par PyTorch (après déchargement d'un modèle)."""
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False
