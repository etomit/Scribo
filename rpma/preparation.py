"""Préparation d'un entretien (moteur « trame ») AVANT l'enregistrement.

Le recruteur colle la fiche du candidat, l'IA prépare les questions ; le résultat (éventuellement retouché
dans l'interface) est gardé comme brouillon dans data/preparation_en_cours.json, puis rattaché à la
réunion au démarrage de l'enregistrement (reunions/<date>/preparation.json). À la fin, les réponses
sont écrites dans CETTE trame préparée.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from .trame_html import sanitize

log = logging.getLogger(__name__)


def _draft_path(services) -> Path:
    p = services.cfg.data_dir
    p.mkdir(parents=True, exist_ok=True)
    return p / "preparation_en_cours.json"


def _read(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def load_draft(services) -> dict:
    return _read(_draft_path(services))


def save_draft(services, modele: str, fiche: str, html: str, candidat: str = "") -> dict:
    d = {"modele": modele, "fiche": fiche, "html": sanitize(html), "candidat": candidat.strip(),
         "maj": datetime.now().isoformat(timespec="seconds")}
    _draft_path(services).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


def clear_draft(services) -> None:
    _draft_path(services).unlink(missing_ok=True)


def attach_to_meeting(services, meeting_dir: Path, modele: str) -> bool:
    """Copie le brouillon dans la réunion s'il correspond au modèle choisi. Retourne True si rattaché."""
    d = load_draft(services)
    if not d or d.get("modele") != modele or not d.get("html"):
        return False
    (Path(meeting_dir) / "preparation.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    clear_draft(services)
    return True


def load_for_meeting(meeting_dir: Path) -> dict:
    return _read(Path(meeting_dir) / "preparation.json")


def reference_docs(services, fiche: str, k: int = 4) -> str:
    """Extraits des documents du service utiles pour les questions (RAG local)."""
    try:
        rag = services.rag(busy=False)
        rag.update(services.lexicon)
        hits = []
        for q in (fiche[:1500], "Organisation, procédures, compétences et règles internes à connaître pour un candidat"):
            hits += rag.search(q, k=k)
        rag.embedder.unload()
    except Exception as e:
        log.warning("Documents indisponibles pour la préparation : %s", e)
        return ""
    seen, out = set(), []
    for h in sorted(hits, key=lambda h: -h.score):
        key = h.text[:80]
        if key in seen:
            continue
        seen.add(key)
        out.append(f"(source : {Path(h.source).stem})\n{h.text[:700]}")
    return "\n\n".join(out[: 2 * k])


def prepare(services, modele: str, fiche: str, candidat: str = "") -> dict:
    """Génère les questions personnalisées (LLM local) et enregistre le brouillon."""
    from .llm.trame import prepare_questions

    t = services.template_for(modele)
    if t.moteur != "trame":
        raise ValueError(f"Le modèle « {t.nom} » n'a pas de trame à préparer.")
    llm = services.llm()
    if not llm.available():
        raise RuntimeError("Ollama n'est pas lancé : impossible de préparer les questions.")
    docs = reference_docs(services, fiche) if t.documents else ""
    try:
        res = prepare_questions(t, t.trame_html, fiche, llm, docs)
    finally:
        llm.unload_async()
    d = save_draft(services, t.id, fiche, res["html"], candidat)
    return {**d, "remplis": res["remplis"], "a_remplir": res["a_remplir"], "duree_s": llm.last_stats.get("duree_s")}
