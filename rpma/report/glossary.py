"""Glossaire et relevé déterministe des codes/procédures par intervenant (sans LLM)."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from ..lexicon.model import Lexicon

CODE_RX = re.compile(r"(?<![\w-])(1[01]-\d{1,3}|Code [1-5]|Signal \d{2,3})(?![\w-])")


def _term_regex(canonical: str) -> re.Pattern:
    return re.compile(r"(?<![\w-])" + re.escape(canonical) + r"(?![\w-])",
                      0 if canonical.isupper() else re.IGNORECASE)


def build_glossary(segments: list[dict], lex: Lexicon) -> tuple[list[dict], dict[str, list[str]]]:
    """Retourne (glossaire trié, {intervenant: [codes/procédures cités]})."""
    code_meaning = {c.code: c.signification for c in lex.codes}
    term_rx = [(t, _term_regex(t.canonique)) for t in lex.terms
               if t.categorie in ("service", "unite", "procedure", "canal", "grade", "poste", "lieu", "terme")]
    counts: Counter = Counter()
    per_speaker: dict[str, Counter] = defaultdict(Counter)
    for s in segments:
        txt, spk = s["text"], s["speaker"]
        for m in CODE_RX.finditer(txt):
            counts[m.group(1)] += 1
            per_speaker[spk][m.group(1)] += 1
        for t, rx in term_rx:
            n = len(rx.findall(txt))
            if n:
                counts[t.canonique] += n
                if t.categorie in ("procedure", "unite", "canal"):
                    per_speaker[spk][t.canonique] += n
    defs = {t.canonique: (t.definition, t.categorie) for t in lex.terms}
    glossary = []
    for term, n in counts.items():
        if term in code_meaning:
            glossary.append({"terme": term, "definition": code_meaning[term] or "—", "categorie": "code radio", "occurrences": n})
        elif term in defs:
            d, cat = defs[term]
            glossary.append({"terme": term, "definition": d or "—", "categorie": cat, "occurrences": n})
        else:
            glossary.append({"terme": term, "definition": "(hors lexique)", "categorie": "code radio", "occurrences": n})
    glossary.sort(key=lambda g: (g["categorie"] != "code radio", _code_sort_key(g["terme"])))
    mentions = {spk: [f"{k} ×{v}" if v > 1 else k for k, v in c.most_common()] for spk, c in per_speaker.items()}
    return glossary, mentions


def _code_sort_key(term: str):
    m = re.match(r"(\d+)-(\d+)", term)
    if m:
        return (0, int(m.group(1)), int(m.group(2)), "")
    return (1, 0, 0, term.lower())
