"""Association groupes de voix <-> agents inscrits.

- Passe finale : affectation optimale (algorithme hongrois) groupes × agents sur la
  similarité cosinus, avec seuil ; un agent ne peut recevoir qu'un groupe, sauf si
  un second groupe lui ressemble « fortement » (la diarisation coupe parfois une
  même voix en deux) ; les autres deviennent « Intervenant N ».
- Direct : identification énoncé par énoncé + regroupement en ligne des inconnus.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np

from .embedder import cosine, l2norm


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
            if cluster_embs[c].shape == voiceprints[a].shape:
                S[i, j] = cosine(cluster_embs[c], voiceprints[a])
            else:
                S[i, j] = -1.0

    rows, cols = linear_sum_assignment(-S)
    taken_agents: dict[str, str] = {}
    for i, j in zip(rows, cols):
        if S[i, j] >= threshold:
            c, a = clusters[i], agents[j]
            sorted_scores = np.sort(S[i])[::-1]
            second = float(sorted_scores[1]) if len(sorted_scores) > 1 else 0.0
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
    n = 1
    for c in clusters:
        result[c] = Assignment(c, None, f"Intervenant {n}", 0.0, "inconnu")
        n += 1
    return result


class LiveIdentifier:
    """Identification en direct (piste application), énoncé par énoncé.

    Les voix inconnues sont regroupées en ligne (« Intervenant 1, 2… ») ; ces étiquettes
    sont provisoires : la passe finale (pyannote) fait foi pour le compte rendu.
    """

    def __init__(self, voiceprints: dict[str, np.ndarray], labels: dict[str, str],
                 threshold: float, cluster_threshold: float = 0.55, smoothing: int = 3):
        self.voiceprints = {k: l2norm(v) for k, v in voiceprints.items()}
        self.labels = labels
        self.threshold = threshold
        self.cluster_threshold = cluster_threshold
        self._unknown: list[tuple[np.ndarray, int]] = []  # (centroïde, n)
        self._lock = threading.Lock()

    def identify(self, emb: np.ndarray | None) -> tuple[str, str | None, float]:
        """Retourne (libellé, agent_id ou None, score)."""
        if emb is None:
            return "Intervenant ?", None, 0.0
        with self._lock:
            best_a, best_s = None, -1.0
            for a, v in self.voiceprints.items():
                if v.shape != emb.shape:
                    continue
                s = cosine(emb, v)
                if s > best_s:
                    best_a, best_s = a, s
            if best_a is not None and best_s >= self.threshold:
                return self.labels.get(best_a, best_a), best_a, best_s
            # regroupement des inconnus
            best_k, best_ks = -1, -1.0
            for k, (centroid, _) in enumerate(self._unknown):
                s = cosine(emb, centroid)
                if s > best_ks:
                    best_k, best_ks = k, s
            if best_k >= 0 and best_ks >= self.cluster_threshold:
                centroid, n = self._unknown[best_k]
                self._unknown[best_k] = (l2norm((centroid * n + emb) / (n + 1)), n + 1)
                return f"Intervenant {best_k + 1}", None, best_ks
            self._unknown.append((emb, 1))
            return f"Intervenant {len(self._unknown)}", None, 0.0
