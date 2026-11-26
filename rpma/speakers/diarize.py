"""Diarisation de la piste application avec pyannote.audio (GPU)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)
RATE = 16000


@dataclass
class Turn:
    start: float
    end: float
    speaker: str


class Diarizer:
    def __init__(self, model: str, hf_token: str | None, device: str = "cuda"):
        self.model_name = model
        self.hf_token = hf_token
        self.device = device
        self._pipeline = None

    def load(self) -> "Diarizer":
        if self._pipeline is not None:
            return self
        import torch
        from pyannote.audio import Pipeline

        try:
            pipe = Pipeline.from_pretrained(self.model_name, token=self.hf_token)
        except TypeError:  # pyannote 3.x
            pipe = Pipeline.from_pretrained(self.model_name, use_auth_token=self.hf_token)
        if pipe is None:
            raise RuntimeError(
                f"Impossible de charger {self.model_name}. Avez-vous accepté les conditions du modèle "
                "sur huggingface.co et saisi votre jeton (install.ps1 -Token) ?")
        if self.device.startswith("cuda") and torch.cuda.is_available():
            pipe.to(torch.device(self.device))
        self._pipeline = pipe
        return self

    def unload(self) -> None:
        self._pipeline = None
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def run(self, audio16k: np.ndarray, min_speakers: int | None = None, max_speakers: int | None = None,
            ) -> tuple[list[Turn], dict[str, np.ndarray]]:
        """Retourne (tours de parole sans chevauchement, {locuteur: embedding pyannote})."""
        import torch

        self.load()
        wav = torch.from_numpy(audio16k).float().unsqueeze(0)
        kwargs = {}
        if min_speakers:
            kwargs["min_speakers"] = int(min_speakers)
        if max_speakers:
            kwargs["max_speakers"] = int(max_speakers)
        out = self._pipeline({"waveform": wav, "sample_rate": RATE}, **kwargs)
        # pyannote 4 : DiarizeOutput ; pyannote 3 : Annotation
        ann = getattr(out, "exclusive_speaker_diarization", None) or getattr(out, "speaker_diarization", None) or out
        turns = [Turn(float(seg.start), float(seg.end), str(spk))
                 for seg, _, spk in ann.itertracks(yield_label=True)]
        embs: dict[str, np.ndarray] = {}
        speaker_embs = getattr(out, "speaker_embeddings", None)
        if speaker_embs is not None:
            labels = list(getattr(out, "speaker_diarization", ann).labels())
            for i, lab in enumerate(labels):
                if i < len(speaker_embs):
                    embs[str(lab)] = np.asarray(speaker_embs[i], dtype=np.float32)
        turns.sort(key=lambda t: t.start)
        return turns, embs


def cluster_audio(audio16k: np.ndarray, turns: list[Turn], speaker: str, max_seconds: float = 40.0,
                  min_turn: float = 0.8) -> np.ndarray:
    """Concatène les plus longs tours d'un locuteur (pour calculer son empreinte)."""
    mine = sorted((t for t in turns if t.speaker == speaker and t.end - t.start >= min_turn),
                  key=lambda t: t.end - t.start, reverse=True)
    if not mine:
        mine = [t for t in turns if t.speaker == speaker]
    pieces, total = [], 0.0
    for t in mine:
        s, e = int(t.start * RATE), int(t.end * RATE)
        pieces.append(audio16k[s:e])
        total += t.end - t.start
        if total >= max_seconds:
            break
    return np.concatenate(pieces) if pieces else np.zeros(0, np.float32)
