"""Moteur « trame » : document à trous rempli en deux temps (ex. entretien d'embauche RP).

  1. AVANT l'entretien — préparation : à partir de la fiche du candidat (copier-coller) et des documents
     du service (RAG), l'IA écrit les questions et mises en situation personnalisées aux emplacements
     « [VOTRE QUESTION] » / « [VOTRE MISE EN SITUATION] ». Les questions déjà écrites (obligatoires)
     sont conservées. Le recruteur peut retoucher le résultat avant de commencer.
  2. APRÈS l'entretien — réponses : à partir de la transcription, l'IA écrit la réponse du candidat à
     chaque question, à l'emplacement « [LA REPONSE DU CANDIDAT] » qui suit la question.

L'IA ne renvoie que le texte de chaque emplacement (JSON numéroté) : la trame HTML — couleurs, gras,
emojis — est remplie par rpma/trame_html.py sans être réécrite.
"""

from __future__ import annotations

import logging
import re

from ..trame_html import Slot, Trame, emphasize
from .client import OllamaClient, estimate_tokens
from .summarizer import fmt_ts, split_segments

log = logging.getLogger(__name__)

CONSIGNES_QUESTIONS = """- Personnalise les questions à partir du profil fourni (expériences, motivations).
- Questions ouvertes, qui laissent la personne s'exprimer et expliquer ses choix.
- Creuse les zones floues du profil."""


CONSIGNES_REPONSES = """- Les réponses sont recopiées MOT POUR MOT depuis la transcription, hésitations comprises (« euh », « … »,
  répétitions) : tu n'écris aucun texte, tu indiques seulement les NUMÉROS des passages [n°] qui vont dans chaque
  emplacement. Ne résume pas, ne reformule pas. Un passage plein d'hésitations reste une réponse : garde-le.
- « reponse » : les passages du CANDIDAT qui répondent à la question, dans l'ordre.
- RELANCES : pendant une réponse, les recruteurs posent souvent des questions complémentaires (« vous pouvez
  préciser ? », « et pourquoi ? »). Tant qu'on reste sur le sujet de la question, ce n'est PAS la question
  suivante : mets-les dans « relances » de la MÊME question (« question » = passage du recruteur qui relance,
  « reponse » = passages du candidat qui y répondent). Elles seront écrites « matricule - relance : » puis la
  réponse à la ligne. On ne passe à la question suivante de la trame que lorsque son sujet est abordé.
- Emplacement de question non préparée (questions supplémentaires…) : « question » = le passage du recruteur
  qui pose une question qui ne figure nulle part ailleurs dans la trame ; sinon rien.
- Question prévue mais pas posée : listes vides (le document affichera « Question non posée. »)."""


REGLES = """Règles impératives :
- Écris en français. Vouvoiement pour les questions posées au candidat.
- N'invente rien sur le candidat : ni fait, ni expérience, ni propos. Appuie-toi uniquement sur ce qu'on te donne.
- Réponds en JSON : {"elements": [{"n": <numéro de l'emplacement>, "texte": "<texte à placer>"}]}.
  Ne mets dans « texte » que le contenu de l'emplacement, sans recopier le libellé (« ➡️ Question 2 : »)."""


def _head(t) -> str:
    ctx = t.contexte or "Tu assistes un recruteur pour un entretien."
    return ctx + ("\n" + t.roles if t.roles else "")


def questions_system(t) -> str:
    return (_head(t) + "\nAVANT l'entretien, tu prépares les questions et mises en situation à écrire aux emplacements "
            "indiqués de la trame. Une question = une phrase claire, posable à l'oral ; une mise en situation = un "
            "scénario court (2 à 3 phrases) qui se termine par « Que faites-vous ? ».\n"
            + (t.consignes_questions or CONSIGNES_QUESTIONS) + "\n" + REGLES
            + ("\n" + t.consignes if t.consignes else ""))


def answers_system(t) -> str:
    return (_head(t) + "\nAPRÈS l'entretien, tu lis sa transcription (passages numérotés [n°]) et tu indiques, pour chaque "
            "emplacement de la trame, quels passages y vont. Les questions peuvent avoir été reformulées, posées dans un "
            "autre ordre ou complétées par des relances : retrouve-les par le sens.\n"
            "Il y a UN SEUL candidat (désigné « Candidat » dans la transcription) ; toutes les autres personnes sont des "
            "recruteurs (un ou plusieurs).\n" + (t.consignes_reponses or CONSIGNES_REPONSES)
            + "\nRéponds en JSON : {\"elements\": [{\"n\": <emplacement>, \"question\": [n°…], \"reponse\": [n°…], "
            "\"relances\": [{\"question\": n°, \"reponse\": [n°…]}]}]}. N'utilise que des numéros présents dans la "
            "transcription ; un passage ne va qu'à un seul endroit."
            + ("\n" + t.consignes if t.consignes else ""))


def _elements_schema(numbers: list[int]) -> dict:
    return {"type": "object", "properties": {"elements": {"type": "array", "items": {"type": "object", "properties": {
        "n": {"type": "integer", "enum": numbers}, "texte": {"type": "string"}}, "required": ["n", "texte"]}}},
        "required": ["elements"]}


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _ids(v) -> list[int]:
    return [i for i in map(_int, v if isinstance(v, list) else [v]) if i is not None]


def _values(res: dict, allowed: set[int]) -> dict[int, str]:
    out = {}
    for e in res.get("elements") or []:
        n = _int(e.get("n"))
        raw = str(e.get("texte") or "").replace("\\n", "\n")   # « \n » parfois écrit littéralement
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
        txt = "\n".join(ln for ln in lines if ln)
        txt = re.sub(r"^(➡️?\s*)?(question|mise en situation)[^:]{0,30}:\s*", "", txt, flags=re.I)  # libellé recopié
        if n in allowed and txt and not re.search(r"\[\s*(VOTRE|LA R)", txt, re.I):
            out[n] = txt
    return out


# ---------------------------------------------------------------------------- 1. préparation
def question_slots(trame: Trame) -> list[Slot]:
    return [s for s in trame.slots() if s.genre in ("question", "situation")]


def preparation_user(trame: Trame, fiche: str, docs: str = "") -> str:
    slots = question_slots(trame)
    lines = [f"n={s.n} | {s.genre} | section : {s.section or '—'} | ligne : {s.ligne}" for s in slots]
    return (f"FICHE DU CANDIDAT (copiée telle quelle) :\n{fiche.strip() or '(aucune fiche fournie)'}\n\n"
            + (f"EXTRAITS DES DOCUMENTS DU SERVICE (pour les questions sur le service) :\n{docs}\n\n" if docs else "")
            + f"TRAME COMPLÈTE (pour le contexte) :\n{trame.plain_text()}\n"
            + "EMPLACEMENTS À REMPLIR (un élément par numéro) :\n" + "\n".join(lines))


def prepare_questions(t, trame_html: str, fiche: str, llm: OllamaClient, docs: str = "") -> dict:
    trame = Trame(trame_html)
    slots = question_slots(trame)
    vals = {}
    if slots:
        res = llm.chat_json(questions_system(t), preparation_user(trame, fiche, docs),
                            _elements_schema([s.n for s in slots]))
        vals = _values(res, {s.n for s in slots})
        trame.fill(vals)
        log.info("Préparation : %d/%d emplacements remplis (%s)", len(vals), len(slots), llm.last_stats)
    return {"html": trame.html, "texte": trame.plain_text(), "remplis": len(vals), "a_remplir": len(slots)}


# ---------------------------------------------------------------------------- 2. réponses
def answer_targets(trame: Trame) -> list[tuple[Slot, str]]:
    """Emplacements à remplir après l'entretien, avec la description donnée à l'IA."""
    out = []
    for s in trame.slots():
        if s.genre == "reponse":
            q = s.question or "(question inconnue)"
            if re.search(r"\[\s*VOTRE", q, re.I):
                q += " — question non préparée : réponse à la question posée à cet endroit, si elle l'a été"
            out.append((s, f"n={s.n} | RÉPONSE à : {q}"))
        else:
            out.append((s, f"n={s.n} | {s.genre.upper()} NON PRÉPARÉE (section : {s.section or '—'}) : passage du "
                           f"recruteur qui pose une {'mise en situation' if s.genre == 'situation' else 'question'} de ce "
                           "type ne figurant nulle part ailleurs dans la trame, sinon rien"))
    return out


def numbered_transcript(segments: list[dict]) -> str:
    return "\n".join(f"[{i}] {fmt_ts(s['start'])} {s['speaker']} : {s['text']}" for i, s in enumerate(segments))


def is_candidate(seg: dict) -> bool:
    return seg.get("speaker_method") == "candidat" or str(seg.get("speaker", "")).startswith("Candidat")


def speaker_tag(seg: dict) -> str:
    """« 59 » pour « Jordan Kessler (59) » ; sinon le nom tel qu'il apparaît."""
    label = str(seg.get("speaker", "")).strip()
    m = re.search(r"\((\d+)\)\s*$", label)
    return m.group(1) if m else label


def _links_schema(numbers: list[int]) -> dict:
    ids = {"type": "array", "items": {"type": "integer"}}
    return {"type": "object", "properties": {"elements": {"type": "array", "items": {"type": "object", "properties": {
        "n": {"type": "integer", "enum": numbers}, "question": ids, "reponse": ids,
        "relances": {"type": "array", "items": {"type": "object", "properties": {
            "question": {"type": "integer"}, "reponse": ids}, "required": ["question", "reponse"]}}},
        "required": ["n", "reponse"]}}}, "required": ["elements"]}


def compose_values(links: dict[int, dict], segments: list[dict], targets: list[tuple[Slot, str]],
                   pause_s: float = 0.0) -> tuple[dict[int, str], int]:
    """Texte de chaque emplacement, recopié MOT POUR MOT depuis la transcription.

    Garde-fous : un passage n'est utilisé qu'une fois ; les réponses ne prennent que des passages du candidat (s'il a
    été identifié), les questions et relances que des passages des recruteurs."""
    has_cand = any(is_candidate(s) for s in segments)
    used: set[int] = set()

    def take(ids, want_candidate: bool) -> list[int]:
        keep = []
        for i in ids:
            if not (0 <= i < len(segments)) or i in used:
                continue
            if has_cand and is_candidate(segments[i]) != want_candidate:
                continue
            used.add(i)
            keep.append(i)
        return sorted(keep)

    def words(ids) -> str:
        out, prev = "", None
        for i in ids:
            txt = segments[i]["text"].strip()
            if not txt:
                continue
            if out:
                gap = segments[i].get("start", 0) - segments[prev].get("end", 0) if prev is not None else 0
                if pause_s and gap >= pause_s and not out.endswith((".", "?", "!", "…", "...", ",")):
                    out += "…"   # silence entre deux passages : hésitation
                out += " "
            out += txt
            prev = i
        return out

    vals: dict[int, str] = {}
    filled = 0
    for s, _ in targets:          # ordre du document
        e = links.get(s.n) or {}
        if s.genre == "reponse":
            lines = []
            rep = take(_ids(e.get("reponse") or []), True)
            if rep:
                lines.append(words(rep))
            for r in e.get("relances") or []:
                if not isinstance(r, dict):
                    continue
                q = take(_ids(r.get("question")), False)
                a = take(_ids(r.get("reponse") or []), True)
                if q and a:
                    # question du recruteur en noir et gras, réponse du candidat dans la couleur de la trame
                    lines.append(emphasize(f"{speaker_tag(segments[q[0]])} - {words(q)} :"))
                    lines.append(words(a))
                elif a:
                    lines.append(words(a))
            if lines:
                vals[s.n] = "\n".join(lines)
                filled += 1
        else:
            q = take(_ids(e.get("question") or []), False)
            if q:
                vals[s.n] = words(q)
                filled += 1
    # emplacements vides : jamais de crochet dans le document final
    for s, _ in targets:
        if s.n in vals:
            continue
        if s.genre == "reponse":
            unprepared = bool(re.search(r"\[\s*VOTRE", s.question or "", re.I))
            vals[s.n] = "—" if unprepared and (s.n - 1) not in vals else "Question non posée."
        else:
            vals[s.n] = "—"
    return vals, filled


def write_answers(t, trame_html: str, segments: list[dict], llm: OllamaClient, participants_txt: str = "",
                  chunk_tokens: int = 5000, long_ctx: int = 0, progress=None) -> dict:
    """Remplit les réponses MOT POUR MOT : l'IA associe des numéros de passages, le programme recopie le texte."""
    trame = Trame(trame_html)
    targets = answer_targets(trame)
    if not targets:
        return {"html": trame.html, "texte": trame.plain_text(), "mode": "aucun emplacement", "remplis": 0}
    numbers = [s.n for s, _ in targets]
    head = ((f"PARTICIPANTS :\n{participants_txt}\n\n" if participants_txt else "")
            + f"TRAME (questions préparées) :\n{trame.plain_text()}\n"
            + "EMPLACEMENTS À REMPLIR :\n" + "\n".join(d for _, d in targets))
    sys_a = answers_system(t)
    schema = _links_schema(numbers)
    transcript = numbered_transcript(segments)
    need = estimate_tokens(sys_a + head + transcript) + 2500
    links: dict[int, dict] = {}

    def merge(res: dict) -> None:
        for e in res.get("elements") or []:
            n = _int(e.get("n")) if isinstance(e, dict) else None
            if n not in numbers:
                continue
            cur = links.setdefault(n, {"question": [], "reponse": [], "relances": []})
            cur["question"] += _ids(e.get("question") or [])
            cur["reponse"] += _ids(e.get("reponse") or [])
            cur["relances"] += [r for r in (e.get("relances") or []) if isinstance(r, dict)]

    old_ctx = llm.num_ctx
    if need > llm.num_ctx and long_ctx and need <= long_ctx:
        llm.num_ctx = long_ctx          # entretien d'1 h : on élargit le contexte plutôt que découper
    try:
        if need <= llm.num_ctx:
            merge(llm.chat_json(sys_a, f"{head}\n\nTRANSCRIPTION DE L'ENTRETIEN :\n{transcript}", schema))
            mode = f"direct ({llm.num_ctx} jetons de contexte)"
        else:
            # morceaux : chaque passage garde son numéro global ; on rappelle où on en était
            groups = split_segments([dict(s, _i=i) for i, s in enumerate(segments)], chunk_tokens)
            last = None
            for k, ch in enumerate(groups):
                part = "\n".join(f"[{s['_i']}] {s['speaker']} : {s['text']}" for s in ch)
                where = f"\nOù en était l'entretien au début de ce morceau : emplacement n={last}." if last else ""
                merge(llm.chat_json(sys_a + "\nCe message ne contient qu'UN MORCEAU de l'entretien : n'associe que ses "
                                    "passages." + where, f"{head}\n\nMORCEAU {k + 1}/{len(groups)} :\n{part}", schema))
                if links:
                    last = max(links)
                if progress:
                    progress((k + 1) / len(groups))
            mode = f"morceaux ({len(groups)})"
    finally:
        llm.num_ctx = old_ctx
    vals, remplis = compose_values(links, segments, targets, pause_s=1.0 if getattr(t, "verbatim", False) else 0.0)
    trame.fill(vals)
    if progress:
        progress(1.0)
    log.info("Réponses : %d/%d emplacements remplis mot pour mot (%s)", remplis, len(numbers), mode)
    return {"html": trame.html, "texte": trame.plain_text(), "mode": mode, "remplis": remplis, "a_remplir": len(numbers)}
