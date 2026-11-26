"""Découpage en continu du flux 16 kHz en énoncés (VAD Silero) pour le direct.

Fonctionnement : on accumule l'audio et, toutes les ~250 ms, on relance la VAD sur
la fenêtre courante (quelques secondes, donc quelques dizaines de ms de CPU).
  - silence final ≥ `end_silence_s`  -> énoncé terminé, envoyé à Whisper ;
  - énoncé plus long que `max_len_s` -> découpe forcée sur la dernière pause ;
  - sinon, toutes les `partial_interval_s` -> transcription provisoire (affichage grisé).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

import numpy as np

RATE = 16000


@dataclass
class Utterance:
    track: str
    start: float      # secondes depuis le début de la réunion
    end: float
    audio: np.ndarray
    partial: bool = False
    uid: int = 0


class StreamSegmenter:
    def __init__(self, track: str, on_utterance: Callable[[Utterance], None],
                 on_partial: Callable[[Utterance], None] | None = None,
                 threshold: float = 0.5, min_speech_ms: int = 250, min_silence_ms: int = 300,
                 end_silence_s: float = 0.6, max_len_s: float = 8.0, partial_interval_s: float = 2.0,
                 analyze_every_s: float = 0.25, vad_fn=None):
        self.track = track
        self.on_utterance = on_utterance
        self.on_partial = on_partial
        self.threshold = threshold
        self.min_speech_ms = min_speech_ms
        self.min_silence_ms = min_silence_ms
        self.end_silence_s = end_silence_s
        self.max_len_s = max_len_s
        self.partial_interval_s = partial_interval_s
        self.analyze_every = int(analyze_every_s * RATE)
        self._vad = vad_fn or self._default_vad
        self._buf = np.zeros(0, np.float32)
        self._buf_t0 = 0.0          # instant (s) du premier échantillon du tampon
        self._since_analysis = 0
        self._last_partial_t = 0.0
        self._uid = 0
        self._cur_uid = None
        self._lock = threading.Lock()

    # VAD par défaut : Silero intégré à faster-whisper (ONNX, CPU)
    def _default_vad(self, audio: np.ndarray) -> list[tuple[int, int]]:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        opts = VadOptions(threshold=self.threshold, min_speech_duration_ms=self.min_speech_ms,
                          min_silence_duration_ms=self.min_silence_ms, speech_pad_ms=80)
        return [(s["start"], s["end"]) for s in get_speech_timestamps(audio, opts)]

    def feed(self, audio: np.ndarray, t_start: float | None = None) -> None:
        with self._lock:
            if len(self._buf) == 0 and t_start is not None:
                self._buf_t0 = t_start
            self._buf = np.concatenate([self._buf, audio.astype(np.float32, copy=False)])
            self._since_analysis += len(audio)
            if self._since_analysis >= self.analyze_every:
                self._since_analysis = 0
                self._analyze()

    def flush(self) -> None:
        """Fin de réunion : émet l'énoncé en cours éventuel."""
        with self._lock:
            speech = self._vad(self._buf) if len(self._buf) > RATE // 4 else []
            if speech:
                self._emit(speech[0][0], speech[-1][1])
            self._buf = np.zeros(0, np.float32)

    # ------------------------------------------------------------------------------
    def _analyze(self) -> None:
        buf = self._buf
        speech = self._vad(buf)
        if not speech:
            # aucun mot : on ne garde que la dernière demi-seconde (début de phrase possible)
            keep = RATE // 2
            if len(buf) > keep:
                self._drop(len(buf) - keep)
            self._cur_uid = None
            return

        first_start = speech[0][0]
        if first_start > RATE:  # plus d'1 s de silence en tête : on l'enlève
            self._drop(first_start - RATE // 5)
            speech = [(s - (first_start - RATE // 5), e - (first_start - RATE // 5)) for s, e in speech]
            buf = self._buf

        last_end = speech[-1][1]
        trailing = (len(buf) - last_end) / RATE
        length = (last_end - speech[0][0]) / RATE

        if trailing >= self.end_silence_s:
            self._emit(speech[0][0], last_end)
            return
        if length >= self.max_len_s:
            # découpe sur la plus longue pause interne, sinon à la fin du dernier segment terminé
            cut = None
            if len(speech) > 1:
                gaps = [(speech[i + 1][0] - speech[i][1], i) for i in range(len(speech) - 1)]
                gap, i = max(gaps)
                if gap >= RATE * 0.15:
                    cut = speech[i][1]
            if cut is None:
                cut = min(len(buf), speech[0][0] + int(self.max_len_s * RATE))
            self._emit(speech[0][0], cut)
            return

        # transcription provisoire
        if self.on_partial and self.partial_interval_s > 0 and length >= 1.0:
            now = self._buf_t0 + len(buf) / RATE
            if now - self._last_partial_t >= self.partial_interval_s:
                self._last_partial_t = now
                if self._cur_uid is None:
                    self._uid += 1
                    self._cur_uid = self._uid
                s0 = speech[0][0]
                self.on_partial(Utterance(self.track, self._buf_t0 + s0 / RATE, self._buf_t0 + len(buf) / RATE,
                                          buf[s0:].copy(), partial=True, uid=self._cur_uid))

    def _emit(self, s: int, e: int) -> None:
        pad = int(0.15 * RATE)
        s2, e2 = max(0, s - pad), min(len(self._buf), e + pad)
        audio = self._buf[s2:e2].copy()
        if self._cur_uid is None:
            self._uid += 1
            self._cur_uid = self._uid
        utt = Utterance(self.track, self._buf_t0 + s2 / RATE, self._buf_t0 + e2 / RATE, audio, uid=self._cur_uid)
        self._cur_uid = None
        self._drop(e)
        self.on_utterance(utt)

    def _drop(self, n: int) -> None:
        n = max(0, min(n, len(self._buf)))
        self._buf = self._buf[n:]
        self._buf_t0 += n / RATE
