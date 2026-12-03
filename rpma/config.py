"""Lecture de config.yaml, avec valeurs par défaut et accès par attributs."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import yaml

from .env import project_root

DEFAULTS: dict[str, Any] = {
    "general": {"dossier_reunions": "reunions", "dossier_knowledge": "knowledge",
                "dossier_donnees": "data", "nom_moi": "Moi",
                "modele_defaut": "compte_rendu_simple"},
    "audio": {
        "micro": {"peripherique": None, "api": "Windows WASAPI", "gain_db": 0},
        "application": {"cible": "teams", "profils": {
            "teams": {"libelle": "Microsoft Teams", "motifs": [r"^ms-teams\.exe$", r"^Teams\.exe$"]},
            "zoom": {"libelle": "Zoom", "motifs": [r"^Zoom\.exe$"]},
            "discord": {"libelle": "Discord", "motifs": [r"^Discord(PTB|Canary)?\.exe$"]},
        }, "frequence": 48000, "canaux": 2, "reconnexion_auto": True},
        "format_brut": "flac",
    },
    "asr": {
        "modele_final": "large-v3", "device": "cuda",
        "compute_type": "float16", "langue": "fr",
        "final": {"beam_size": 5, "batch_size": 16},
        "vad": {"seuil": 0.5, "duree_min_parole_ms": 250, "duree_min_silence_ms": 400},
        "prompt": {"max_tokens": 200},
    },
    "lexique": {"correction_floue": True, "seuil_flou": 90, "seuil_flou_phonetique": 80,
                "correction_llm": True},
    "rag": {"modele_embeddings": "BAAI/bge-m3", "device": "auto", "taille_morceau": 900,
            "recouvrement": 150, "nb_resultats": 5, "surveiller": True},
    "locuteurs": {"diarisation_modele": "pyannote/speaker-diarization-community-1",
                  "empreinte": "speechbrain", "seuil_similarite": 0.45, "seuil_fort": 0.62,
                  "nb_min": None, "nb_max": 12, "duree_inscription_s": 20, "normaliser": True,
                  "debruitage": False, "apprentissage_renommage": True},
    "llm": {"hote": "http://127.0.0.1:11434", "modele": "qwen3:14b", "contexte": 16384, "contexte_long": 32768,
            "temperature": 0.2, "max_jetons_sortie": 4096, "taille_morceau": 5000, "decharger_asr": True, "keep_alive": "5m"},
    "interface": {"hote": "127.0.0.1", "port": 7860, "fenetre": True, "ouvrir_navigateur": True,
                  "raccourci_demarrer_arreter": "ctrl+alt+n", "raccourci_pause": "ctrl+alt+p",
                  "bip": True, "langue": "fr", "presentiel": False, "micro_prefere": None,
                  "application_preferee": None},
    "mises_a_jour": {"actives": True, "depot": "etomit/Scribo"},
    "performance": {"surveiller": True, "intervalle_s": 2, "priorite_basse": True, "threads_cpu": 4},
}


class Section(dict):
    """dict accessible en attributs : cfg.asr.final.beam_size."""

    def __getattr__(self, item: str) -> Any:
        try:
            v = self[item]
        except KeyError as e:
            raise AttributeError(item) from e
        return Section(v) if isinstance(v, dict) and not isinstance(v, Section) else v

    def __setattr__(self, key: str, value: Any) -> None:
        self[key] = value


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config(Section):
    root: Path

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        root = project_root()
        p = Path(path) if path else root / "config.yaml"
        data = {}
        if p.exists():
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        cfg = cls(_deep_section(_merge(DEFAULTS, data)))
        dict.__setattr__(cfg, "root", p.parent.resolve() if p.exists() else root)
        return cfg

    # Chemins absolus utiles
    def path(self, key: str) -> Path:
        rel = self["general"][key]
        p = Path(rel)
        return p if p.is_absolute() else (self.root / p)

    @property
    def knowledge_dir(self) -> Path:
        return self.path("dossier_knowledge")

    @property
    def meetings_dir(self) -> Path:
        return self.path("dossier_reunions")

    @property
    def data_dir(self) -> Path:
        return self.path("dossier_donnees")

    @property
    def native_dir(self) -> Path:
        return self.root / "native" / "bin"


def _deep_section(d: dict) -> Section:
    return Section({k: (_deep_section(v) if isinstance(v, dict) else v) for k, v in d.items()})


def write_config_values(root: Path, section: str, values: dict) -> bool:
    """Écrit des clés de `section` dans config.yaml en gardant commentaires et mise en forme.

    Une clé absente est ajoutée en tête de section ; False (rien d'écrit) si la section n'existe pas."""
    p = Path(root) / "config.yaml"
    txt = p.read_text(encoding="utf-8")
    m = re.search(rf"(?ms)^{section}:\n(.*?)(?=^\S|\Z)", txt)
    if not m:
        return False
    block = m.group(1)
    for key, val in values.items():
        line = f"  {key}: {val}"
        block, n = re.subn(rf"(?m)^  {key}:.*$", lambda _: line, block, count=1)
        if not n:
            block = line + "\n" + block
    p.write_text(txt[:m.start(1)] + block + txt[m.end(1):], encoding="utf-8")
    return True
