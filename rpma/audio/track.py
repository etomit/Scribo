"""Piste audio horodatée : écriture du brut + flux 16 kHz mono pour l'ASR.

Chaque source (micro, application) pousse des blocs (échantillons, horodatage
`time.perf_counter()` du premier échantillon). La piste :
  - place les blocs sur une ligne de temps commune (t=0 = début de réunion),
    en comblant les trous par du silence (le loopback par processus n'envoie
    rien quand le jeu est muet) — les deux pistes restent donc synchronisées ;
  - écrit le brut (FLAC/WAV, fréquence native) dans un thread dédié ;
  - rééchantillonne en 16 kHz mono (soxr, flux continu) pour la VAD et Whisper.
"""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

try:
    import soxr
except Exception:  # pragma: no cover
    soxr = None

log = logging.getLogger(__name__)

ASR_RATE = 16000


@dataclass
class TrackInfo:
    name: str          # "micro" | "application"
    rate: int
    channels: int


class Resampler:
    """Rééchantillonnage en flux continu vers 16 kHz mono."""

    def __init__(self, in_rate: int, out_rate: int = ASR_RATE):
        self.in_rate, self.out_rate = in_rate, out_rate
        self._rs = soxr.ResampleStream(in_rate, out_rate, 1, dtype="float32", quality="HQ") \
            if (soxr and in_rate != out_rate) else None

    def process(self, mono: np.ndarray, last: bool = False) -> np.ndarray:
        if self.in_rate == self.out_rate:
            return mono.astype(np.float32, copy=False)
        if self._rs is not None:
            return self._rs.resample_chunk(mono.astype(np.float32, copy=False), last=last)
        # repli (qualité moindre) : interpolation linéaire
        n_out = int(round(len(mono) * self.out_rate / self.in_rate))
        if n_out <= 0:
            return np.zeros(0, np.float32)
        x = np.linspace(0, len(mono) - 1, n_out)
        return np.interp(x, np.arange(len(mono)), mono).astype(np.float32)


class Track:
    """Piste horodatée (thread-safe) — voir docstring du module."""

    # Écart toléré entre horodatage annoncé et position courante avant d'insérer du silence
    GAP_TOLERANCE_S = 0.08

    def __init__(self, info: TrackInfo, t0: float, raw_path: Path | None,
                 on_audio16k: Callable[[np.ndarray, float], None] | None = None,
                 gain_db: float = 0.0):
        self.info = info
        self.t0 = t0                     # perf_counter() au début de la réunion
        self.raw_path = raw_path
        self.on_audio16k = on_audio16k
        self.gain = float(10 ** (gain_db / 20.0)) if gain_db else 1.0
        self._pos = 0                    # nb d'échantillons (fréquence native) écrits
        self._resampler = Resampler(info.rate)
        self._pos16 = 0
        self._paused = False
        self._lock = threading.Lock()
        self._q: queue.Queue = queue.Queue(maxsize=2000)
        self._writer = None
        self._thread = None
        self.level = 0.0                 # niveau RMS récent (VU-mètre de l'interface)
        # Un vrai micro a toujours un bruit de fond : des zéros EXACTS pendant des secondes signifient
        # que Windows bloque l'accès (Confidentialité > Microphone), pas un silence de la pièce.
        self.signal_seen = False
        if raw_path is not None:
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            fmt = "FLAC" if raw_path.suffix.lower() == ".flac" else "WAV"
            self._writer = sf.SoundFile(str(raw_path), "w", samplerate=info.rate,
                                        channels=info.channels, subtype="PCM_16", format=fmt)
            self._thread = threading.Thread(target=self._write_loop, name=f"write-{info.name}", daemon=True)
            self._thread.start()

    # -- contrôle ----------------------------------------------------------------
    def pause(self, paused: bool) -> None:
        self._paused = paused

    @property
    def duration_s(self) -> float:
        return self._pos / self.info.rate

    # -- entrée ------------------------------------------------------------------
    def push(self, frames: np.ndarray, t_first: float | None) -> None:
        """frames : (n, canaux) float32 [-1, 1] ; t_first : perf_counter du 1er échantillon."""
        if frames.ndim == 1:
            frames = frames[:, None]
        if self.gain != 1.0:
            frames = np.clip(frames * self.gain, -1.0, 1.0)
        with self._lock:
            if self._paused:
                # en pause : on avance la ligne de temps sans rien enregistrer
                if t_first is not None:
                    self._pos = max(self._pos, int((t_first - self.t0) * self.info.rate) + len(frames))
                return
            if t_first is not None:
                expected = int(round((t_first - self.t0) * self.info.rate))
                gap = expected - self._pos
                if gap > self.GAP_TOLERANCE_S * self.info.rate:
                    self._emit(np.zeros((gap, self.info.channels), np.float32), real=False)
                elif expected < 0:
                    # bloc commencé avant t0 : on coupe le début
                    cut = min(len(frames), -expected)
                    frames = frames[cut:]
            if len(frames):
                self._emit(frames.astype(np.float32, copy=False))

    def _emit(self, frames: np.ndarray, real: bool = True) -> None:
        self._pos += len(frames)
        if real and not self.signal_seen and np.any(frames):
            self.signal_seen = True
        if self._writer is not None:
            try:
                self._q.put_nowait(frames)
            except queue.Full:
                pass  # ne jamais bloquer le thread audio
        mono = frames.mean(axis=1) if frames.shape[1] > 1 else frames[:, 0]
        if len(mono):
            self.level = float(np.sqrt(np.mean(mono[-min(len(mono), 4800):] ** 2)))
        if self.on_audio16k is None:
            return  # enregistrement seul : pas de flux 16 kHz (la passe finale relit le fichier brut)
        out = self._resampler.process(mono)
        if len(out):
            t_start = self._pos16 / ASR_RATE
            self._pos16 += len(out)
            self.on_audio16k(out, t_start)

    def _write_loop(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                break
            try:
                self._writer.write(item)
            except Exception:
                pass

    def close(self, end_time: float | None = None) -> None:
        """Termine la piste ; si end_time est donné, complète par du silence jusqu'à cette date."""
        with self._lock:
            if end_time is not None:
                target = int((end_time - self.t0) * self.info.rate)
                if target > self._pos:
                    self._emit(np.zeros((target - self._pos, self.info.channels), np.float32), real=False)
        if self._thread is not None:
            self._q.put(None)
            self._thread.join(timeout=10)
        if self._writer is not None:
            self._writer.close()
            self._writer = None


def read_track(path: Path) -> tuple[np.ndarray, int]:
    """Lit une piste brute, y compris un FLAC non finalisé (interface fermée pendant l'enregistrement).

    Sans finalisation, l'en-tête annonce une longueur absurde (2^63 trames) : sf.read tente
    d'allouer un tableau géant, et la lecture échoue sur la dernière trame. On lit alors par
    petits blocs (0,1 s) jusqu'à l'erreur : au plus 0,1 s perdue en fin de piste.
    """
    try:
        return sf.read(str(path), dtype="float32", always_2d=True)
    except (ValueError, MemoryError, RuntimeError, sf.LibsndfileError) as e:
        log.warning("%s : fichier non finalisé (%s), lecture de secours par blocs", path.name, e)
    blocks: list[np.ndarray] = []
    with sf.SoundFile(str(path)) as f:
        rate, step = f.samplerate, max(1, f.samplerate // 10)
        try:
            while True:
                b = f.read(step, dtype="float32", always_2d=True)
                if len(b) == 0:
                    break
                blocks.append(b)
        except (RuntimeError, sf.LibsndfileError):
            pass
        channels = f.channels
    data = np.concatenate(blocks) if blocks else np.zeros((0, channels), np.float32)
    log.warning("%s : %.1f s récupérées", path.name, len(data) / rate)
    return data, rate


def load_track_16k(path: Path) -> np.ndarray:
    """Charge une piste brute et la convertit en 16 kHz mono float32."""
    data, rate = read_track(Path(path))
    mono = data.mean(axis=1)
    if rate != ASR_RATE:
        if soxr is not None:
            mono = soxr.resample(mono, rate, ASR_RATE, quality="HQ")
        else:
            mono = Resampler(rate).process(mono)
    return mono.astype(np.float32)
