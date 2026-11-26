"""Décodage des sigles épelés à l'oral.

Whisper transcrit souvent un sigle prononcé lettre par lettre de façon phonétique :
    « LSPD » -> « lspidi », « elle esse pé dé », « L S P D », « el es pi di »
    « EMS »  -> « eu èm ès », « i èm ès »
Ce module retrouve la suite de lettres en segmentant le texte en « noms de lettres »
(français ET anglais, puisque les joueurs prononcent souvent à l'anglaise), puis ne
retient le résultat que s'il correspond à un sigle connu du lexique.
"""

from __future__ import annotations

from functools import lru_cache

from ..textnorm import fold

# Noms de lettres (forme « fold » : minuscules sans accents).
LETTER_NAMES: dict[str, list[str]] = {
    "a": ["a", "ah", "ei"],
    "b": ["b", "be", "bi"],
    "c": ["c", "ce", "si", "ci"],
    "d": ["d", "de", "di"],
    "e": ["e", "eu", "i"],
    "f": ["f", "ef", "effe", "eff"],
    "g": ["g", "ge", "dji", "gi"],
    "h": ["h", "ache", "ach", "ash", "eitch", "aitch"],
    "i": ["i", "ai", "aille"],
    "j": ["j", "ji", "jie", "djei", "djai", "jay"],
    "k": ["k", "ka", "kei", "kay"],
    "l": ["l", "el", "elle", "ell", "aile"],
    "m": ["m", "em", "emme", "aime"],
    "n": ["n", "en", "enne", "haine"],
    "o": ["o", "oh", "eau", "au"],
    "p": ["p", "pe", "pi", "pie"],
    "q": ["q", "ku", "kiou", "kyu"],
    "r": ["r", "er", "erre", "ar", "air"],
    "s": ["s", "es", "esse", "ess"],
    "t": ["t", "te", "ti", "the"],
    "u": ["u", "iou", "you"],
    "v": ["v", "ve", "vi"],
    "w": ["w", "doublev", "doubleve", "dobeliou", "dabeliou", "doubliou"],
    "x": ["x", "ix", "ixe", "ex", "iks", "ics"],
    "y": ["y", "igrec", "ouai", "wai", "way"],
    "z": ["z", "zed", "zede", "zi"],
}

# Index inverse : nom -> lettres possibles
_NAME_TO_LETTERS: dict[str, set[str]] = {}
for _letter, _names in LETTER_NAMES.items():
    for _n in _names:
        _NAME_TO_LETTERS.setdefault(_n, set()).add(_letter.upper())

_MAX_NAME_LEN = max(len(n) for n in _NAME_TO_LETTERS)


@lru_cache(maxsize=4096)
def decode_glued(token: str, max_results: int = 64) -> frozenset[str]:
    """Toutes les suites de lettres possibles pour un mot collé (« lspidi » -> {"LSPD", ...})."""
    s = fold(token).replace("-", "").replace(".", "").replace(" ", "").replace("'", "")
    if not s or not s.isalpha() or len(s) > 24:
        return frozenset()
    # Programmation dynamique : results[i] = ensemble des décodages de s[:i]
    results: list[set[str]] = [set() for _ in range(len(s) + 1)]
    results[0].add("")
    for i in range(len(s)):
        if not results[i]:
            continue
        for j in range(i + 1, min(len(s), i + _MAX_NAME_LEN) + 1):
            piece = s[i:j]
            letters = _NAME_TO_LETTERS.get(piece)
            if not letters:
                continue
            for prefix in results[i]:
                for letter in letters:
                    if len(results[j]) < max_results:
                        results[j].add(prefix + letter)
    return frozenset(results[len(s)])


def decode_sequence(words: list[str], max_results: int = 256) -> set[str]:
    """Décodage d'une suite de mots (« elle esse pé dé ») : produit cartésien borné."""
    acc: set[str] = {""}
    for w in words:
        options = decode_glued(w)
        if not options:
            return set()
        new = set()
        for a in acc:
            for o in options:
                new.add(a + o)
                if len(new) >= max_results:
                    break
            if len(new) >= max_results:
                break
        acc = new
    return acc
