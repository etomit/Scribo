"""Reconnaissance des codes radio dans une transcription.

Formes reconnues (exemples avec le code 10-13) :
    « dix-treize », « dix treize », « 10 13 », « 10.13 », « 10/13 », « ten-thirteen »,
    « 10-13 » (déjà correct, simplement normalisé)
ainsi que « onze quarante-quatre » -> 11-44, « code quatre » -> Code 4,
« signal cent » -> Signal 100.

Cas piège traité ici : 10-7 / 10-8 / 10-9 se prononcent « dix-sept / dix-huit /
dix-neuf », exactement comme les nombres 17 / 18 / 19. Whisper écrit donc souvent
« je passe 17 ». On ne convertit qu'en contexte radio (« je passe 17 », « 18 Vespucci »,
voisin d'un autre code…) ; le reste est laissé à la relecture du LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..textnorm import EN_NUMBERS, Token, parse_number_tokens, tokenize
from .model import Lexicon, RadioCode

FAMILY_WORDS = {
    "10": "10", "dix": "10", "ten": "10",
    # homophones fréquents chez Whisper (« dit 32 » = « dix trente-deux ») : seulement suivis de chiffres
    "dit": "10", "dis": "10", "di": "10",
    "11": "11", "onze": "11", "eleven": "11",
    "code": "code",
    "signal": "signal",
}

# Mots qui, juste avant « 17/18/19 », indiquent un code 10-7/10-8/10-9.
RADIO_TRIGGERS = {
    "passe", "passer", "repasse", "repasser", "passons", "passez", "passe-moi",
    "suis", "sommes", "etes", "est", "reste", "restez", "rester",
    "effectue", "effectuer", "effectuez", "fais", "fait", "faire", "faites",
    "annonce", "annoncer", "annoncez", "mets", "met", "mettre", "mettez",
    "confirme", "confirmer", "confirmez", "statut", "status", "en", "un", "le",
}
# Mais pas après ces mots (« il est 18 heures », « un 18 tonnes ») :
_FOLLOW_BLOCKERS = {"heures", "heure", "h", "minutes", "min", "ans", "euros", "dollars",
                    "tonnes", "personnes", "agents", "km", "kilometres", "metres", "fois",
                    "secondes", "jours", "mois", "septembre", "octobre", "novembre", "pourcent"}


@dataclass
class CodeMatch:
    start: int
    end: int
    canonical: str
    source: str
    rule: str


def _connected(toks: list[Token], i: int, j: int) -> bool:
    """Vrai si les tokens i et j ne sont séparés que par des espaces/tirets/points/slash."""
    for k in range(i + 1, j):
        if toks[k].kind not in ("sep",):
            return False
    return True


def _word_indices(toks: list[Token]) -> list[int]:
    return [i for i, t in enumerate(toks) if t.kind in ("word", "num")]


# Fusions fréquentes de Whisper : « dix-treize » -> « DITRAIT », « dix trente-deux » -> « DITRAIT 32 »
_MERGED_RX = re.compile(r"(?<![\w-])(?:dix|dit|di)[\s-]?(?:traits?|treze|trèze)(?:\s+(\d{1,2}))?(?![\w-])", re.IGNORECASE)


def _merged_codes(text: str, tens: dict) -> list[CodeMatch]:
    out = []
    for m in _MERGED_RX.finditer(text):
        n = int(m.group(1)) if m.group(1) else 13
        if n in tens:
            out.append(CodeMatch(m.start(), m.end(), tens[n].code, m.group(0), "code-fusionne"))
    return out


def find_codes(text: str, lex: Lexicon, place_words: set[str] | None = None) -> list[CodeMatch]:
    """Repère les codes radio dans `text`. Ne modifie rien."""
    cmap = lex.code_map()
    if not cmap:
        return []
    merged = _merged_codes(text, cmap.get("10", {}))
    toks = tokenize(text)
    widx = _word_indices(toks)
    folded = [toks[i].folded for i in widx]
    matches: list[CodeMatch] = []

    p = 0
    while p < len(widx):
        f = folded[p]
        fam = FAMILY_WORDS.get(f)
        if fam and fam in cmap and p + 1 < len(widx) and _connected(toks, widx[p], widx[p + 1]):
            m = _parse_code_after(toks, widx, folded, p, fam, cmap)
            if m:
                matches.append(m)
                # avancer après le code
                while p < len(widx) and toks[widx[p]].end <= m.end:
                    p += 1
                continue
        p += 1

    # Second passage : 17/18/19 (ou « dix-sept »…) en contexte radio -> 10-7/8/9
    tens = cmap.get("10", {})
    code_positions = [m.start for m in matches]
    for p, i in enumerate(widx):
        if any(m.start <= toks[i].start < m.end for m in matches):
            continue
        t = toks[i]
        value = None
        span_end = t.end
        if t.kind == "num" and t.text in ("17", "18", "19"):
            value = int(t.text) - 10
        elif folded[p] == "dix" and p + 1 < len(widx) and folded[p + 1] in ("sept", "huit", "neuf") \
                and _connected(toks, i, widx[p + 1]):
            value = {"sept": 7, "huit": 8, "neuf": 9}[folded[p + 1]]
            span_end = toks[widx[p + 1]].end
        if value is None or value not in tens:
            continue
        # La forme « 10 17 » est déjà traitée ; ici : seul le nombre.
        prev = folded[p - 1] if p > 0 else ""
        nxt_idx = p + (2 if span_end != t.end else 1)
        nxt = folded[nxt_idx] if nxt_idx < len(folded) else ""
        if nxt in _FOLLOW_BLOCKERS:
            continue
        near_code = any(abs(t.start - cp) < 25 for cp in code_positions) or _near_literal_code(text, t.start, span_end)
        at_start = p == 0 or _sentence_start(text, t.start)
        next_is_place = bool(place_words) and nxt in place_words
        if prev in RADIO_TRIGGERS or near_code or (next_is_place and at_start):
            c = tens[value]
            matches.append(CodeMatch(t.start, span_end, c.code, text[t.start:span_end], "code10-ambigu"))

    for mm in merged:
        if not any(m.start < mm.end and mm.start < m.end for m in matches):
            matches.append(mm)
    matches.sort(key=lambda m: m.start)
    return matches


def _sentence_start(text: str, pos: int) -> bool:
    before = text[:pos].rstrip()
    return not before or before[-1] in ".!?:,;"


def _near_literal_code(text: str, start: int, end: int) -> bool:
    import re
    window = text[max(0, start - 20): end + 20]
    return bool(re.search(r"\b1[01]-\d{1,3}\b", window))


def _parse_code_after(toks, widx, folded, p, fam, cmap) -> CodeMatch | None:
    """Analyse le nombre qui suit le mot de famille en position p."""
    table: dict[int, RadioCode] = cmap[fam]
    first = toks[widx[p]]
    q = p + 1
    nt = toks[widx[q]]
    value = None
    consumed = 0
    numeric = False
    if nt.kind == "num":
        value = int(nt.text)
        consumed = 1
        numeric = True
    else:
        # nombre français en lettres (jusqu'à 4 mots reliés)
        words = []
        k = q
        while k < len(widx) and len(words) < 5:
            if k > q and not _connected(toks, widx[k - 1], widx[k]):
                break
            words.append(folded[k])
            k += 1
        parsed = parse_number_tokens(words)
        # « dix zéro un » = 10-01 = 10-1
        if words and words[0] == "zero" and len(words) > 1:
            sub = parse_number_tokens(words[1:])
            if sub and sub[0] < 10:
                parsed = (sub[0], sub[1] + 1)
        if parsed:
            value, consumed = parsed
        elif folded[q] in EN_NUMBERS:
            value = EN_NUMBERS[folded[q]]
            consumed = 1
            # « ten twenty » / « ten thirty three »
            if q + 1 < len(widx) and folded[q + 1] in EN_NUMBERS and EN_NUMBERS[folded[q + 1]] < 10 \
                    and value >= 20 and _connected(toks, widx[q], widx[q + 1]):
                value += EN_NUMBERS[folded[q + 1]]
                consumed = 2
    if value is None:
        return None
    if folded[p] in ("dit", "dis", "di") and (not numeric or value < 10):
        return None  # « dis quatre mots », « dit 2 fois » : pas un code

    last = toks[widx[q + consumed - 1]]
    sep_text = "".join(t.text for t in toks[widx[p] + 1: widx[q]])
    hyphenated = "-" in sep_text

    # « dix » + « sept/huit/neuf » = nombre 17/18/19 : traité par le passage contextuel.
    if fam == "10" and folded[p] == "dix" and not numeric and value in (7, 8, 9) and consumed == 1:
        # « dix-dix-sept » (10-17) est géré car value serait 17
        return None

    if value in table:
        code = table[value]
    elif fam == "10" and numeric and hyphenated and first.kind == "num" and 0 <= value <= 99:
        # « 10-47 » hors table : on garde la forme, juste normalisée
        code = RadioCode(code=f"10-{value}")
    else:
        return None
    rule = "code" + "+" * consumed
    return CodeMatch(first.start, last.end, code.code, "".join(t.text for t in toks[widx[p]: widx[q + consumed - 1] + 1]), rule)
