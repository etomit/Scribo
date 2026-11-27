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

from ..trame_html import EMPH_END, Slot, Trame, emphasize
from .client import OllamaClient, estimate_tokens
from .summarizer import fmt_ts, split_segments

log = logging.getLogger(__name__)

CONSIGNES_QUESTIONS = """- Personnalise les questions à partir du profil fourni (expériences, motivations).
- Questions ouvertes, qui laissent la personne s'exprimer et expliquer ses choix.
- Creuse les zones floues du profil."""


CONSIGNES_REPONSES = """- Tu ne recopies rien : pour chaque emplacement, tu donnes le NUMÉRO du passage [n°] où un recruteur POSE
  la question correspondante (le début de la question, même reformulée ou posée dans un autre ordre).
- Le programme recopie ensuite lui-même, MOT POUR MOT, tout ce qui suit jusqu'à la question suivante de la trame :
  la réponse du candidat, et les RELANCES des recruteurs (questions complémentaires sur le même sujet :
  « pourquoi ? », « vous pouvez préciser ? ») avec la réponse du candidat à chacune.
- Une relance n'est donc PAS une question de la trame : ne la donne jamais comme question d'un autre emplacement.
  On ne passe à la question suivante que lorsque son sujet est abordé.
- Emplacement de question non préparée (questions supplémentaires…) : le passage du recruteur qui pose une question
  qui ne figure nulle part ailleurs dans la trame ; sinon rien.
- Question prévue mais pas posée : rien (le document affichera « Question non posée. »).
- « hors_sujet » : les passages qui ne font pas partie de l'entretien (échange entre recruteurs, organisation,
  souci technique, arrivée d'une autre personne) : ils ne seront pas recopiés."""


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
            "emplacement de la trame, où la question a été posée.\n"
            "Il y a UN SEUL candidat (désigné « Candidat » dans la transcription) ; toutes les autres personnes sont des "
            "recruteurs (un ou plusieurs).\n" + (t.consignes_reponses or CONSIGNES_REPONSES)
            + "\nRéponds en JSON : {\"elements\": [{\"n\": <emplacement>, \"question\": [n°]}], \"hors_sujet\": [n°…]}. "
            "N'utilise que des numéros présents dans la transcription."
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
    return {"type": "object", "properties": {
        "elements": {"type": "array", "items": {"type": "object", "properties": {
            "n": {"type": "integer", "enum": numbers}, "question": ids}, "required": ["n", "question"]}},
        "hors_sujet": ids}, "required": ["elements"]}


_TERMINAL = (".", "?", "!", "…", "...")


def _join(parts: list[str]) -> str:
    """Recolle des passages : pas d'espace devant une élision coupée (« j » + « 'ai » -> « j'ai »)."""
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if out and not p.startswith(("'", "’")):
            out += " "
        out += p
    return out


def _is_relance(text: str) -> bool:
    """Intervention d'un recruteur qui appelle une réponse : une question, ou une remarque développée.
    « Ok, très bien », « Euh… », « je passe à la suivante » : non."""
    n = len(text.split())
    return n >= 3 and ("?" in text or n >= 15)


# Retouches aux jointures entre deux personnes : Whisper horodate mal les premiers et derniers mots d'un tour,
# qui se retrouvent du mauvais côté (« …au-dessus de moi. Je » / « pense qu'on est… »).
_ACK_RX = re.compile(r"(?:^|(?<=[.?!…]))\s*((?:(?:ok(?:ay)?|d'accord|très bien|parfait|super|ça marche|merci)"
                     r"[\s,.!…]*)+)$", re.I)


def _fragment(text: str) -> tuple[str, str]:
    """Sépare un bout de phrase final sans ponctuation (« … de moi. Je ») : (« … de moi. », « Je »)."""
    m = re.search(r"([.?!…])\s+(\S+(?:\s+\S+)?)$", text)
    if not m or len(m.group(2)) > 12 or m.group(2)[-1] in ".?!…,":
        return text, ""
    return text[:m.end(1)], m.group(2)


def _move_dangling(prev: str, nxt: str) -> tuple[str, str]:
    """Le bout de phrase final de `prev` passe au début de `nxt` s'il le continue (minuscule ou élision)."""
    head, frag = _fragment(prev)
    if not frag or not nxt or not (nxt[0].islower() or nxt[0] in "'’"):
        return prev, nxt
    return head, frag + ("" if nxt[0] in "'’" else " ") + nxt


def _tidy_answer_end(text: str) -> str:
    """Fin d'une réponse : « Ok, très bien. » (accusé de réception d'un recruteur collé au candidat par Whisper)
    et bout de phrase orphelin (début du tour suivant) retirés."""
    m = _ACK_RX.search(text)
    if m and m.start(1) > 0:
        text = text[:m.start(1)].rstrip()
    head, frag = _fragment(text)
    return head if frag else text


def _question_tail(rel: str, rep: str) -> tuple[str, str]:
    """« …vous ferez usage dans » + « ce cas-là ? Ben, en cas… » : la fin de la question remonte dans la relance."""
    if rel.endswith(_TERMINAL) or not rep or not rep[0].islower():
        return rel, rep
    m = re.match(r"([^?.!]{1,60}\?)\s*", rep)
    if not m or len(m.group(1).split()) > 8:
        return rel, rep
    return rel + " " + m.group(1), rep[m.end():]


def compose_values(links: dict[int, dict], segments: list[dict], targets: list[tuple[Slot, str]],
                   pause_s: float = 0.0, hors_sujet: set[int] | None = None) -> tuple[dict[int, str], int]:
    """Texte de chaque emplacement, recopié MOT POUR MOT depuis la transcription.

    L'IA ne donne que le passage où chaque question est posée (« repère »). Entre un repère et le repère suivant
    (dans l'ordre de l'entretien), le programme range lui-même les passages : ceux du candidat = la réponse ; une
    question d'un recruteur suivie d'une réponse du candidat = une RELANCE (« matricule - question : » en gras,
    puis la réponse) ; les petites interventions des recruteurs (« ok », « très bien ») sont écartées.
    Compatibilité : un élément sans « question » mais avec « reponse » prend sa première réponse comme repère."""
    has_cand = any(is_candidate(s) for s in segments)
    skip = set(hors_sujet or ())
    cand = (lambda i: is_candidate(segments[i])) if has_cand else (lambda i: True)
    n_seg = len(segments)

    def ok(i) -> bool:
        return 0 <= i < n_seg and i not in skip

    def text_of(i) -> str:
        txt = segments[i]["text"].strip()
        # passage du candidat juste avant un recruteur : « Ok, très bien » final = le recruteur (collé par Whisper)
        if cand(i) and i + 1 < n_seg and not cand(i + 1):
            m = _ACK_RX.search(txt)
            if m and m.start(1) > 0:
                txt = txt[:m.start(1)].rstrip()
        return txt

    def words(ids) -> str:
        parts, prev = [], None
        for i in ids:
            txt = text_of(i)
            if not txt:
                continue
            if parts and pause_s and prev is not None:
                gap = segments[i].get("start", 0) - segments[prev].get("end", 0)
                if gap >= pause_s and not parts[-1].endswith(_TERMINAL + (",",)) and not txt.startswith(("'", "’")):
                    parts[-1] += "…"   # silence entre deux passages : hésitation
            parts.append(txt)
            prev = i
        return _join(parts)

    # 1. repères : où chaque question a été posée
    anchor: dict[int, int] = {}
    qids: dict[int, list[int]] = {}
    from_reply: set[int] = set()
    for s, _ in targets:
        e = links.get(s.n) or {}
        q = sorted(i for i in _ids(e.get("question") or []) if ok(i) and not (has_cand and cand(i)))
        if q:
            qids[s.n] = q
            anchor[s.n] = q[0]
        else:
            r = sorted(i for i in _ids(e.get("reponse") or []) if ok(i))
            if r:
                anchor[s.n] = r[0]
                from_reply.add(s.n)
    # une réponse qui suit une question non préparée (« [VOTRE QUESTION] ») part du même repère
    prev_slot = None
    for s, _ in targets:
        if s.genre == "reponse" and s.n not in anchor and prev_slot is not None \
                and prev_slot.genre != "reponse" and prev_slot.n in anchor:
            anchor[s.n] = anchor[prev_slot.n]
        prev_slot = s

    vals: dict[int, str] = {}
    filled = 0
    # questions non préparées : texte du recruteur
    for s, _ in targets:
        if s.genre != "reponse" and qids.get(s.n):
            vals[s.n] = words(qids[s.n])
            filled += 1

    # 2. réponses : de chaque repère au repère suivant, dans l'ordre de l'entretien
    answers = sorted({a: s for s, _ in reversed(targets) if s.genre == "reponse" and (a := anchor.get(s.n)) is not None}
                     .items())
    bounds = [a for a, _ in answers] + [n_seg]
    ordered: list[int] = []
    for k, (a, s) in enumerate(answers):
        i, end = a, bounds[k + 1]
        while s.n not in from_reply and i < end and ok(i) and not cand(i):   # la question (sur plusieurs passages)
            i += 1
        parts: list[list] = []                        # [« rep » | « rel », texte, matricule]
        block: list[int] = []
        while i < end:
            if cand(i):
                if ok(i):
                    block.append(i)
                i += 1
                continue
            run = []                                  # intervention d'un ou plusieurs recruteurs (hors sujet compris)
            while i < end and not (cand(i) and ok(i)):
                if not cand(i):
                    run.append(i)
                i += 1
            reply = i < end
            # la relance = ce que dit le DERNIER recruteur avant la réponse (pas l'« ok » d'un collègue avant lui),
            # gardée en entier même si l'IA en a classé un morceau hors sujet ; une fin hors sujet n'en est pas une
            if run and run[-1] in skip:
                run = []
            who = segments[run[-1]].get("speaker") if run else None
            k = len(run)
            while k > 0 and segments[run[k - 1]].get("speaker") == who:
                k -= 1
            run = run[k:]
            text = words(run)
            # relance courte dont la fin (« …dans » / « ce cas-là ? ») est restée dans la réponse du candidat
            cut = reply and not text.endswith(_TERMINAL) and _question_tail(text, text_of(i))[0] != text
            if reply and (_is_relance(text) or cut):
                if block:
                    parts.append(["rep", words(block), ""])
                    block = []
                parts.append(["rel", text, speaker_tag(segments[run[0]])])
        if block:
            parts.append(["rep", words(block), ""])
        # jointures : bouts de phrase et fin de question du mauvais côté, accusés de réception
        for p, nx in zip(parts, parts[1:]):
            if p[0] == "rel" and nx[0] == "rep":
                # bout de mot final d'une relance : à qui est-il ? (« Si » du candidat, « Très » du recruteur)
                # impossible à dire : retiré plutôt que recollé du mauvais côté
                p[1] = _fragment(p[1])[0]
                p[1], nx[1] = _question_tail(p[1], nx[1])
            elif p[0] == "rep":
                p[1] = _tidy_answer_end(p[1])
        lines = [emphasize(f"{tag} - {txt} :") if kind == "rel" else txt for kind, txt, tag in parts if txt.strip()]
        if lines:
            vals[s.n] = "\n".join(lines)
            ordered.append(s.n)
            filled += 1
    for x, y in zip(ordered, ordered[1:]):
        vals[x], vals[y] = _move_dangling(vals[x], vals[y])
    for x in ordered:                                 # fin de chaque réponse (après les échanges entre réponses)
        if not vals[x].endswith(EMPH_END):
            last = vals[x].rsplit("\n", 1)
            last[-1] = _tidy_answer_end(last[-1])
            vals[x] = "\n".join(t for t in last if t)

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
    off_topic: set[int] = set()

    def merge(res: dict) -> None:
        off_topic.update(_ids(res.get("hors_sujet") or []))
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
    vals, remplis = compose_values(links, segments, targets, pause_s=1.0 if getattr(t, "verbatim", False) else 0.0,
                                  hors_sujet=off_topic)
    trame.fill(vals)
    if progress:
        progress(1.0)
    log.info("Réponses : %d/%d emplacements remplis mot pour mot (%s)", remplis, len(numbers), mode)
    return {"html": trame.html, "texte": trame.plain_text(), "mode": mode, "remplis": remplis, "a_remplir": len(numbers)}
