"""Indices textuels d'identité, en complément de la voix.

  - auto-présentation : « ici 59 », « ici Kessler », « c'est Navarro », « Kessler à l'appareil »
  - format radio « [destinataire] de [émetteur] » : « Dispatch de 59 » => c'est 59 qui parle
  - interpellation : « Merci Camille », « Hugo, tu… » => la personne nommée NE parle PAS
    (indice négatif) — elle répondra probablement juste après.

Ces indices servent à confirmer ou à nommer un groupe de voix INCONNU ou faiblement
reconnu ; ils n'écrasent jamais une correspondance vocale forte.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from ..lexicon.model import Agent
from ..textnorm import fold


@dataclass
class Hint:
    agent_id: str
    weight: float        # > 0 : c'est probablement lui ; < 0 : ce n'est probablement pas lui
    kind: str
    text: str


def _agent_patterns(agents: list[Agent]) -> list[tuple[re.Pattern, Agent]]:
    pats = []
    for a in agents:
        for form in a.spoken_forms():
            f = fold(form)
            if len(f) < 2:
                continue
            pats.append((re.compile(r"(?<![\w-])" + re.escape(f) + r"(?![\w-])"), a))
    pats.sort(key=lambda p: -len(p[0].pattern))
    return pats


class HintExtractor:
    def __init__(self, agents: list[Agent]):
        self.agents = agents
        self._pats = _agent_patterns(agents)

    def _find(self, s: str) -> list[tuple[int, int, Agent]]:
        out = []
        for rx, a in self._pats:
            for m in rx.finditer(s):
                if not any(o[0] <= m.start() < o[1] for o in out):
                    out.append((m.start(), m.end(), a))
        return sorted(out, key=lambda x: x[0])

    def extract(self, text: str) -> list[Hint]:
        s = fold(text)
        hints: list[Hint] = []
        radio_spans: list[tuple[int, int]] = []
        # Format radio en début d'énoncé : « <destinataire> de <émetteur>, … »
        m = _RADIO_RX.match(s)
        if m:
            for _st, _en, a in self._find(m.group("emit")):
                hints.append(Hint(a.id, 1.0, "radio-emetteur", text))
            for _st, _en, a in self._find(m.group("dest")):
                hints.append(Hint(a.id, -0.7, "radio-destinataire", text))
            radio_spans.append((0, m.end()))
        for start, end, a in self._find(s):
            if any(rs <= start < re_ for rs, re_ in radio_spans):
                continue
            before = s[max(0, start - 25):start]
            after = s[end:end + 25]
            if re.search(r"(ici|c'est|moi c'est|je suis|ici l'agent|ici l'officier|ici le sergent)\s*$", before) \
                    or re.match(r"\s*(a l'appareil|en ligne|j'ecoute)", after):
                hints.append(Hint(a.id, 1.0, "presentation", text))
            elif re.search(r"(merci|bonjour|salut|bien recu|ok|d'accord|oui|non|dis|ecoute)\s*,?\s*$", before) \
                    or re.match(r"\s*,\s*(tu|vous|est-ce|peux|pourrais|t'as|tu as)", after):
                hints.append(Hint(a.id, -0.5, "interpellation", text))
        return hints


_RADIO_RX = re.compile(r"^\W*(?P<dest>[\w/'-]+(?:\s+[\w'-]+)?)\s+de\s+(?P<emit>[\w/'-]+(?:\s+[\w'-]+)?)\s*[,.;:!]")


def aggregate(cluster_texts: dict[str, list[str]], extractor: HintExtractor) -> dict[str, Counter]:
    """{cluster: Counter(agent_id -> score cumulé)}."""
    out: dict[str, Counter] = defaultdict(Counter)
    for cluster, texts in cluster_texts.items():
        for t in texts:
            for h in extractor.extract(t):
                out[cluster][h.agent_id] += h.weight
    return out
