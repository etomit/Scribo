"""Clé phonétique française simplifiée.

Inspirée de Soundex2 / Phonex, mais sans tronquer : deux mots qui « sonnent pareil »
en français (« lspidi » / « elle esse pi di » n'en font pas partie — c'est le rôle du
décodeur d'épellation) obtiennent la même clé :
    « Vespoutchi » ~ « Vespucci », « Bolinbrok » ~ « Bolingbroke », « Pilbox » ~ « Pillbox ».

La clé sert de garde-fou à la correspondance floue (rapidfuzz) : on n'accepte un
remplacement approximatif que si l'orthographe ET le son sont proches.
"""

from __future__ import annotations

import re

from ..textnorm import fold

# Règles appliquées dans l'ordre (motif regex -> remplacement). Majuscules = phonèmes.
_RULES: list[tuple[str, str]] = [
    (r"[^a-z]", ""),
    # graphies anglaises/italiennes fréquentes dans les noms de Los Santos
    (r"tch|cci|cch|ch|sh|sch", "X"),
    (r"ph", "F"),
    (r"gh", "G"),
    (r"th", "T"),
    (r"ck", "K"),
    (r"qu|q", "K"),
    (r"gu(?=[eiy])", "G"),
    (r"g(?=[eiy])", "J"),
    (r"c(?=[eiy])", "S"),
    (r"c", "K"),
    (r"x", "KS"),
    (r"w", "V"),
    (r"oo|ou|u", "U"),
    (r"oi|oy", "VA"),
    (r"eau|au|o", "O"),
    (r"ai|ei|ee|ea", "E"),
    (r"(?<=[aeiouyAEIOUY])s(?=[aeiouy])", "Z"),
    (r"(an|am|en|em)(?![aeiouynm])", "1"),
    (r"(ain|ein|in|im|un|um|yn|ym)(?![aeiouynm])", "2"),
    (r"(on|om)(?![aeiouynm])", "3"),
    (r"y", "I"),
    (r"h", ""),
    (r"k", "K"),
]

_COMPILED = [(re.compile(p), r) for p, r in _RULES]


def phonetic_key(text: str) -> str:
    """Clé phonétique d'un mot ou d'une expression (espaces ignorés)."""
    s = fold(text).replace(" ", "").replace("-", "").replace("'", "")
    if not s:
        return ""
    for rx, rep in _COMPILED:
        s = rx.sub(rep, s)
    s = s.upper()
    # Voyelles réduites : E muet final, voyelles proches confondues
    s = s.replace("Y", "I")
    # consonnes finales muettes (français) : s, t, d, x, z, p après voyelle
    s = re.sub(r"(?<=[AEIOU123])[STDXZP]+$", "", s)
    s = re.sub(r"E$", "", s) if len(s) > 2 else s
    # lettres doublées
    s = re.sub(r"(.)\1+", r"\1", s)
    return s
