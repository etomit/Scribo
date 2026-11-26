"""Outils de normalisation de texte français : accents, tokens, nombres en lettres."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Accents / casse
# ---------------------------------------------------------------------------

_APOS = str.maketrans({"’": "'", "‘": "'", "`": "'", "´": "'", " ": " "})


def strip_accents(s: str) -> str:
    """'Évènement' -> 'Evenement'."""
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def fold(s: str) -> str:
    """Forme de comparaison : minuscules, sans accents, apostrophes unifiées, espaces réduits."""
    s = strip_accents(s.translate(_APOS)).lower()
    return re.sub(r"\s+", " ", s).strip()


# Classes de caractères tolérantes aux accents, pour construire des regex
# qui trouvent « Vespucci » comme « vespuccì » ou « VESPUCCI ».
_ACCENT_CLASSES = {
    "a": "aàâäáã",
    "c": "cç",
    "e": "eéèêë",
    "i": "iîïíì",
    "o": "oôöóò",
    "u": "uùûüú",
    "y": "yÿ",
    "n": "nñ",
}


def accent_insensitive_pattern(text: str) -> str:
    """Construit une regex (sans ancres) qui tolère accents, casse et séparateurs.

    Les espaces/traits d'union/points du texte source acceptent n'importe quel
    séparateur (« l s p d » ~ « l-s-p-d » ~ « l.s.p.d »).
    """
    out = []
    for ch in fold(text):
        if ch in " -._/":
            out.append(r"[\s\-\._/]*")
        elif ch == "'":
            out.append(r"['’‘`´]?\s*")
        elif ch in _ACCENT_CLASSES:
            out.append("[" + _ACCENT_CLASSES[ch] + _ACCENT_CLASSES[ch].upper() + "]")
        elif ch.isalpha():
            out.append("[" + ch + ch.upper() + "]")
        else:
            out.append(re.escape(ch))
    # Fusionner les séparateurs consécutifs
    pat = "".join(out)
    pat = re.sub(r"(\[\\s\\-\\\._/\]\*)+", r"[\\s\\-\\._/]*", pat)
    return pat


# ---------------------------------------------------------------------------
# Tokenisation avec positions (pour remplacer dans le texte original)
# ---------------------------------------------------------------------------

@dataclass
class Token:
    text: str
    start: int
    end: int
    kind: str  # "word" | "num" | "sep" | "punct"

    @property
    def folded(self) -> str:
        return fold(self.text)


_TOKEN_RE = re.compile(
    r"(?P<num>\d+)|(?P<word>[^\W\d_]+(?:['’][^\W\d_]+)*)|(?P<sep>[ \t\-\./]+)|(?P<punct>\S)",
    re.UNICODE,
)


def tokenize(text: str) -> list[Token]:
    toks = []
    for m in _TOKEN_RE.finditer(text):
        kind = m.lastgroup or "punct"
        toks.append(Token(m.group(0), m.start(), m.end(), kind))
    return toks


# ---------------------------------------------------------------------------
# Nombres français en lettres <-> entiers (0..199 suffisent pour les codes radio)
# ---------------------------------------------------------------------------

_UNITS = {
    "zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5,
    "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12,
    "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16,
}
_TENS = {
    "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50,
    "soixante": 60, "cent": 100, "cents": 100,
}
NUMBER_WORDS = set(_UNITS) | set(_TENS) | {"et"}

# Anglais (codes 10 souvent dits « ten-four »)
EN_NUMBERS = {
    "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90, "hundred": 100,
}


def words_to_int(words: list[str]) -> int | None:
    """Convertit une suite de mots (déjà « fold ») en entier, ou None si invalide.

    Gère : « dix-sept », « vingt et un », « soixante-dix », « quatre-vingt-dix-neuf », « cent ».
    """
    if not words:
        return None
    ws = [w for w in words if w]
    if ws[0] == "et" or ws[-1] == "et":
        return None
    total = 0
    current = 0
    i = 0
    while i < len(ws):
        w = ws[i]
        if w == "et":
            i += 1
            continue
        if w == "quatre" and i + 1 < len(ws) and ws[i + 1] in ("vingt", "vingts"):
            current += 80
            i += 2
            continue
        if w in ("cent", "cents"):
            current = (current or 1) * 100
            total += current
            current = 0
            i += 1
            continue
        if w in _TENS:
            current += _TENS[w]
        elif w in _UNITS:
            v = _UNITS[w]
            # « dix-sept » = 17, « soixante-dix » = 70
            current += v
        else:
            return None
        i += 1
    return total + current


def parse_number_tokens(tokens: list[str], max_words: int = 5) -> tuple[int, int] | None:
    """Plus long préfixe de `tokens` (mots fold) formant un nombre français valide.

    Retourne (valeur, nb_mots_consommés) ou None.
    """
    best = None
    for n in range(1, min(max_words, len(tokens)) + 1):
        chunk = tokens[:n]
        if not all(t in NUMBER_WORDS for t in chunk):
            break
        v = words_to_int(chunk)
        if v is not None and _is_canonical_fr(chunk, v):
            best = (v, n)
    return best


def _is_canonical_fr(words: list[str], value: int) -> bool:
    """Vérifie que la suite de mots est l'écriture usuelle du nombre (évite « deux trois » = 5)."""
    expect = int_to_words_fr(value).replace("-", " ").split()
    got = [w for w in words]
    norm = [("un" if w == "une" else ("vingt" if w == "vingts" else ("cent" if w == "cents" else w))) for w in got]
    exp = [("vingt" if w == "vingts" else ("cent" if w == "cents" else w)) for w in expect]
    return norm == exp


_FR_0_16 = ["zero", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit",
            "neuf", "dix", "onze", "douze", "treize", "quatorze", "quinze", "seize"]
_FR_TENS = {20: "vingt", 30: "trente", 40: "quarante", 50: "cinquante", 60: "soixante"}


def int_to_words_fr(n: int) -> str:
    """Écriture française (sans accents) d'un entier 0..199, tirets entre les mots."""
    if n < 0 or n > 199:
        raise ValueError(n)
    if n <= 16:
        return _FR_0_16[n]
    if n < 20:
        return "dix-" + _FR_0_16[n - 10]
    if n >= 100:
        rest = n - 100
        return "cent" if rest == 0 else "cent-" + int_to_words_fr(rest)
    if n < 70:
        t, u = divmod(n, 10)
        base = _FR_TENS[t * 10]
        if u == 0:
            return base
        if u == 1:
            return base + "-et-un"
        return base + "-" + _FR_0_16[u]
    if n < 80:  # 70..79
        u = n - 60
        if u == 11:
            return "soixante-et-onze"
        return "soixante-" + int_to_words_fr(u)
    # 80..99
    u = n - 80
    if u == 0:
        return "quatre-vingts"
    return "quatre-vingt-" + int_to_words_fr(u)
