"""Moteur « parties » : rédaction libre définie par un modèle (titre + consigne par partie, grille de critères).

Exemple : entretien d'embauche RP d'une heure, avec en sortie « Partie 1 — Déroulé » et « Partie 2 — Avis »,
plus une grille (motivation, connaissance des SOP…) notée et justifiée.

Stratégie selon la longueur :
  - transcription qui tient dans le contexte du LLM -> rédaction DIRECTE sur la transcription complète
    (meilleure vue d'ensemble, indispensable pour un avis) ;
  - sinon -> 1) prise de notes horodatées par morceau, classées par partie / critère ;
             2) rédaction finale à partir de toutes les notes.
Garde-fous : rien d'inventé, chaque appréciation s'appuie sur des passages (horodatage), « non évaluable »
quand la transcription ne permet pas de juger, incertitudes listées à part.
"""

from __future__ import annotations

import json
import logging

from .client import OllamaClient, estimate_tokens
from .summarizer import format_transcript, split_segments

log = logging.getLogger(__name__)

NIVEAUX = ["très bon", "bon", "moyen", "insuffisant", "non évaluable"]

REGLES = """Règles impératives :
- Écris en français, de façon claire et factuelle.
- Appuie-toi UNIQUEMENT sur la transcription. N'invente rien : ni propos, ni nom, ni chiffre, ni fait.
- Chaque appréciation doit s'appuyer sur ce qui a été dit, avec l'horodatage [HH:MM:SS] du passage.
- Si la transcription ne permet pas de juger un point, dis-le (« non évaluable », « non abordé »).
- Les personnes sont désignées par le nom figurant avant les « : » dans la transcription.
- La transcription est automatique : un mot absurde est probablement une erreur de reconnaissance ;
  ne fonde pas un jugement dessus et signale-le dans « incertitudes »."""


def task_block(t) -> str:
    """Description de ce qu'il faut produire (identique pour la prise de notes et la rédaction)."""
    L = ["CE QU'IL FAUT PRODUIRE :"]
    for i, p in enumerate(t.parties, 1):
        L.append(f"{i}. « {p.titre} » : {p.consigne or 'à rédiger.'}")
    if t.criteres:
        L.append("GRILLE D'ÉVALUATION (un niveau parmi : " + ", ".join(NIVEAUX) + ", avec justification) :")
        L += [f"- {c}" for c in t.criteres]
    return "\n".join(L)


def _head(t) -> str:
    ctx = t.contexte or "Tu analyses la transcription d'un échange enregistré."
    return ctx + ("\n" + t.roles if t.roles else "")


def _rules(t) -> str:
    return REGLES + ("\n" + t.consignes if t.consignes else "")


def notes_system(t) -> str:
    return (_head(t) + "\nTu lis UN MORCEAU d'une longue transcription horodatée et tu prends des notes qui serviront "
            "ensuite à rédiger le document demandé. Note les faits, propos et comportements utiles, chacun rattaché "
            "à une partie (ou à un critère de la grille), avec son horodatage. Notes courtes, style télégraphique, "
            "citations exactes si elles sont parlantes.\n" + _rules(t))


def final_system(t) -> str:
    return (_head(t) + "\nRédige le document demandé, partie par partie, en respectant chaque consigne. "
            "Donne aussi un titre court (2 à 8 mots).\n" + _rules(t))


def notes_schema(t) -> dict:
    cibles = [p.titre for p in t.parties] + list(t.criteres)
    return {"type": "object", "properties": {"notes": {"type": "array", "items": {"type": "object", "properties": {
        "pour": {"type": "string", "enum": cibles}, "note": {"type": "string"}, "moment": {"type": "string"}},
        "required": ["pour", "note", "moment"]}}}, "required": ["notes"]}


def final_schema(t) -> dict:
    props = {
        "titre": {"type": "string"},
        "parties": {"type": "array", "items": {"type": "object", "properties": {
            "titre": {"type": "string", "enum": [p.titre for p in t.parties]}, "texte": {"type": "string"}},
            "required": ["titre", "texte"]}},
        "incertitudes": {"type": "array", "items": {"type": "string"}},
    }
    req = ["titre", "parties", "incertitudes"]
    if t.criteres:
        props["grille"] = {"type": "array", "items": {"type": "object", "properties": {
            "critere": {"type": "string", "enum": list(t.criteres)},
            "niveau": {"type": "string", "enum": NIVEAUX},
            "justification": {"type": "string"}}, "required": ["critere", "niveau", "justification"]}}
        req.append("grille")
    return {"type": "object", "properties": props, "required": req}


def make_parts(segments: list[dict], llm: OllamaClient, t, participants_txt: str = "", chunk_tokens: int = 5000,
               progress=None) -> dict:
    if not segments:
        return clean_parts({"titre": t.nom, "parties": [], "incertitudes": ["Aucune parole détectée."]}, t)
    head = (f"PARTICIPANTS :\n{participants_txt}\n\n" if participants_txt else "") + task_block(t)
    transcript = format_transcript(segments)
    # budget : la moitié du contexte pour la transcription, le reste pour les consignes et la réponse
    budget = max(2000, int(llm.num_ctx * 0.55) - estimate_tokens(final_system(t) + head))
    if estimate_tokens(transcript) <= budget:
        res = llm.chat_json(final_system(t), f"{head}\n\nTRANSCRIPTION :\n{transcript}", final_schema(t))
        log.info("Modèle « %s » : rédaction directe (%s)", t.nom, llm.last_stats)
        if progress:
            progress(1.0)
        return clean_parts(res, t, mode="direct")

    chunks = split_segments(segments, chunk_tokens)
    notes: list[dict] = []
    for i, ch in enumerate(chunks):
        r = llm.chat_json(notes_system(t), f"{head}\n\nMORCEAU {i + 1}/{len(chunks)} de la transcription :\n"
                          f"{format_transcript(ch)}", notes_schema(t))
        notes += [n for n in (r.get("notes") or []) if isinstance(n, dict) and n.get("note")]
        log.info("Modèle « %s » : notes %d/%d (%s)", t.nom, i + 1, len(chunks), llm.last_stats)
        if progress:
            progress((i + 1) / (len(chunks) + 1))
    blob = json.dumps(notes, ensure_ascii=False)
    res = llm.chat_json(final_system(t), f"{head}\n\nNOTES PRISES SUR TOUTE LA DURÉE (dans l'ordre) :\n{blob}",
                        final_schema(t))
    if progress:
        progress(1.0)
    out = clean_parts(res, t, mode=f"notes ({len(chunks)} morceaux)")
    out["_notes"] = notes
    return out


def clean_parts(r: dict, t, mode: str = "") -> dict:
    """Remet les parties dans l'ordre du modèle ; une partie absente est signalée, pas inventée."""
    got = {}
    for p in r.get("parties") or []:
        if isinstance(p, dict) and p.get("titre"):
            got[str(p["titre"]).strip()] = str(p.get("texte") or "").strip()
    parties = [{"titre": p.titre, "texte": got.get(p.titre) or "_Non renseigné par l'IA._"} for p in t.parties]
    grille = []
    by_c = {str(g.get("critere", "")).strip(): g for g in (r.get("grille") or []) if isinstance(g, dict)}
    for c in t.criteres:
        g = by_c.get(c) or {}
        niveau = str(g.get("niveau", "")).strip().lower()
        grille.append({"critere": c, "niveau": niveau if niveau in NIVEAUX else "non évaluable",
                       "justification": str(g.get("justification") or "").strip() or "Non abordé."})
    inc = [str(x).strip() for x in (r.get("incertitudes") or []) if str(x).strip()]
    return {"titre": str(r.get("titre") or t.nom).strip(), "parties": parties, "grille": grille,
            "incertitudes": inc, "mode": mode}


def render_parts(res: dict, t, date_txt: str = "") -> str:
    """Markdown compatible Discord (gras, listes, pas de tableau) et Google Docs."""
    L = [f"**{res.get('titre') or t.nom}**" + (f" — {date_txt}" if date_txt else ""), ""]
    for p in res.get("parties", []):
        L += [f"**{p['titre']}**", p["texte"], ""]
    if res.get("grille"):
        L.append("**Grille d'évaluation**")
        L += [f"- **{g['critere']}** ({g['niveau']}) : {g['justification']}" for g in res["grille"]]
        L.append("")
    if res.get("incertitudes"):
        L.append("**À vérifier**")
        L += [f"- {x}" for x in res["incertitudes"]]
        L.append("")
    L.append("_Proposition générée par l'IA locale à partir de la transcription : à relire avant diffusion._")
    return "\n".join(L).strip() + "\n"
