"""Configuration requise de Scribo et vérification automatique du PC.

Valeurs fixées à partir des mesures sur la machine de référence (RTX 4080 SUPER 16 Go, Ryzen 7 7800X3D,
64 Go, docs/BENCHMARKS.md) :
  - Whisper large-v3 (float16) : quelques Go de VRAM pendant la transcription ;
  - LLM gemma4:12b (récap) : ~9,4 Go de VRAM avec 16 k de contexte ; FiveM ouvert en prend ~6 Go.
    Sous ~12 Go de VRAM, une partie du LLM passe sur le processeur : le récap devient bien plus lent ;
  - disque : modèles ≈ 9 Go + LLM ≈ 8 Go + Python/PyTorch ≈ 6 Go + réunions (FLAC ≈ 0,7 Go / heure).
Référence mesurée : réunion d'1 h -> transcription + récap en ~4-5 min sur la config recommandée.

Les mêmes valeurs sont recopiées dans installer/Installer Scribo.cmd (un test vérifie qu'elles concordent).
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

# (clé, libellé, minimum, recommandé, unité)
REQUIREMENTS = [
    ("vram_go", "Mémoire de la carte graphique NVIDIA (VRAM)", 8, 12, "Go"),
    ("ram_go", "Mémoire vive (RAM)", 16, 32, "Go"),
    ("coeurs", "Cœurs du processeur", 6, 8, "cœurs"),
    ("disque_go", "Espace disque libre", 35, 50, "Go"),
]
MIN_WINDOWS_BUILD = 19041      # Windows 10 version 2004 : capture audio par processus
MIN_CUDA = 12.6                # version CUDA que le pilote NVIDIA doit supporter (install.ps1)
TOLERANCE = 0.94               # une barrette de 16 Go est vue comme ~15,8 Go : 6 % de marge
REFERENCE = "RTX 4080 SUPER 16 Go, Ryzen 7 7800X3D, 64 Go : réunion d'1 h traitée en ~4-5 min"

CONSEQUENCES = {
    "vram_go": "le récap (IA) tournera en partie sur le processeur : nettement plus long, et la transcription "
               "peut manquer de mémoire (erreurs) si le jeu reste ouvert",
    "ram_go": "risque de ralentissements ou de plantage pendant le traitement, surtout avec le jeu ouvert",
    "coeurs": "traitement plus lent et jeu moins fluide pendant l'enregistrement",
    "disque_go": "les modèles d'IA risquent de ne pas pouvoir être installés, et les réunions prennent de la place",
}


def requirements_text(markdown: bool = True) -> str:
    """Tableau minimum / recommandé (page de téléchargement, README)."""
    rows = [("Système", "Windows 10 (2004) ou 11, 64 bits", "Windows 11"),
            ("Carte graphique", f"NVIDIA, pilote récent (CUDA ≥ {MIN_CUDA})", "NVIDIA RTX série 30/40/50")]
    rows += [(label, f"{mn} {u}", f"{rc} {u}" + (" (16 Go idéal pour garder le jeu ouvert)" if k == "vram_go" else "")
              + (" sur SSD" if k == "disque_go" else ""))
             for k, label, mn, rc, u in REQUIREMENTS]
    if not markdown:
        return "\n".join(f"- {a} : minimum {b} ; recommandé {c}" for a, b, c in rows)
    out = ["| | Minimum | Recommandé |", "|---|---|---|"] + [f"| {a} | {b} | {c} |" for a, b, c in rows]
    out += ["", f"Référence mesurée : {REFERENCE}. En dessous du recommandé, Scribo fonctionne mais le traitement "
                "après la réunion est plus long ; en dessous du minimum, il peut être très lent ou planter."]
    return "\n".join(out)


def detect(path: Path | str = ".") -> dict:
    """Caractéristiques du PC (valeurs None si non détectées)."""
    info: dict = {"windows_build": None, "gpu": None, "nvidia": False, "vram_go": None, "cuda": None,
                  "ram_go": None, "coeurs": None, "disque_go": None}
    if sys.platform == "win32":
        info["windows_build"] = sys.getwindowsversion().build
    try:
        import psutil

        info["ram_go"] = round(psutil.virtual_memory().total / 2**30, 1)
        info["coeurs"] = psutil.cpu_count(logical=False) or psutil.cpu_count()
    except Exception:
        pass
    try:
        info["disque_go"] = round(shutil.disk_usage(str(Path(path).resolve().anchor or path)).free / 2**30, 1)
    except Exception:
        pass
    try:
        import pynvml

        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        name = pynvml.nvmlDeviceGetName(h)
        info["gpu"] = name.decode() if isinstance(name, bytes) else name
        info["nvidia"] = True
        info["vram_go"] = round(pynvml.nvmlDeviceGetMemoryInfo(h).total / 2**30, 1)
        v = pynvml.nvmlSystemGetCudaDriverVersion()
        info["cuda"] = v // 1000 + (v % 1000) / 100
    except Exception:
        pass
    return info


def evaluate(info: dict) -> dict:
    """Niveau : « recommandee », « minimum », « insuffisante » ou « incompatible », + problèmes détaillés."""
    problems: list[dict] = []
    blocking = False
    if info.get("windows_build") is not None and info["windows_build"] < MIN_WINDOWS_BUILD:
        problems.append({"critere": "windows", "niveau": "incompatible",
                         "message": f"Windows trop ancien (build {info['windows_build']}, il faut Windows 10 2004 ou plus) : "
                                    "la capture du son du jeu est impossible"})
        blocking = True
    if not info.get("nvidia"):
        problems.append({"critere": "gpu", "niveau": "incompatible",
                         "message": "Aucune carte graphique NVIDIA détectée : la transcription et le récap ne peuvent pas "
                                    "fonctionner (ou de façon extrêmement lente)"})
        blocking = True
    elif info.get("cuda") is not None and info["cuda"] < MIN_CUDA:
        problems.append({"critere": "pilote", "niveau": "insuffisante",
                         "message": f"Pilote NVIDIA trop ancien (CUDA {info['cuda']}) : installez le dernier pilote"})
    below_min = below_reco = False
    for key, label, mn, rc, unit in REQUIREMENTS:
        val = info.get(key)
        if val is None or (key == "vram_go" and not info.get("nvidia")):
            continue
        if val < mn * TOLERANCE:
            below_min = True
            problems.append({"critere": key, "niveau": "insuffisante",
                             "message": f"{label} : {val} {unit} (minimum {mn}) — {CONSEQUENCES[key]}"})
        elif val < rc * TOLERANCE:
            below_reco = True
            problems.append({"critere": key, "niveau": "minimum",
                             "message": f"{label} : {val} {unit} (recommandé {rc}) — {CONSEQUENCES[key]}"})
    if blocking:
        level = "incompatible"
    elif below_min or any(p["niveau"] == "insuffisante" for p in problems):
        level = "insuffisante"
    elif below_reco:
        level = "minimum"
    else:
        level = "recommandee"
    summary = {
        "recommandee": "Votre PC atteint la configuration recommandée.",
        "minimum": "Votre PC atteint le minimum mais pas la configuration recommandée : Scribo fonctionne, "
                   "mais le traitement après la réunion (transcription, récap) sera plus long.",
        "insuffisante": "Votre PC est en dessous de la configuration minimum : les temps de traitement risquent d'être "
                        "très longs, et des erreurs (manque de mémoire) sont possibles.",
        "incompatible": "Votre PC ne permet pas de faire fonctionner Scribo correctement.",
    }[level]
    return {"niveau": level, "resume": summary, "problemes": problems, "pc": info}


def check(path: Path | str = ".") -> dict:
    return evaluate(detect(path))


def report(result: dict) -> str:
    pc = result["pc"]
    lines = [f"Carte graphique : {pc.get('gpu') or 'aucune NVIDIA'}" + (f" ({pc['vram_go']} Go)" if pc.get("vram_go") else ""),
             f"Mémoire vive : {pc.get('ram_go')} Go · Processeur : {pc.get('coeurs')} cœurs · "
             f"Disque libre : {pc.get('disque_go')} Go",
             "", result["resume"]]
    lines += [f"  - {p['message']}" for p in result["problemes"]]
    return "\n".join(lines)


if __name__ == "__main__":  # python -m rpma.sysreq
    print(report(check(Path(__file__).resolve().parent.parent)))
