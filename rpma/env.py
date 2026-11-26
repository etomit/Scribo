"""Préparation de l'environnement d'exécution, à importer AVANT toute autre bibliothèque.

- coupe toute télémétrie (Hugging Face, pyannote, etc.) ;
- passe Hugging Face en mode hors ligne une fois les modèles téléchargés
  (aucune donnée ne sort de la machine) ;
- sous Windows, ajoute les dossiers de DLL CUDA/cuDNN (torch, paquets nvidia-*)
  au chemin de recherche pour que CTranslate2 (faster-whisper) les trouve.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

_DONE = False


def setup(offline: bool | None = None) -> None:
    """Configure les variables d'environnement. Idempotent."""
    global _DONE
    if _DONE:
        return
    _DONE = True

    # Pas de télémétrie, jamais.
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("DO_NOT_TRACK", "1")
    os.environ.setdefault("PYANNOTE_METRICS_ENABLED", "false")
    os.environ.setdefault("OTEL_SDK_DISABLED", "true")
    os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    # Avertissements de liens symboliques HF sous Windows (sans mode développeur).
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

    # Mode hors ligne : activé par start.ps1 (RPMA_OFFLINE=1). install.ps1 le
    # désactive pour pouvoir télécharger les modèles.
    if offline is None:
        offline = os.environ.get("RPMA_OFFLINE", "0") == "1"
    if offline:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"

    # Cache des modèles dans le dossier du projet (portable, facile à purger).
    root = project_root()
    os.environ.setdefault("HF_HOME", str(root / "models" / "hf"))

    if sys.platform == "win32":
        _add_windows_dll_dirs()


def project_root() -> Path:
    """Racine du projet (dossier contenant config.yaml)."""
    env = os.environ.get("RPMA_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent


_CUDA_DLL_RE = re.compile(rb"(cublas(?:Lt)?64_\d+\.dll|cudnn\w*64_\d+\.dll)", re.IGNORECASE)


def required_cuda_dlls(dll_bytes: bytes) -> set[str]:
    """Noms des DLL cuBLAS/cuDNN cités dans le binaire d'une DLL (ex. ctranslate2.dll)."""
    return {m.decode("ascii").lower() for m in _CUDA_DLL_RE.findall(dll_bytes)}


def missing_ctranslate2_cuda_dlls() -> list[str]:
    """DLL CUDA requises par CTranslate2 mais impossibles à charger (Windows).

    `ctranslate2.get_cuda_device_count()` réussit même sans cuBLAS : l'erreur
    « cublas64_12.dll is not found » n'apparaît qu'à la première transcription.
    On lit donc les noms des DLL dans ctranslate2.dll et on essaie de les charger.
    Exemple réel : CTranslate2 4.9 (CUDA 12) avec PyTorch cu132 (DLL CUDA 13).
    """
    if sys.platform != "win32":
        return []
    import ctypes
    import importlib.util

    setup()
    spec = importlib.util.find_spec("ctranslate2")
    if spec is None or not spec.submodule_search_locations:
        return []
    pkg = Path(next(iter(spec.submodule_search_locations)))
    needed: set[str] = set()
    for dll in pkg.glob("*.dll"):
        if dll.name.lower().startswith("ctranslate2"):
            needed |= required_cuda_dlls(dll.read_bytes())
    missing = []
    for name in sorted(needed):
        try:
            ctypes.WinDLL(name)
        except OSError:
            missing.append(name)
    return missing


def _add_windows_dll_dirs() -> None:
    """Rend visibles les DLL CUDA/cuDNN embarquées par torch et les paquets nvidia-*.

    CTranslate2 a besoin de cublas64_*.dll et cudnn*_9.dll. Elles sont fournies par
    la roue torch (torch/lib) et/ou par les paquets pip nvidia-cublas-cu*/nvidia-cudnn-cu*.
    """
    candidates: list[Path] = []
    for p in sys.path:
        sp = Path(p)
        if not sp.is_dir() or sp.name.lower() != "site-packages":
            continue
        candidates.append(sp / "torch" / "lib")
        nvidia = sp / "nvidia"
        if nvidia.is_dir():
            for sub in nvidia.iterdir():
                for d in ("bin", "lib"):
                    candidates.append(sub / d)
        candidates.append(sp / "ctranslate2")
    seen = set()
    path_parts = []
    for c in candidates:
        if c.is_dir() and c not in seen:
            seen.add(c)
            try:
                os.add_dll_directory(str(c))  # type: ignore[attr-defined]
            except (OSError, AttributeError):
                pass
            path_parts.append(str(c))
    if path_parts:
        os.environ["PATH"] = os.pathsep.join(path_parts + [os.environ.get("PATH", "")])
