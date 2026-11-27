"""Association groupes de voix <-> agents inscrits.

- Passe finale : affectation optimale (algorithme hongrois) groupes × agents sur la
  similarité cosinus, avec seuil ; un agent ne peut recevoir qu'un groupe, sauf si
  un second groupe lui ressemble « fortement » (la diarisation coupe parfois une
  même voix en deux) ; les autres deviennent « Intervenant N ».
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .embedder import cosine


@dataclass
class Assignment:
    cluster: str              # étiquette de diarisation (SPEAKER_00…)
    agent_id: str | None      # None = inconnu
    label: str                # nom affiché
    score: float              # similarité cosinus avec l'agent retenu (0 si inconnu)
    method: str               # "voix" | "voix-forte" | "indice" | "inconnu" | "renommage"
    second_best: float = 0.0


def assign_clusters(cluster_embs: dict[str, np.ndarray], voiceprints: dict[str, np.ndarray],
                    labels: dict[str, str], threshold: float, strong: float) -> dict[str, Assignment]:
    """cluster_embs : {cluster: emb} ; voiceprints : {agent_id: emb} ; labels : {agent_id: nom affiché}."""
    from scipy.optimize import linear_sum_assignment

    clusters = list(cluster_embs)
    agents = [a for a in voiceprints if voiceprints[a] is not None]
    result: dict[str, Assignment] = {}
    if not clusters:
        return result
    if not agents:
        return _unknowns(clusters, result)

    S = np.zeros((len(clusters), len(agents)), np.float32)
    for i, c in enumerate(clusters):
        for j, a in enumerate(agents):
            same = cluster_embs[c].shape == voiceprints[a].shape
            S[i, j] = cosine(cluster_embs[c], voiceprints[a]) if same else -1.0

    rows, cols = linear_sum_assignment(-S)
    taken_agents: dict[str, str] = {}
    for i, j in zip(rows, cols):
        if S[i, j] >= threshold:
            c, a = clusters[i], agents[j]
            second = float(np.sort(S[i])[-2]) if len(agents) > 1 else 0.0
            result[c] = Assignment(c, a, labels.get(a, a), float(S[i, j]),
                                   "voix-forte" if S[i, j] >= strong else "voix", second)
            taken_agents[a] = c
    # groupes restants : fusion vers un agent déjà pris si ressemblance forte
    for i, c in enumerate(clusters):
        if c in result:
            continue
        j = int(np.argmax(S[i]))
        if S[i, j] >= strong:
            a = agents[j]
            result[c] = Assignment(c, a, labels.get(a, a), float(S[i, j]), "voix-forte")
    return _unknowns([c for c in clusters if c not in result], result)


def _unknowns(clusters: list[str], result: dict[str, Assignment]) -> dict[str, Assignment]:
    for n, c in enumerate(clusters, 1):
        result[c] = Assignment(c, None, f"Intervenant {n}", 0.0, "inconnu")
    return result
