"""Stockage des empreintes vocales des agents (knowledge/voix/<matricule>_<moteur>.npy)."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

import numpy as np

from .embedder import l2norm


def _safe(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", name).strip("_") or "agent"


class VoiceStore:
    """Une empreinte par agent et par moteur, avec un compteur d'échantillons
    (pour la moyenne pondérée lors des mises à jour)."""

    def __init__(self, knowledge_dir: Path, backend: str):
        self.dir = Path(knowledge_dir) / "voix"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.backend = backend
        self._lock = threading.Lock()
        self._meta_path = self.dir / "index.json"

    def _meta(self) -> dict:
        if self._meta_path.exists():
            try:
                return json.loads(self._meta_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return {}
        return {}

    def _save_meta(self, meta: dict) -> None:
        self._meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def path_for(self, agent_id: str) -> Path:
        return self.dir / f"{_safe(agent_id)}_{self.backend}.npy"

    def get(self, agent_id: str) -> np.ndarray | None:
        p = self.path_for(agent_id)
        return np.load(p) if p.exists() else None

    def all(self) -> dict[str, np.ndarray]:
        out = {}
        meta = self._meta()
        for agent_id, m in meta.items():
            if self.backend in m.get("moteurs", {}):
                v = self.get(agent_id)
                if v is not None:
                    out[agent_id] = v
        return out

    def count(self, agent_id: str) -> int:
        return int(self._meta().get(agent_id, {}).get("moteurs", {}).get(self.backend, {}).get("n", 0))

    def set(self, agent_id: str, emb: np.ndarray, seconds: float = 0.0, replace: bool = True) -> Path:
        """Enregistre (ou fusionne) l'empreinte d'un agent."""
        with self._lock:
            meta = self._meta()
            entry = meta.setdefault(agent_id, {"moteurs": {}})
            m = entry["moteurs"].setdefault(self.backend, {"n": 0, "secondes": 0.0})
            old = self.get(agent_id)
            if old is not None and not replace and old.shape == emb.shape:
                n = max(1, m["n"])
                emb = l2norm((old * n + emb) / (n + 1))
                m["n"] = n + 1
            else:
                m["n"] = 1
                m["secondes"] = 0.0
            m["secondes"] = float(m.get("secondes", 0.0)) + float(seconds)
            p = self.path_for(agent_id)
            np.save(p, l2norm(emb).astype(np.float32))
            self._save_meta(meta)
            return p

    def delete(self, agent_id: str) -> None:
        with self._lock:
            meta = self._meta()
            meta.pop(agent_id, None)
            self._save_meta(meta)
            for p in self.dir.glob(f"{_safe(agent_id)}_*.npy"):
                p.unlink(missing_ok=True)
