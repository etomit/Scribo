"""Vérifie que SEUL le processus ciblé est capté (critère : un son de navigateur/musique n'apparaît pas).

    python tools\\test_isolation.py                 # cible = config (FiveM), doit être lancé
    python tools\\test_isolation.py --cible discord

Principe :
  1. un processus « intrus » joue un bip de 1 kHz sur la sortie par défaut (comme un navigateur) ;
  2. on capture en parallèle (a) le processus intrus lui-même et (b) la cible ;
  3. le bip doit être bien présent en (a) — preuve que la capture marche — et atténué d'au moins
     40 dB en (b) (niveaux absolus en dBFS).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rpma import env  # noqa: E402

env.setup()

from rpma.audio.proccap import ProcessCapture, find_helper  # noqa: E402
from rpma.audio.processes import resolve_target  # noqa: E402
from rpma.config import Config  # noqa: E402

TONE_HZ = 1000
PLAYER = r"""
import numpy as np, sounddevice as sd, time
sr = 48000
t = np.arange(int(sr * 8)) / sr
sd.play((0.3 * np.sin(2 * np.pi * 1000 * t)).astype("float32"), sr)
sd.wait()
"""


def tone_level_dbfs(audio: np.ndarray, rate: int) -> float:
    """Niveau ABSOLU (dBFS) de la raie à 1 kHz.

    On compare des niveaux absolus et non un rapport à la médiane du spectre : si la cible
    joue un son très pur (ou rien), la médiane est quasi nulle et le moindre résidu
    numérique paraîtrait « 20 dB au-dessus du bruit » (faux échec constaté sur la machine cible).
    """
    if len(audio) < rate:
        return -200.0
    mono = audio.mean(axis=1) if audio.ndim > 1 else audio
    win = np.hanning(len(mono))
    spec = np.abs(np.fft.rfft(mono * win)) / (win.sum() / 2)
    freqs = np.fft.rfftfreq(len(mono), 1 / rate)
    band = (freqs > TONE_HZ - 20) & (freqs < TONE_HZ + 20)
    return float(20 * np.log10(spec[band].max() + 1e-12))


def isolation_ok(intruder_dbfs: float, target_dbfs: float, min_rejection_db: float = 40.0) -> bool:
    """Le bip est bien capté chez l'intrus (> -40 dBFS) et atténué d'au moins 40 dB chez la cible."""
    return intruder_dbfs > -40.0 and intruder_dbfs - target_dbfs >= min_rejection_db


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cible", default=None)
    args = ap.parse_args()
    cfg = Config.load()
    app = cfg.audio.application
    helper = find_helper(cfg.native_dir)
    pid, label = resolve_target(args.cible or app.cible, dict(app.profils))
    if pid is None:
        print(f"Lancez d'abord {label}.")
        return 1
    player = subprocess.Popen([sys.executable, "-c", PLAYER])
    time.sleep(0.5)
    buf_t, buf_i = [], []
    cap_t = ProcessCapture(helper, pid, 48000, 2, on_audio=lambda f, t: buf_t.append(f))
    cap_i = ProcessCapture(helper, player.pid, 48000, 2, on_audio=lambda f, t: buf_i.append(f))
    cap_t.start()
    cap_i.start()
    time.sleep(6)
    cap_t.stop()
    cap_i.stop()
    player.wait(timeout=10)
    a_t = np.concatenate(buf_t) if buf_t else np.zeros((0, 2))
    a_i = np.concatenate(buf_i) if buf_i else np.zeros((0, 2))
    lt, li = tone_level_dbfs(a_t, 48000), tone_level_dbfs(a_i, 48000)
    print(f"Bip 1 kHz dans la capture de l'intrus : {li:6.1f} dBFS (attendu > -40 : la capture marche)")
    print(f"Bip 1 kHz dans la capture de {label} : {lt:6.1f} dBFS (réjection {li - lt:5.1f} dB, attendu ≥ 40)")
    ok = isolation_ok(li, lt)
    print("RÉSULTAT :", "OK — seul le processus ciblé est capté." if ok else "ÉCHEC — voir README, Dépannage.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
