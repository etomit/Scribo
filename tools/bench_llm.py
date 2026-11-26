"""Banc d'essai des LLM Ollama pour le compte rendu (qualité en français × temps).

    python tools\\bench_llm.py                          # candidats par défaut déjà installés
    python tools\\bench_llm.py --pull                   # télécharge les candidats manquants
    python tools\\bench_llm.py --modeles qwen3:14b mistral-small3.2:24b

Entrée : la transcription de RÉFÉRENCE du jeu de test (pour isoler le LLM des erreurs d'ASR),
dupliquée pour simuler une réunion d'environ une heure si --heure est donné.
Mesures : durée totale, jetons/s, JSON valide, rappel des décisions/tâches attendues, présence
d'une section par agent, noms inventés (hallucinations). Résultats ajoutés à docs/BENCHMARKS.md.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rpma import env  # noqa: E402

env.setup()

from rapidfuzz import fuzz  # noqa: E402

from rpma.config import Config  # noqa: E402
from rpma.llm.client import OllamaClient  # noqa: E402
from rpma.llm.summarizer import summarize  # noqa: E402

CANDIDATS = ["ministral-3:14b", "qwen3:14b", "gemma3:12b", "mistral-small3.2:24b", "gpt-oss:20b", "qwen3:30b-a3b"]


def recall(expected: list[str], found: list[str]) -> float:
    if not expected:
        return 1.0
    hits = sum(1 for e in expected if any(fuzz.token_set_ratio(e.lower(), f.lower()) >= 60 for f in found))
    return hits / len(expected)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jeu", default=str(ROOT / "tests" / "data" / "testset"))
    ap.add_argument("--modeles", nargs="+", default=None)
    ap.add_argument("--pull", action="store_true")
    ap.add_argument("--heure", action="store_true", help="simule une réunion d'une heure (transcription répétée)")
    args = ap.parse_args()
    cfg = Config.load()
    ref = json.loads((Path(args.jeu) / "reference.json").read_text(encoding="utf-8"))
    segs = [{"start": r["debut"], "end": r["fin"], "speaker": r["locuteur"], "text": r["reference"]} for r in ref["segments"]]
    if args.heure:
        rep = max(1, int(3600 / ref["duree_s"]))
        segs = [{**s, "start": s["start"] + k * ref["duree_s"], "end": s["end"] + k * ref["duree_s"]}
                for k in range(rep) for s in segs]
    participants = [{"label": v} for v in ref["locuteurs"].values()]
    labels = set(ref["locuteurs"].values())
    exp = ref["attendus"]
    probe = OllamaClient(cfg.llm.hote)
    if not probe.available():
        print("Ollama n'est pas lancé (ollama serve).")
        return
    installed = probe.models()
    models = args.modeles or CANDIDATS
    rows = []
    for m in models:
        if not any(x == m or x.startswith(m + ":") or x == m + ":latest" for x in installed):
            if not args.pull:
                print(f"- {m} : non installé (ajoutez --pull)")
                continue
            if subprocess.run(["ollama", "pull", m]).returncode != 0:
                continue
        llm = OllamaClient(cfg.llm.hote, m, cfg.llm.contexte, cfg.llm.temperature, keep_alive="1m")
        print(f"\n=== {m} ===")
        t0 = time.perf_counter()
        try:
            rep = summarize(segs, llm, participants, chunk_tokens=cfg.llm.taille_morceau)
            ok = True
        except Exception as e:
            print("  échec :", e)
            rep, ok = {}, False
        dt = time.perf_counter() - t0
        decisions = [d.get("decision", "") for d in rep.get("decisions", [])]
        taches = [f"{t.get('qui', '')} {t.get('quoi', '')} {t.get('echeance', '')}" for t in rep.get("taches", [])]
        agents = {a.get("agent", "") for a in rep.get("par_agent", [])}
        invented = sorted(n for n in agents if n and not any(fuzz.WRatio(n, lab) >= 85 for lab in labels))
        row = {"modele": m, "json_ok": ok, "duree_s": round(dt, 1), "jetons_par_s": llm.last_stats.get("jetons_par_s"),
               "rappel_decisions": round(recall(exp["decisions"], decisions), 2),
               "rappel_taches": round(recall([f"{t['qui']} {t['quoi']} {t['echeance']}" for t in exp["taches"]], taches), 2),
               "sections_agents": f"{len(agents & labels)}/{len(labels)}", "noms_inventes": invented}
        print(json.dumps(row, ensure_ascii=False))
        print("  Résumé :", (rep.get("resume") or "")[:400])
        rows.append(row)
        llm.unload()
    if not rows:
        return
    out = ROOT / "docs" / "BENCHMARKS.md"
    out.parent.mkdir(exist_ok=True)
    lines = [f"\n## LLM — {datetime.now():%Y-%m-%d %H:%M} ({'1 h simulée' if args.heure else 'jeu de test'})\n",
             "| Modèle | JSON valide | Durée (s) | Jetons/s | Rappel décisions | Rappel tâches | Sections agents | Noms inventés |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['modele']} | {'oui' if r['json_ok'] else 'non'} | {r['duree_s']} | {r['jetons_par_s']} | "
                     f"{r['rappel_decisions']} | {r['rappel_taches']} | {r['sections_agents']} | {', '.join(r['noms_inventes']) or '—'} |")
    with out.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\nRésultats ajoutés à {out}. Choisissez le modèle : python -m rpma choisir-llm <modèle>")


if __name__ == "__main__":
    main()
