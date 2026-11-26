"""Index vectoriel local des documents de référence (bge-m3 + LanceDB).

- réindexation incrémentale : seuls les fichiers modifiés (empreinte SHA-1) sont recalculés ;
- le lexique est aussi indexé (une entrée par terme / code) pour que la relecture LLM
  retrouve les définitions ;
- repli numpy si LanceDB n'est pas disponible (corpus de quelques centaines de morceaux).
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .extract import SUPPORTED, chunk_text, extract_text

log = logging.getLogger(__name__)
TABLE = "documents"


@dataclass
class Hit:
    text: str
    source: str
    score: float


class Embedder:
    def __init__(self, model: str = "BAAI/bge-m3", device: str = "cpu"):
        self.model_name, self.device = model, device
        self._m = None

    def load(self):
        if self._m is None:
            from sentence_transformers import SentenceTransformer

            dev = self.device
            if dev == "auto":
                dev = "cpu"
            if dev.startswith("cuda"):
                try:
                    import torch

                    if not torch.cuda.is_available():
                        dev = "cpu"
                except Exception:
                    dev = "cpu"
            kwargs = {}
            if dev.startswith("cuda"):
                kwargs["model_kwargs"] = {"torch_dtype": "float16"}
            try:
                self._m = SentenceTransformer(self.model_name, device=dev, **kwargs)
            except TypeError:
                self._m = SentenceTransformer(self.model_name, device=dev)
        return self._m

    def encode(self, texts: list[str]) -> np.ndarray:
        m = self.load()
        v = m.encode(texts, batch_size=16, normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(v, dtype=np.float32)

    def unload(self):
        self._m = None


class DocIndex:
    def __init__(self, knowledge_dir: Path, data_dir: Path, embedder: Embedder,
                 chunk_size: int = 900, overlap: int = 150):
        self.kdir = Path(knowledge_dir)
        self.docs_dir = self.kdir / "docs"
        self.dir = Path(data_dir) / "index"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.dir / "manifest.json"
        self.embedder = embedder
        self.chunk_size, self.overlap = chunk_size, overlap
        self._lock = threading.RLock()
        self._db = None
        self._np_store: dict | None = None
        try:
            import lancedb

            self._db = lancedb.connect(str(self.dir / "lancedb"))
        except Exception as e:  # pragma: no cover
            log.warning("LanceDB indisponible (%s) : index numpy de repli", e)

    # -------------------------------------------------------------------- sources
    def _sources(self, lexicon=None) -> dict[str, tuple[str, list[str]]]:
        """{source: (empreinte, morceaux)} pour tous les documents + le lexique."""
        out: dict[str, tuple[str, list[str]]] = {}
        if self.docs_dir.exists():
            for p in sorted(self.docs_dir.rglob("*")):
                if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.startswith((".", "~")):
                    digest = hashlib.sha1(p.read_bytes()).hexdigest()
                    out[str(p.relative_to(self.kdir)).replace("\\", "/")] = (digest, [])
        if lexicon is not None:
            lines = []
            for t in lexicon.terms:
                if t.definition:
                    lines.append(f"{t.canonique} ({t.categorie}) : {t.definition}")
            for c in lexicon.codes:
                lines.append(f"Code radio {c.code} : {c.signification}")
            for a in lexicon.agents:
                lines.append(f"Agent {a.nom}, matricule {a.matricule}, {a.grade} {a.service} {a.unite}".strip())
            blob = "\n".join(lines)
            out["lexique.yaml"] = (hashlib.sha1(blob.encode()).hexdigest(), ["\n".join(lines[i:i + 8]) for i in range(0, len(lines), 8)])
        return out

    def _manifest(self) -> dict:
        if self.manifest_path.exists():
            try:
                return json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        return {}

    # -------------------------------------------------------------------- build
    def update(self, lexicon=None, force: bool = False) -> dict:
        """Réindexe ce qui a changé. Retourne un résumé {ajoutés, supprimés, inchangés}."""
        with self._lock:
            sources = self._sources(lexicon)
            manifest = {} if force else self._manifest()
            changed = [s for s, (d, _) in sources.items() if manifest.get(s) != d]
            removed = [s for s in manifest if s not in sources]
            if not changed and not removed and self._has_table():
                return {"ajoutes": 0, "supprimes": 0, "inchanges": len(sources)}
            rows = []
            for s in changed:
                digest, chunks = sources[s]
                if not chunks:
                    try:
                        chunks = chunk_text(extract_text(self.kdir / s), self.chunk_size, self.overlap)
                    except Exception as e:
                        log.warning("Lecture impossible de %s : %s", s, e)
                        continue
                if chunks:
                    vecs = self.embedder.encode(chunks)
                    for i, (c, v) in enumerate(zip(chunks, vecs)):
                        rows.append({"vector": v.tolist(), "text": c, "source": s, "chunk": i})
            self._write(rows, delete_sources=set(changed) | set(removed), rebuild=force)
            manifest = {s: d for s, (d, _) in sources.items()}
            self.manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
            log.info("Index : %d morceaux ajoutés, %d sources supprimées", len(rows), len(removed))
            return {"ajoutes": len(changed), "supprimes": len(removed), "morceaux": len(rows),
                    "inchanges": len(sources) - len(changed)}

    def _has_table(self) -> bool:
        if self._db is not None:
            try:
                return TABLE in self._db.table_names()
            except Exception:
                return False
        return (self.dir / "store.npz").exists()

    def _write(self, rows: list[dict], delete_sources: set[str], rebuild: bool) -> None:
        if self._db is not None:
            exists = self._has_table()
            if rebuild or not exists:
                if rows:
                    self._db.create_table(TABLE, data=rows, mode="overwrite")
                elif exists:
                    self._db.drop_table(TABLE)
                return
            tbl = self._db.open_table(TABLE)
            for s in delete_sources:
                tbl.delete("source = '" + s.replace("'", "''") + "'")
            if rows:
                tbl.add(rows)
            return
        store = self._load_np()
        keep = [i for i, s in enumerate(store["source"]) if s not in delete_sources] if not rebuild else []
        vec = [store["vector"][i] for i in keep] + [np.asarray(r["vector"], np.float32) for r in rows]
        text = [store["text"][i] for i in keep] + [r["text"] for r in rows]
        source = [store["source"][i] for i in keep] + [r["source"] for r in rows]
        self._np_store = {"vector": vec, "text": text, "source": source}
        np.savez(self.dir / "store.npz", vector=np.array(vec, dtype=np.float32) if vec else np.zeros((0, 1)),
                 text=np.array(text, dtype=object), source=np.array(source, dtype=object))

    def _load_np(self) -> dict:
        if self._np_store is None:
            p = self.dir / "store.npz"
            if p.exists():
                d = np.load(p, allow_pickle=True)
                self._np_store = {"vector": list(d["vector"]), "text": list(d["text"]), "source": list(d["source"])}
            else:
                self._np_store = {"vector": [], "text": [], "source": []}
        return self._np_store

    # -------------------------------------------------------------------- search
    def search(self, query: str, k: int = 5) -> list[Hit]:
        if not query.strip():
            return []
        with self._lock:
            if not self._has_table():
                return []
            q = self.embedder.encode([query])[0]
            if self._db is not None:
                tbl = self._db.open_table(TABLE)
                res = tbl.search(q.tolist()).metric("cosine").limit(k).to_list()
                return [Hit(r["text"], r["source"], 1.0 - float(r.get("_distance", 0.0))) for r in res]
            store = self._load_np()
            if not store["vector"]:
                return []
            M = np.vstack(store["vector"])
            scores = M @ q
            idx = np.argsort(-scores)[:k]
            return [Hit(store["text"][i], store["source"][i], float(scores[i])) for i in idx]

    def stats(self) -> dict:
        m = self._manifest()
        return {"sources": sorted(m), "nb_sources": len(m)}
