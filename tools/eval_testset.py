"""Évalue la chaîne complète sur le jeu de test (tools/make_testset.py).

    python tools\\eval_testset.py                       # GPU, modèles de config.yaml
    python tools\\eval_testset.py --asr large-v3-turbo  # autre modèle final
    python tools\\eval_testset.py --sans-llm            # sans relecture ni compte rendu LLM
    python tools\\eval_testset.py --empreinte pyannote  # compare les moteurs d'empreinte vocale
    python tools\\eval_testset.py --direct              # mesure aussi le mode direct (segmentation + identification)

Mesures :
  - WER (taux d'erreur de mots) brut Whisper / après lexique déterministe / après relecture LLM ;
  - rappel des termes du lexique (LSPD, 10-13, Vespucci…) et contrôle des 2 critères
    « lspidi -> LSPD » et « dix-treize -> 10-13 » ;
  - justesse des noms attribués : % des segments (et de la durée) au bon intervenant.
Tout se passe dans un dossier temporaire : votre knowledge/ et vos réunions ne sont pas modifiés.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rpma import env  # noqa: E402

env.setup()

from rpma.config import Config  # noqa: E402
from rpma.textnorm import fold, int_to_words_fr  # noqa: E402


def wer_norm(s: str) -> str:
    """Normalisation pour le WER : minuscules, sans ponctuation, nombres isolés en lettres."""
    s = fold(s)
    s = re.sub(r"(?<![\w-])(\d{1,2})(?![\w-])", lambda m: int_to_words_fr(int(m.group(1))).replace("-", " "), s)
    s = re.sub(r"[^\w\s-]", " ", s)
    s = re.sub(r"(?<!\d)-|-(?!\d)", " ", s)  # garde « 10-13 », casse « dix-sept »
    return " ".join(s.split())


def wer(ref: str, hyp: str) -> float:
    import jiwer

    r, h = wer_norm(ref), wer_norm(hyp)
    if not r:
        return 0.0
    return float(jiwer.wer(r, h))


def term_recall(ref: str, hyp: str, terms: list[str]) -> tuple[float, dict]:
    tot, hit, detail = 0, 0, {}
    for t in terms:
        rx = re.compile(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", 0 if t.isupper() or "-" in t else re.IGNORECASE)
        n_ref = len(rx.findall(ref))
        if not n_ref:
            continue
        n_hyp = len(rx.findall(hyp))
        tot += n_ref
        hit += min(n_ref, n_hyp)
        detail[t] = f"{min(n_ref, n_hyp)}/{n_ref}"
    return (hit / tot if tot else 1.0), detail


def overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jeu", default=str(ROOT / "tests" / "data" / "testset"))
    ap.add_argument("--asr", default=None, help="modèle Whisper final (défaut : config)")
    ap.add_argument("--device", default=None)
    ap.add_argument("--compute", default=None)
    ap.add_argument("--empreinte", default=None, choices=["speechbrain", "pyannote"])
    ap.add_argument("--sans-llm", action="store_true")
    ap.add_argument("--direct", action="store_true")
    ap.add_argument("--garder", action="store_true", help="ne pas supprimer le dossier temporaire")
    args = ap.parse_args()
    jeu = Path(args.jeu)
    ref = json.loads((jeu / "reference.json").read_text(encoding="utf-8"))

    tmp = Path(tempfile.mkdtemp(prefix="rpma_eval_"))
    shutil.copytree(ROOT / "knowledge", tmp / "knowledge", ignore=shutil.ignore_patterns("voix"))
    # le jeu de test utilise les agents d'exemple (Mercier, Kessler, Navarro, Brennan), pas la liste réelle
    shutil.copyfile(ROOT / "tests" / "data" / "agents_exemple.yaml", tmp / "knowledge" / "agents.yaml")
    cfg = Config.load()
    cfg["general"]["dossier_knowledge"] = str(tmp / "knowledge")
    cfg["general"]["dossier_reunions"] = str(tmp / "reunions")
    cfg["general"]["dossier_donnees"] = str(tmp / "data")
    if args.asr:
        cfg["asr"]["modele_final"] = args.asr
    if args.device:
        cfg["asr"]["device"] = args.device
    if args.compute:
        cfg["asr"]["compute_type"] = args.compute
    if args.empreinte:
        cfg["locuteurs"]["empreinte"] = args.empreinte
    if args.sans_llm:
        cfg["lexique"]["correction_llm"] = False
        cfg["llm"]["hote"] = "http://127.0.0.1:9"  # désactive le compte rendu LLM

    from rpma.audio.track import load_track_16k
    from rpma.meeting import enroll_agent
    from rpma.postprocess import process_meeting
    from rpma.services import Services

    s = Services(cfg)
    print("Inscription des voix…")
    t0 = time.perf_counter()
    for wav in sorted((jeu / "inscription").glob("*.wav")):
        print("  ", enroll_agent(s, wav.stem, load_track_16k(wav)))
    t_enroll = time.perf_counter() - t0

    mdir = tmp / "reunions" / "test"
    (mdir / "audio").mkdir(parents=True)
    for f in ("micro.wav", "application.wav"):
        shutil.copy(jeu / "audio" / f, mdir / "audio" / f)
    (mdir / "meta.json").write_text(json.dumps({"titre_date": "Jeu de test", "source_application": "fichier"}), encoding="utf-8")
    print("Passe finale…")
    t0 = time.perf_counter()
    meta = process_meeting(mdir, s)
    t_proc = time.perf_counter() - t0
    data = json.loads((mdir / "transcription.json").read_text(encoding="utf-8"))
    segs = data["segments"]

    results = {"jeu": str(jeu), "duree_audio_s": ref["duree_s"], "asr": cfg.asr.modele_final,
               "device": f"{cfg.asr.device}/{cfg.asr.compute_type}", "empreinte": cfg.locuteurs.empreinte,
               "diarisation": meta.get("diarisation"), "temps_inscription_s": round(t_enroll, 1),
               "temps_traitement_s": round(t_proc, 1), "etapes_s": meta.get("qualite", {}).get("durees_etapes_s")}

    # ---------------------------------------------------------------- WER et termes
    terms = ref["attendus"]["termes"]
    for piste in ("micro", "application", "tout"):
        rsegs = [r for r in ref["segments"] if piste == "tout" or r["piste"] == piste]
        hsegs = [h for h in segs if piste == "tout" or h["track"] == piste]
        r_txt = " ".join(r["reference"] for r in rsegs)
        raw = " ".join(h["text_brut"] for h in hsegs)
        lex = " ".join(s.normalizer.normalize(h["text_brut"]).text for h in hsegs)
        fin = " ".join(h["text"] for h in hsegs)
        results[f"wer_{piste}"] = {"brut": round(wer(r_txt, raw), 3), "lexique": round(wer(r_txt, lex), 3),
                                   "final": round(wer(r_txt, fin), 3)}
        if piste == "tout":
            for name, txt in (("brut", raw), ("lexique", lex), ("final", fin)):
                rec, det = term_recall(r_txt, txt, terms)
                results[f"termes_{name}"] = {"rappel": round(rec, 3), "detail": det}

    # ---------------------------------------------------------------- critères explicites
    def hyp_around(rseg):
        return " ".join(h["text"] for h in segs if overlap(rseg["debut"], rseg["fin"], h["start"], h["end"]) > 0.3)

    def raw_around(rseg):
        return " ".join(h["text_brut"] for h in segs if overlap(rseg["debut"], rseg["fin"], h["start"], h["end"]) > 0.3)

    crit = {}
    for key, line_i, term in (("lspidi->LSPD", 1, "LSPD"), ("dix-treize->10-13", 1, "10-13"),
                              ("dix-sept->10-7", 16, "10-7"), ("elle esse esse de->LSSD", 14, "LSSD")):
        r = ref["segments"][line_i]
        hyp = hyp_around(r)
        crit[key] = {"ok": term in hyp, "brut": raw_around(r), "final": hyp}
    results["criteres"] = crit

    # ---------------------------------------------------------------- intervenants
    ok_n = tot_n = 0
    ok_d = tot_d = 0.0
    per = {}
    confusion = []
    for h in segs:
        cands = [(overlap(r["debut"], r["fin"], h["start"], h["end"]), r) for r in ref["segments"] if r["piste"] == h["track"]]
        ov, r = max(cands, key=lambda c: c[0]) if cands else (0, None)
        if r is None or ov <= 0:
            continue
        dur = h["end"] - h["start"]
        good = h["speaker"] == r["locuteur"]
        tot_n += 1
        tot_d += dur
        ok_n += good
        ok_d += dur if good else 0
        p = per.setdefault(r["locuteur"], [0, 0])
        p[0] += good
        p[1] += 1
        if not good:
            confusion.append({"t": round(h["start"], 1), "attendu": r["locuteur"], "obtenu": h["speaker"], "texte": h["text"][:60]})
    results["intervenants"] = {"segments_corrects": f"{ok_n}/{tot_n}", "precision_segments": round(ok_n / max(1, tot_n), 3),
                               "precision_duree": round(ok_d / max(1e-9, tot_d), 3),
                               "par_intervenant": {k: f"{v[0]}/{v[1]}" for k, v in per.items()}, "erreurs": confusion}
    locs = json.loads((mdir / "locuteurs.json").read_text(encoding="utf-8"))
    results["groupes_voix"] = {k: {"label": v["label"], "score": round(v.get("score", 0), 3), "methode": v["method"]} for k, v in locs.items()}

    # ---------------------------------------------------------------- compte rendu
    cr = mdir / "compte_rendu.json"
    if cr.exists():
        rep = json.loads(cr.read_text(encoding="utf-8"))["compte_rendu"]
        results["compte_rendu"] = {"decisions": len(rep.get("decisions", [])), "taches": len(rep.get("taches", [])),
                                   "sections_agents": len(rep.get("par_agent", []))}

    if args.direct:
        results["direct"] = eval_live(s, jeu, ref)

    out_dir = jeu / "resultats"
    out_dir.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    (out_dir / f"resultats_{stamp}.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.copy(mdir / "transcription.md", out_dir / f"transcription_{stamp}.md")
    if (mdir / "compte_rendu.md").exists():
        shutil.copy(mdir / "compte_rendu.md", out_dir / f"compte_rendu_{stamp}.md")
    print(json.dumps(results, ensure_ascii=False, indent=1))
    if not args.garder:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print("Dossier de travail :", tmp)


def eval_live(s, jeu: Path, ref: dict) -> dict:
    """Simule le direct : segmentation VAD + Whisper live + identification vocale, au fil de l'eau."""
    import numpy as np

    from rpma.asr.segmenter import StreamSegmenter
    from rpma.audio.track import load_track_16k
    from rpma.speakers.matcher import LiveIdentifier

    eng = s.live_engine().load()
    prompt, hot = s.whisper_prompt(eng)
    me = s.lexicon.me()
    ident = LiveIdentifier({a: v for a, v in s.voice_store().all().items() if not (me and a == me.id)},
                           s.agent_labels(), s.cfg.locuteurs.seuil_similarite)
    out = {}
    for piste in ("micro", "application"):
        audio = load_track_16k(jeu / "audio" / f"{piste}.wav")
        utts = []
        seg = StreamSegmenter(piste, utts.append, None, end_silence_s=s.cfg.asr.live.silence_fin_s,
                              max_len_s=s.cfg.asr.live.fenetre_max_s)
        for i in range(0, len(audio), 1600):
            seg.feed(audio[i:i + 1600], i / 16000)
        seg.flush()
        ok = tot = 0
        proc = []
        for u in utts:
            t0 = time.perf_counter()
            text = eng.transcribe_chunk(u.audio, "fr", 1, prompt, hot)
            if piste == "application":
                label, _, _ = ident.identify(s.embedder().embed(u.audio))
            else:
                label = s.me_label()
            proc.append(time.perf_counter() - t0)
            cands = [(overlap(r["debut"], r["fin"], u.start, u.end), r) for r in ref["segments"] if r["piste"] == piste]
            ov, r = max(cands, key=lambda c: c[0])
            if ov > 0 and text:
                tot += 1
                ok += label == r["locuteur"]
        out[piste] = {"enonces": len(utts), "noms_corrects": f"{ok}/{tot}",
                      "temps_traitement_median_s": round(float(np.median(proc)), 2) if proc else None,
                      "latence_estimee_s": round(float(np.median(proc)) + s.cfg.asr.live.silence_fin_s, 2) if proc else None}
    return out


if __name__ == "__main__":
    main()
