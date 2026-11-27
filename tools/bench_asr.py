"""Banc d'essai ASR sur CE matériel : modèle × précision -> vitesse, VRAM, WER (brut / après lexique).

    python tools\\bench_asr.py                                   # large-v3 et large-v3-turbo, float16 / int8_float16
    python tools\\bench_asr.py --modeles large-v3 medium --types float16
    python tools\\bench_asr.py --device cpu --types int8          # sans GPU

Utilise le jeu de test (tools/make_testset.py). Les résultats sont ajoutés à docs/BENCHMARKS.md
pour justifier le choix d'asr.modele_final (la meilleure qualité dans un temps raisonnable).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rpma import env  # noqa: E402

env.setup()

from rpma.config import Config  # noqa: E402
from rpma.lexicon.model import Lexicon  # noqa: E402
from rpma.lexicon.normalizer import Normalizer  # noqa: E402
from rpma.lexicon.prompt import build_prompt  # noqa: E402
from tools.eval_testset import TESTSET, append_benchmarks, load_reference, term_recall, wer  # noqa: E402


def vram_used_mb() -> float | None:
    try:
        import pynvml

        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        return pynvml.nvmlDeviceGetMemoryInfo(h).used / 2**20
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jeu", default=str(TESTSET))
    ap.add_argument("--modeles", nargs="+", default=["large-v3-turbo", "large-v3"])
    ap.add_argument("--types", nargs="+", default=["float16", "int8_float16"])
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--repetitions", type=int, default=2)
    args = ap.parse_args()

    from rpma.asr.engine import WhisperEngine
    from rpma.audio.track import load_track_16k

    cfg = Config.load()
    jeu = Path(args.jeu)
    ref = load_reference(jeu)
    lex = Lexicon.load(cfg.knowledge_dir)
    norm = Normalizer(lex)
    tracks = {p: load_track_16k(jeu / "audio" / f"{p}.wav") for p in ("micro", "application")}
    ref_txt = {p: " ".join(r["reference"] for r in ref["segments"] if r["piste"] == p) for p in tracks}
    audio_s = sum(len(a) for a in tracks.values()) / 16000

    rows = []
    for model in args.modeles:
        for ctype in args.types:
            print(f"\n=== {model} / {ctype} ===")
            base = vram_used_mb()
            t0 = time.perf_counter()
            try:
                eng = WhisperEngine(model, args.device, ctype).load()
            except Exception as e:
                print("  impossible :", e)
                continue
            load_s = time.perf_counter() - t0
            prompt, hot = build_prompt(lex, cfg.asr.prompt.max_tokens, count_tokens=eng.count_tokens)
            # passe finale (fichier entier)
            best = None
            hyp = {}
            for _ in range(args.repetitions):
                t0 = time.perf_counter()
                for p, a in tracks.items():
                    segs = eng.transcribe_full(a, beam_size=cfg.asr.final.beam_size, batch_size=cfg.asr.final.batch_size,
                                               initial_prompt=prompt, hotwords=hot, vad=cfg.asr.vad)
                    hyp[p] = " ".join(s.text for s in segs)
                dt = time.perf_counter() - t0
                best = dt if best is None else min(best, dt)
            peak = vram_used_mb()
            all_ref = " ".join(ref_txt.values())
            all_raw = " ".join(hyp.values())
            all_lex = " ".join(norm.normalize(hyp[p]).text for p in hyp)
            rec_raw, _ = term_recall(all_ref, all_raw, ref["attendus"]["termes"])
            rec_lex, _ = term_recall(all_ref, all_lex, ref["attendus"]["termes"])
            row = {"modele": model, "type": ctype, "device": eng.device, "chargement_s": round(load_s, 1),
                   "rtf_final": round(best / audio_s, 3), "x_temps_reel": round(audio_s / best, 1),
                   "vram_mo": round(peak - base) if (peak and base) else None,
                   "wer_brut": round(wer(all_ref, all_raw), 3), "wer_lexique": round(wer(all_ref, all_lex), 3),
                   "termes_brut": round(rec_raw, 3), "termes_lexique": round(rec_lex, 3)}
            print(json.dumps(row, ensure_ascii=False))
            rows.append(row)
            eng.unload()

    if not rows:
        return
    lines = [f"\n## ASR — {datetime.now():%Y-%m-%d %H:%M} ({rows[0]['device']}, audio {audio_s:.0f} s)\n",
             "| Modèle | Précision | Chargement (s) | × temps réel | VRAM (Mo) | WER brut | WER lexique | Termes brut | Termes lexique |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['modele']} | {r['type']} | {r['chargement_s']} | {r['x_temps_reel']} | "
                     f"{r['vram_mo']} | {r['wer_brut']} | "
                     f"{r['wer_lexique']} | {r['termes_brut']} | {r['termes_lexique']} |")
    print(f"\nRésultats ajoutés à {append_benchmarks(lines)}")


if __name__ == "__main__":
    main()
