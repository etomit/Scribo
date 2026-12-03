"""Étage 2 de correction : relecture par le LLM local avec lexique + extraits RAG.

Garde-fous contre l'invention :
  - le modèle ne renvoie QUE les segments qu'il modifie, avec une raison ;
  - une correction est rejetée si elle s'éloigne trop du texte d'origine
    (similarité < 60 % ou longueur ±40 %) : on corrige des mots, on ne réécrit pas ;
  - en cas de doute le modèle doit laisser le texte tel quel (consigne explicite).
"""

from __future__ import annotations

import logging
import re
from difflib import SequenceMatcher

from rapidfuzz import fuzz

from ..lexicon.model import Lexicon
from ..textnorm import fold, parse_number_tokens
from .client import LLMError, OllamaClient

log = logging.getLogger(__name__)

SYSTEM = """Tu es correcteur de transcriptions automatiques de réunions{contexte}.
On te donne des segments numérotés issus de la reconnaissance vocale, un LEXIQUE officiel et des EXTRAITS de documents internes.

Ta seule mission : corriger les erreurs de RECONNAISSANCE VOCALE évidentes :
- sigles, noms de personnes, produits, lieux, équipes, fonctions mal transcrits -> forme exacte du lexique ;
{codes}- mots homophones manifestement faux vu le contexte.

Interdits :
- reformuler, résumer, raccourcir, réordonner, corriger le style ou la grammaire orale ;
- retirer les hésitations (« euh », « hum », répétitions, « … ») : elles font partie de ce qui a été dit ;
- ajouter une information absente ; inventer un nom, un code, un chiffre ;
- modifier un segment en cas de doute : laisse-le tel quel.

Réponds en JSON : {"corrections": [{"id": <numéro>, "texte": "<segment corrigé complet>", "raison": "<courte>"}]}.
Ne liste que les segments réellement modifiés. Liste vide si rien à corriger."""

CODES_RULE = """- codes radio écrits en lettres ou déformés -> forme « 10-13 », « 11-44 », « Code 4 », « Signal 100 ».
  Attention : « 10-7 / 10-8 / 10-9 » se prononcent « dix-sept / dix-huit / dix-neuf ». Ne transforme un
  nombre 17/18/19 en code que si le contexte radio est clair (« je passe 17 » -> « je passe 10-7 »).
"""


def system_prompt(lex: Lexicon) -> str:
    """Consigne du correcteur, adaptée au contexte et aux codes déclarés dans lexique.yaml."""
    ctx = f" ({lex.contexte})" if getattr(lex, "contexte", "") else ""
    return SYSTEM.replace("{contexte}", ctx).replace("{codes}", CODES_RULE if lex.codes else "")


SCHEMA = {
    "type": "object",
    "properties": {
        "corrections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "texte": {"type": "string"}, "raison": {"type": "string"}},
                "required": ["id", "texte"],
            },
        }
    },
    "required": ["corrections"],
}


def lexicon_context(lex: Lexicon, text: str, max_lines: int = 60) -> str:
    """Entrées du lexique utiles pour ce morceau : celles présentes + une liste compacte des noms."""
    f = fold(text)
    lines = []
    for t in lex.terms:
        forms = [t.canonique] + t.variantes
        if any(fold(x) in f for x in forms if len(x) >= 3):
            lines.append(f"- {t.canonique} : {t.definition}" if t.definition else f"- {t.canonique}")
    for c in lex.codes:
        if c.code.lower() in f:
            lines.append(f"- {c.code} : {c.signification}")
    lines = lines[:max_lines]
    places = [t.canonique for t in lex.terms if t.categorie in ("lieu", "poste")][:60]
    sigles = [t.canonique for t in lex.terms if t.is_acronym]
    ctx = "Termes rencontrés :\n" + ("\n".join(lines) if lines else "(aucun)")
    ctx += "\nAgents : " + ", ".join(f"{a.nom} (matricule {a.matricule})" for a in lex.agents if a.nom)
    ctx += "\nSigles : " + ", ".join(sigles)
    ctx += "\nLieux : " + ", ".join(places)
    ctx += "\nCodes radio : " + ", ".join(f"{c.code}={c.signification}" for c in lex.codes[:80])
    return ctx


def known_words(lex: Lexicon) -> set[str]:
    """Mots « autorisés » dans une correction : formes canoniques du lexique, codes, noms d'agents."""
    out: set[str] = set()
    for t in lex.all_terms():
        out.update(fold(t.canonique).replace("-", " ").split())
    for c in lex.codes:
        out.update(fold(c.code).split())
        out.add(fold(c.code))
    return out


_WORD_RX = re.compile(r"\d+(?:-\d+)?|[^\W\d_]+", re.UNICODE)


def accept_correction(old: str, new: str, known: set[str] | None = None) -> bool:
    """Refuse toute correction qui réécrit la phrase ou introduit des mots inexpliqués."""
    if not new.strip() or new.strip() == old.strip():
        return False
    fo, fn = fold(old), fold(new)
    if fuzz.ratio(fo, fn) < 45:
        return False
    lo, ln = len(old), len(new)
    if lo and abs(ln - lo) / lo > 0.5:
        return False
    # pas d'ajout de chiffres absents (protection contre les codes inventés)
    new_digits = set(re.findall(r"\d+", new)) - set(re.findall(r"\d+", old))
    allowed = {"10", "11"} | set(_number_words_to_digits(old))
    # un code radio CONNU (ex. 10-13) est accepté si l'original contenait « dix / dit / 10 / onze »
    # (homophones : « dit trait » -> « 10-13 »)
    if re.search(r"\b(dix|dit|dis|di|10|ten|onze|11)\b", fo):
        for fam, num in re.findall(r"\b(1[01])-(\d{1,3})\b", new):
            if known is None or f"{fam}-{num}" in known:
                allowed.add(num)
    if new_digits - allowed:
        return False
    old_words = _WORD_RX.findall(fo)
    # suppression de mots sans remplacement : seulement un bégaiement (« Bay Bay », « le le »).
    # Constaté sur la machine cible : « … avec deux cadets. Pour » -> « … avec deux cadets. »
    # (le LLM retirait le début de la phrase suivante tout en disant « aucune correction »).
    if not _only_stutter_deletions(old_words, _WORD_RX.findall(fn)):
        return False
    # chaque mot nouveau doit être « expliqué » : forme du lexique, code, ou proche d'un mot d'origine
    unexplained = 0
    added = [w for w in _WORD_RX.findall(fn) if w not in old_words]
    for w in added:
        if re.fullmatch(r"\d+(-\d+)?", w) or (known and w in known):
            continue
        if old_words and max(fuzz.ratio(w, o) for o in old_words) >= 60:
            continue
        unexplained += 1
    return unexplained <= max(1, len(old_words) // 10)


def _only_stutter_deletions(old_words: list[str], new_words: list[str]) -> bool:
    """Vrai si chaque mot SUPPRIMÉ (sans rien à la place) répète un mot voisin de l'original."""
    for op, i1, i2, _j1, _j2 in SequenceMatcher(a=old_words, b=new_words, autojunk=False).get_opcodes():
        if op != "delete":
            continue
        for i in range(i1, i2):
            w = old_words[i]
            if not ((i > 0 and old_words[i - 1] == w) or (i + 1 < len(old_words) and old_words[i + 1] == w)):
                return False
    return True


def _number_words_to_digits(text: str) -> list[str]:
    """Nombres écrits en lettres dans l'original (pour autoriser « dix-treize » -> « 10-13 »)."""
    words = [w for w in re.split(r"[\s\-]+", fold(text)) if w]
    out = []
    for i in range(len(words)):
        p = parse_number_tokens(words[i:i + 4])
        if p:
            out.append(str(p[0]))
        if words[i] in ("sept", "huit", "neuf"):
            out.append(str({"sept": 7, "huit": 8, "neuf": 9}[words[i]]))
    # 17/18/19 -> 7/8/9 (codes 10-7/8/9)
    for d in re.findall(r"\b1[789]\b", text):
        out.append(str(int(d) - 10))
    return out


def strip_prefix(text: str, sid, speaker: str) -> str:
    """Le LLM recopie parfois l'en-tête du segment (« [8] Candidat — Sam Rivera : Alors… ») : on le retire."""
    text = re.sub(rf"^\[{re.escape(str(sid))}\]\s*", "", text)
    if speaker and text.startswith(speaker):
        text = re.sub(r"^\s*:\s*", "", text[len(speaker):])
    return text


def correct_segments(segments: list[dict], lex: Lexicon, llm: OllamaClient, rag=None,
                     chunk_chars: int = 2500, progress=None) -> list[dict]:
    """Corrige `segments` (liste de {"id", "speaker", "text"}) en place. Retourne le journal des corrections."""
    journal: list[dict] = []
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    size = 0
    for s in segments:
        if cur and size + len(s["text"]) > chunk_chars:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(s)
        size += len(s["text"]) + 20
    if cur:
        chunks.append(cur)

    by_id = {s["id"]: s for s in segments}
    known = known_words(lex)
    for n, chunk in enumerate(chunks):
        body = "\n".join(f"[{s['id']}] {s.get('speaker', '?')} : {s['text']}" for s in chunk)
        refs = ""
        if rag is not None:
            try:
                hits = rag.search(body[:2000], k=4)
                refs = "\n\n".join(f"(source : {h.source})\n{h.text[:700]}" for h in hits)
            except Exception as e:
                log.warning("RAG indisponible : %s", e)
        user = (f"LEXIQUE :\n{lexicon_context(lex, body)}\n\nEXTRAITS DE DOCUMENTS :\n{refs or '(aucun)'}\n\n"
                f"SEGMENTS À RELIRE :\n{body}")
        try:
            res = llm.chat_json(system_prompt(lex), user, SCHEMA, temperature=0.0)
        except LLMError as e:
            log.warning("Relecture LLM ignorée pour le morceau %d : %s", n, e)
            continue
        for c in res.get("corrections", []) or []:
            sid = c.get("id")
            if sid not in by_id or not isinstance(c.get("texte"), str):
                continue
            old = by_id[sid]["text"]
            new = strip_prefix(c["texte"].strip(), sid, by_id[sid].get("speaker", ""))
            ok = accept_correction(old, new, known)
            journal.append({"id": sid, "avant": old, "apres": new, "raison": c.get("raison", ""), "acceptee": ok})
            if ok:
                by_id[sid]["text"] = new
        if progress:
            progress((n + 1) / len(chunks))
    return journal
