"""Construction du prompt Whisper (`initial_prompt` + `hotwords`) à partir du lexique.

Whisper accepte ~223 jetons de contexte au total (prompt + hotwords). On y met :
  - hotwords   : les sigles et codes les plus importants (courts, très efficaces) ;
  - initial_prompt : une phrase naturelle en français qui contient les noms d'agents,
    lieux et unités. Écrire « 10-4 » dans le prompt incite aussi Whisper à écrire
    les codes sous cette forme plutôt que « dix-quatre ».
"""

from __future__ import annotations

from typing import Callable

from .model import Lexicon

# Approximation si le tokenizer Whisper n'est pas disponible (≈ 1 jeton / 3 caractères en français).
def _approx_tokens(s: str) -> int:
    return max(1, len(s) // 3)


def build_prompt(lex: Lexicon, max_tokens: int = 200, hotword_share: float = 0.35,
                 count_tokens: Callable[[str], int] | None = None) -> tuple[str, str]:
    """Retourne (initial_prompt, hotwords) sans dépasser `max_tokens` au total."""
    count = count_tokens or _approx_tokens
    hot_budget = int(max_tokens * hotword_share)
    prompt_budget = max_tokens - hot_budget

    # --- hotwords : sigles + codes prioritaires
    acr = sorted((t for t in lex.terms if t.is_acronym), key=lambda t: -t.priorite)
    codes = sorted(lex.codes, key=lambda c: -c.priorite)
    hot_items: list[str] = []
    for item in [t.canonique for t in acr[:12]] + [c.code for c in codes[:10]] + [t.canonique for t in acr[12:]]:
        candidate = ", ".join(hot_items + [item])
        if count(candidate) > hot_budget:
            break
        hot_items.append(item)
    hotwords = ", ".join(hot_items)

    # --- prompt naturel : agents, unités, lieux, termes
    agents = [a.nom for a in lex.agents if a.nom]
    surnoms = [s for a in lex.agents for s in a.surnoms if len(s) > 2]
    lieux = [t.canonique for t in sorted(lex.terms, key=lambda t: -t.priorite) if t.categorie in ("lieu", "poste")]
    unites = [t.canonique for t in sorted(lex.terms, key=lambda t: -t.priorite)
              if t.categorie in ("unite", "canal") and not t.is_acronym]
    autres = [t.canonique for t in sorted(lex.terms, key=lambda t: -t.priorite)
              if t.categorie in ("procedure", "terme", "grade") and not t.is_acronym]

    parts: list[str] = ["Réunion de service du LSPD à Los Santos."]

    def try_add(sentence: str) -> bool:
        candidate = " ".join(parts + [sentence])
        if count(candidate) > prompt_budget:
            return False
        parts.append(sentence)
        return True

    def add_list(prefix: str, items: list[str], suffix: str = ".") -> None:
        chosen: list[str] = []
        for it in items:
            if it in chosen:
                continue
            sent = prefix + ", ".join(chosen + [it]) + suffix
            if count(" ".join(parts + [sent])) > prompt_budget:
                break
            chosen.append(it)
        if chosen:
            parts.append(prefix + ", ".join(chosen) + suffix)

    add_list("Présents : ", agents)
    try_add("Codes radio : 10-4, 10-8, 10-7, 10-13, 10-20, 10-32, Code 4.")
    add_list("Lieux : ", lieux)
    add_list("Unités : ", unites)
    add_list("Termes : ", autres)
    add_list("Surnoms : ", surnoms)
    return " ".join(parts), hotwords
