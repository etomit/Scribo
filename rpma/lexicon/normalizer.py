"""Correction déterministe d'une transcription à partir du lexique (étage 1).

Passes, dans l'ordre :
  1. variantes explicites du lexique (regex insensibles aux accents/casse/séparateurs) ;
  2. codes radio (« dix-treize » -> 10-13, « je passe 17 » -> 10-7, « code quatre » -> Code 4) ;
  3. sigles épelés (« lspidi », « elle esse pé dé », « L.S.P.D. » -> LSPD) ;
  4. correspondance floue + phonétique pour les noms propres (lieux, agents, unités).

Chaque remplacement est journalisé (règle, avant, après) pour la traçabilité et les mesures.
L'étage 2 (relecture LLM + RAG) est dans rpma/llm/corrector.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from ..textnorm import accent_insensitive_pattern, fold, tokenize
from .codes import find_codes
from .model import Lexicon, Term
from .phonetic import phonetic_key
from .spelling import decode_glued, decode_sequence

try:  # fréquence des mots français : protège « matin » d'être corrigé en « Martin »
    from wordfreq import zipf_frequency as _zipf
except Exception:  # pragma: no cover
    _zipf = None

# Mots-outils jamais remplacés par la correspondance floue (repli si wordfreq absent).
_STOP = set("""
le la les un une des de du d l au aux et ou mais donc or ni car que qui quoi dont ou
je tu il elle on nous vous ils elles me te se moi toi lui leur eux ce cet cette ces
mon ma mes ton ta tes son sa ses notre votre nos vos leurs y en ne pas plus moins tres
est sont suis es etes sommes ai as avons avez ont fait faire va vais vont dit dire
oui non bon bien alors voila ici la-bas apres avant avec sans pour par sur sous dans
chez entre vers comme quand si tout tous toute toutes rien personne merci bonjour
""".split())


@dataclass
class Change:
    rule: str
    before: str
    after: str
    start: int


@dataclass
class NormalizationResult:
    text: str
    changes: list[Change] = field(default_factory=list)


class Normalizer:
    def __init__(self, lex: Lexicon, fuzzy: bool = True, fuzzy_threshold: int = 90,
                 fuzzy_phonetic_threshold: int = 80, common_word_zipf: float = 3.0):
        self.lex = lex
        self.fuzzy = fuzzy
        self.fuzzy_threshold = fuzzy_threshold
        self.fuzzy_phonetic_threshold = fuzzy_phonetic_threshold
        self.common_word_zipf = common_word_zipf
        self._build()

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        terms = self.lex.all_terms()
        # 1. variantes explicites -> UNE seule regex (alternance, plus longues d'abord),
        #    pour qu'un remplacement ne soit jamais re-remplacé.
        variant_entries: list[tuple[str, Term]] = []
        for t in terms:
            forms = list(t.variantes)
            if t.is_acronym:
                forms.append(t.canonique)            # « lspd » -> « LSPD »
            for v in forms:
                if v and v.strip():
                    variant_entries.append((v, t))
        for c in self.lex.codes:
            for v in c.variantes:
                if v and v.strip():
                    variant_entries.append((v, Term(canonique=c.code, categorie="code")))
        # Formes canoniques qui CONTIENNENT une variante (« Paleto Bay » ⊃ « paleto ») : elles
        # entrent dans l'alternance comme formes protégées, laissées telles quelles. Sinon la
        # variante se déclenche dans un terme déjà correct (« Paleto Bay » -> « Paleto Bay Bay »)
        # et la normalisation n'est plus idempotente (bug constaté sur la machine cible).
        var_keys = {_match_key(v) for v, _ in variant_entries}
        protected: list[tuple[str, Term]] = []
        for t in terms:
            ck = _match_key(t.canonique)
            if ck and any(k and k != ck and k in ck for k in var_keys):
                protected.append((t.canonique, t))
        self._protected_keys = {_match_key(c) for c, _ in protected}
        variant_entries = sorted(variant_entries + protected, key=lambda e: len(e[0]), reverse=True)
        self._variant_lookup: dict[str, Term] = {}
        alts = []
        for v, t in variant_entries:
            key = _match_key(v)
            if not key or key in self._variant_lookup:
                continue
            self._variant_lookup[key] = t
            alts.append(accent_insensitive_pattern(v))
        self._explicit_rx = None
        if alts:
            self._explicit_rx = re.compile(r"(?<![\w])(?:" + "|".join(alts) + r")(?![\w])", re.UNICODE)

        # 3. sigles connus
        self._acronyms = self.lex.acronyms()
        # « Le L.S.P.D. arrive » : le point final du sigle pointé n'est pas une fin de phrase
        acr = sorted({t.canonique for t in self._acronyms.values()}, key=len, reverse=True)
        self._acr_dot_rx = re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, acr)) + r")\.(?=\s+[a-zàâçéèêëîïôûùüÿ0-9])") \
            if acr else None

        # 4. candidats flous
        self._fuzzy_choices: dict[int, list[tuple[str, str, Term]]] = {}
        for t in terms:
            if not t.fuzzy_allowed:
                continue
            for form in [t.canonique] + [v for v in t.variantes if len(fold(v)) >= 5]:
                f = fold(form)
                n = len(f.split())
                self._fuzzy_choices.setdefault(n, []).append((f, phonetic_key(f), t))

        # mots de lieux (pour le contexte « 18 Vespucci » -> 10-8 Vespucci)
        self._place_words = set()
        for t in terms:
            if t.categorie in ("lieu", "poste"):
                for form in [t.canonique] + t.variantes:
                    for w in fold(form).split():
                        if len(w) >= 4:
                            self._place_words.add(w)

    def rebuild(self, lex: Lexicon) -> None:
        self.lex = lex
        self._build()

    # ------------------------------------------------------------------ public
    def normalize(self, text: str) -> NormalizationResult:
        changes: list[Change] = []
        text = self._pass_grade_matricule(text, changes)
        text = self._pass_explicit(text, changes)
        text = self._pass_codes(text, changes)
        text = self._pass_spelled(text, changes)
        if self.fuzzy:
            text = self._pass_fuzzy(text, changes)
        if self._acr_dot_rx is not None:
            text = self._acr_dot_rx.sub(r"\1", text)
        text = _tidy(text)
        return NormalizationResult(text, changes)

    # ------------------------------------------------------------------ passes
    def _pass_explicit(self, text: str, changes: list[Change]) -> str:
        if self._explicit_rx is None:
            return text

        def repl(m: re.Match) -> str:
            src = m.group(0)
            key = _match_key(src)
            term = self._variant_lookup.get(key)
            if term is None or key in self._protected_keys:
                return src
            out = _keep_initial_case(src, term.canonique)
            if src != out:
                changes.append(Change("variante", src, out, m.start()))
            return out

        return self._explicit_rx.sub(repl, text)

    # Grades à niveaux (Officier I-III, Sergent I-III, Lieutenant I-II) : niveau max par grade
    _ROMAN = {1: "I", 2: "II", 3: "III"}

    def _grade_levels(self) -> dict[str, int]:
        levels: dict[str, int] = {}
        for t in self.lex.all_terms():
            m = re.fullmatch(r"([A-Za-zÀ-ÿ\-]+) (I{1,3})", t.canonique)
            if t.categorie == "grade" and m:
                levels[m.group(1)] = max(levels.get(m.group(1), 0), len(m.group(2)))
        return levels

    def _pass_grade_matricule(self, text: str, changes: list[Change]) -> str:
        """« Sergent263 » -> « Sergent II, 63 » ; « officier 1-59 » -> « Officier I, 59 ».

        Whisper colle le niveau du grade au matricule qui suit (« Sergent 2, 63 » prononcé d'une traite),
        constaté sur la machine cible le 26/11/2026. Garde-fous : le nombre entier n'est pas un matricule
        connu, le matricule restant ne commence pas par 0 (« Sergent 208 » reste tel quel), et le niveau
        existe pour ce grade (Lieutenant III n'existe pas).
        """
        levels = getattr(self, "_levels", None)
        if levels is None:
            levels = self._levels = self._grade_levels()
        if not levels:
            return text
        known = {str(a.matricule) for a in self.lex.agents}
        names = "|".join(sorted(map(re.escape, levels), key=len, reverse=True))
        rx = re.compile(rf"(?<![\w])({names})\s*(?:(?P<glued>\d{{3,4}})|(?P<lvl>[1-3]|I{{1,3}})\s*-\s*(?P<mat>\d{{1,3}}))(?![\w-])",
                        re.IGNORECASE)

        def repl(m: re.Match) -> str:
            grade = next(g for g in levels if g.lower() == m.group(1).lower())
            if m.group("glued"):
                num = m.group("glued")
                if num in known:
                    return m.group(0)
                lvl, mat = int(num[0]), num[1:]
            else:
                lv = m.group("lvl")
                lvl, mat = (int(lv) if lv.isdigit() else len(lv)), m.group("mat")
            if not (1 <= lvl <= levels[grade]) or mat.startswith("0"):
                return m.group(0)
            out = f"{grade} {self._ROMAN[lvl]}, {mat}"
            changes.append(Change("grade-matricule", m.group(0), out, m.start()))
            return out

        return rx.sub(repl, text)

    def _pass_codes(self, text: str, changes: list[Change]) -> str:
        matches = find_codes(text, self.lex, self._place_words)
        for m in reversed(matches):
            if text[m.start:m.end] != m.canonical:
                changes.append(Change(m.rule, text[m.start:m.end], m.canonical, m.start))
            text = text[:m.start] + m.canonical + text[m.end:]
        return text

    def _pass_spelled(self, text: str, changes: list[Change]) -> str:
        if not self._acronyms:
            return text
        toks = tokenize(text)
        words = [i for i, t in enumerate(toks) if t.kind == "word"]
        replacements: list[tuple[int, int, str, str]] = []
        p = 0
        while p < len(words):
            done = False
            # fenêtres de 6 mots à 1 mot, la plus longue d'abord
            for L in range(min(6, len(words) - p), 0, -1):
                idx = words[p:p + L]
                # les mots doivent se suivre, séparés seulement par espaces/tirets/points
                if any(toks[k].kind not in ("sep",) for k in range(idx[0] + 1, idx[-1]) if k not in idx):
                    continue
                seg_text = text[toks[idx[0]].start:toks[idx[-1]].end]
                if L == 1:
                    w = toks[idx[0]].folded
                    if len(w) < 4:
                        continue
                    if self._is_common(w):
                        continue
                    options = decode_glued(w)
                else:
                    options = decode_sequence([toks[k].folded for k in idx])
                hits = [a for a in options if a in self._acronyms and len(a) >= 2]
                if not hits:
                    continue
                best = max(hits, key=lambda a: (len(a), self._acronyms[a].priorite))
                canonical = self._acronyms[best].canonique
                # une fenêtre de plusieurs mots doit décoder au moins 3 lettres (« elle es » ≠ LS)
                if L > 1 and len(best) < 3:
                    continue
                if seg_text != canonical:
                    replacements.append((toks[idx[0]].start, toks[idx[-1]].end, canonical, seg_text))
                p += L
                done = True
                break
            if not done:
                p += 1
        for s, e, canonical, before in reversed(replacements):
            changes.append(Change("sigle-epele", before, canonical, s))
            text = text[:s] + canonical + text[e:]
        return text

    def _pass_fuzzy(self, text: str, changes: list[Change]) -> str:
        if not self._fuzzy_choices:
            return text
        toks = tokenize(text)
        words = [i for i, t in enumerate(toks) if t.kind == "word"]
        replacements: list[tuple[int, int, str, str, int]] = []
        taken: set[int] = set()
        for n in sorted(self._fuzzy_choices, reverse=True):
            choices = self._fuzzy_choices[n]
            folded_choices = [c[0] for c in choices]
            for p in range(0, len(words) - n + 1):
                idx = words[p:p + n]
                if any(i in taken for i in idx):
                    continue
                if any(toks[k].kind not in ("sep",) for k in range(idx[0] + 1, idx[-1]) if k not in idx):
                    continue
                window = " ".join(toks[k].folded for k in idx)
                if len(window.replace(" ", "")) < 4:
                    continue
                if all(w in _STOP for w in window.split()):
                    continue
                best = process.extractOne(window, folded_choices, scorer=fuzz.ratio,
                                          score_cutoff=self.fuzzy_phonetic_threshold)
                if not best:
                    continue
                choice_fold, score, ci = best
                choice = choices[ci]
                term = choice[2]
                seg_text = text[toks[idx[0]].start:toks[idx[-1]].end]
                if seg_text == term.canonique:
                    taken.update(idx)
                    continue
                if window == choice_fold:
                    ok = True  # même mot, seule la casse/les accents diffèrent
                else:
                    if self._is_common(window):
                        continue
                    if window[0] != choice_fold[0] and phonetic_key(window)[:1] != choice[1][:1]:
                        continue
                    if abs(len(window) - len(choice_fold)) > 3 + len(choice_fold) // 4:
                        continue
                    same_sound = phonetic_key(window) == choice[1]
                    ok = score >= self.fuzzy_threshold or (same_sound and score >= self.fuzzy_phonetic_threshold)
                if ok:
                    replacements.append((toks[idx[0]].start, toks[idx[-1]].end, term.canonique, seg_text, int(score)))
                    taken.update(idx)
        for s, e, canonical, before, score in sorted(replacements, reverse=True):
            canonical = _keep_initial_case(before, canonical)
            if canonical == before:
                continue
            changes.append(Change(f"flou({score})", before, canonical, s))
            text = text[:s] + canonical + text[e:]
        return text

    def _is_common(self, folded_word: str) -> bool:
        """Mot (ou expression) français courant ? Alors on ne le corrige pas en approximatif."""
        if folded_word in _STOP:
            return True
        if _zipf is None:
            return False
        try:
            return _zipf(folded_word, "fr") >= self.common_word_zipf
        except Exception:
            return False


def _match_key(s: str) -> str:
    """Clé de correspondance : sans accents, casse, séparateurs ni apostrophes."""
    return re.sub(r"[\s\-\._/'’‘`´]", "", fold(s))


def _keep_initial_case(src: str, canonical: str) -> str:
    """« Dispatch » en début de phrase reste capitalisé si la forme canonique est en minuscules."""
    if canonical[:1].islower() and src[:1].isupper():
        return canonical[:1].upper() + canonical[1:]
    return canonical


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()
