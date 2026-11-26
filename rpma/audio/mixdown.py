"""Version d'écoute d'une réunion : MP3 mono qui mélange la piste micro et la piste application.

Les pistes brutes (FLAC, 48 kHz) restent la référence pour la transcription ; ce MP3 sert
seulement à réécouter la réunion dans l'interface (lecteur, extraits de voix des intervenants).

- Chaque piste est ramenée à un niveau de parole comparable (le micro est souvent bien plus fort
  ou plus faible que le chat vocal du jeu), gain limité à +20 dB / -20 dB.
- Traitement par blocs de 10 s : une réunion d'une heure ne charge pas des Go en mémoire.
- 24 kHz mono : largement suffisant pour la voix (~30 Mo par heure).
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import soundfile as sf

try:
    import soxr
except Exception:  # pragma: no cover
    soxr = None

log = logging.getLogger(__name__)

OUT_RATE = 24000
TARGET_DBFS = -20.0
BLOCK_S = 10.0


def _blocks(path: Path, block_s: float = BLOCK_S):
    """Blocs mono float32 ; s'arrête proprement sur un FLAC non finalisé."""
    with sf.SoundFile(str(path)) as f:
        n = int(f.samplerate * block_s)
        while True:
            try:
                b = f.read(n, dtype="float32", always_2d=True)
            except (RuntimeError, sf.LibsndfileError):
                return
            if len(b) == 0:
                return
            yield b.mean(axis=1), f.samplerate


def speech_gain(path: Path) -> float:
    """Gain qui amène le niveau de parole (90e centile des RMS sur 50 ms) à -20 dBFS."""
    rms = []
    for mono, rate in _blocks(path):
        w = max(1, int(rate * 0.05))
        k = len(mono) // w
        if k:
            rms.append(np.sqrt(np.mean(mono[:k * w].reshape(k, w) ** 2, axis=1)))
    if not rms:
        return 1.0
    r = np.concatenate(rms)
    active = r[r > 10 ** (-60 / 20)]
    if len(active) < 10:
        return 1.0          # piste (quasi) muette : on n'amplifie pas le bruit
    level = float(np.percentile(active, 90))
    gain_db = float(np.clip(TARGET_DBFS - 20 * np.log10(level + 1e-12), -20.0, 20.0))
    return 10 ** (gain_db / 20)


def make_mp3(meeting_dir: Path, force: bool = False) -> Path | None:
    meeting_dir = Path(meeting_dir)
    out = meeting_dir / "audio" / "reunion.mp3"
    if out.exists() and not force:
        return out
    tracks = [p for p in (meeting_dir / "audio").glob("*.*")
              if p.suffix.lower() in (".flac", ".wav") and p.stem in ("micro", "application")]
    if not tracks:
        return None
    gains = {p: speech_gain(p) for p in tracks}
    gens = {p: _blocks(p) for p in tracks}
    rs = {}
    tmp = out.with_suffix(".tmp.mp3")
    with sf.SoundFile(str(tmp), "w", samplerate=OUT_RATE, channels=1, format="MP3",
                      subtype="MPEG_LAYER_III") as w:
        pending = {p: np.zeros(0, np.float32) for p in tracks}
        done = set()
        while len(done) < len(tracks):
            for p in tracks:
                if p in done:
                    continue
                try:
                    mono, rate = next(gens[p])
                except StopIteration:
                    done.add(p)
                    continue
                if rate != OUT_RATE:
                    if soxr is not None:
                        if p not in rs:
                            rs[p] = soxr.ResampleStream(rate, OUT_RATE, 1, dtype="float32", quality="HQ")
                        mono = rs[p].resample_chunk(mono)
                    else:
                        idx = np.linspace(0, len(mono) - 1, int(len(mono) * OUT_RATE / rate))
                        mono = np.interp(idx, np.arange(len(mono)), mono).astype(np.float32)
                pending[p] = np.concatenate([pending[p], mono * gains[p]])
            # on écrit ce que toutes les pistes encore actives ont en commun
            active = [p for p in tracks if p not in done or len(pending[p])]
            if not active:
                break
            n = min(len(pending[p]) for p in active) if len(done) == 0 else max(len(pending[p]) for p in active)
            if n == 0:
                continue
            mix = np.zeros(n, np.float32)
            for p in active:
                seg = pending[p][:n]
                mix[:len(seg)] += seg
                pending[p] = pending[p][len(seg):]
            w.write(np.clip(mix, -0.99, 0.99))
    tmp.replace(out)
    log.info("Version d'écoute : %s (%.1f Mo)", out.name, out.stat().st_size / 2**20)
    return out
