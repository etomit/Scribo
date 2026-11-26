"""Passe finale après la réunion : transcription de qualité, intervenants, corrections, compte rendu.

Étapes (chacune publie sa progression sur le bus d'événements) :
  1. chargement des pistes brutes -> 16 kHz mono ;
  2. Whisper « final » (large-v3, beam 5, horodatage au mot) sur la piste micro et la piste application ;
  3. diarisation pyannote de la piste application (repli : regroupement des empreintes par segment) ;
  4. attribution des mots aux tours de parole, construction des segments par intervenant ;
  5. empreintes des groupes de voix -> agents inscrits (cosinus + algorithme hongrois),
     puis indices textuels (« ici 59 »…) pour les groupes inconnus ou faibles ;
  6. suppression des échos (voix du jeu captée par le micro) ;
  7. correction lexique déterministe, puis relecture LLM + RAG ;
  8. compte rendu hiérarchique (LLM), glossaire, écriture Markdown + JSON.
Les modèles sont chargés l'un après l'autre et déchargés pour tenir dans les 16 Go de VRAM.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

import numpy as np
from rapidfuzz import fuzz

from .asr.engine import AsrSegment
from .audio.track import load_track_16k
from .llm.summarizer import summarize
from .report.glossary import build_glossary
from .report.writer import write_report, write_transcript
from .secrets import get_hf_token
from .speakers.diarize import Diarizer, Turn, cluster_audio
from .speakers.hints import HintExtractor, aggregate
from .speakers.matcher import Assignment, assign_clusters

log = logging.getLogger(__name__)
RATE = 16000


class Progress:
    STAGES = [("chargement", 0.03), ("asr_micro", 0.17), ("asr_application", 0.25), ("diarisation", 0.15),
              ("locuteurs", 0.07), ("lexique", 0.03), ("relecture_llm", 0.12), ("compte_rendu", 0.18)]

    def __init__(self, bus, meeting: str):
        self.bus, self.meeting = bus, meeting
        self.base = {}
        acc = 0.0
        for name, w in self.STAGES:
            self.base[name] = (acc, w)
            acc += w
        self.t0 = time.perf_counter()
        self.timings: dict[str, float] = {}
        self._cur = None
        self._cur_t = self.t0

    def stage(self, name: str, frac: float = 0.0, message: str = "") -> None:
        if name != self._cur:
            now = time.perf_counter()
            if self._cur:
                self.timings[self._cur] = round(now - self._cur_t, 1)
            self._cur, self._cur_t = name, now
        b, w = self.base.get(name, (0.0, 0.0))
        if self.bus:
            self.bus.publish("progress", reunion=self.meeting, etape=name, valeur=round(b + w * frac, 3),
                             message=message)

    def done(self) -> None:
        if self._cur:
            self.timings[self._cur] = round(time.perf_counter() - self._cur_t, 1)


# ---------------------------------------------------------------------------- outils
def words_to_speaker_segments(asr: list[AsrSegment], turns: list[Turn], max_gap: float = 1.2) -> list[dict]:
    """Attribue chaque mot au tour de parole qui le recouvre le plus, puis regroupe."""
    turns = sorted(turns, key=lambda t: t.start)
    starts = np.array([t.start for t in turns]) if turns else np.zeros(0)

    def speaker_at(ws: float, we: float) -> str | None:
        if not turns:
            return None
        i = int(np.searchsorted(starts, we))
        best, best_ov = None, 0.0
        for t in turns[max(0, i - 4): i + 1]:
            ov = min(we, t.end) - max(ws, t.start)
            if ov > best_ov:
                best, best_ov = t.speaker, ov
        if best is None:  # mot entre deux tours : le plus proche
            mid = (ws + we) / 2
            near = min(turns, key=lambda t: min(abs(mid - t.start), abs(mid - t.end)))
            if min(abs(mid - near.start), abs(mid - near.end)) < 1.0:
                best = near.speaker
        return best

    out: list[dict] = []
    for seg in asr:
        words = seg.words or []
        if not words:
            spk = speaker_at(seg.start, seg.end) or "SPEAKER_?"
            out.append({"start": seg.start, "end": seg.end, "text": seg.text, "cluster": spk})
            continue
        cur = None
        for w in words:
            spk = speaker_at(w.start, w.end) or (cur["cluster"] if cur else "SPEAKER_?")
            sentence_end = cur is not None and cur["text"].rstrip().endswith((".", "?", "!")) \
                and (cur["end"] - cur["start"]) > 12
            if cur and spk == cur["cluster"] and w.start - cur["end"] <= max_gap and not sentence_end:
                cur["text"] += w.text
                cur["end"] = w.end
            else:
                if cur:
                    out.append(cur)
                cur = {"start": w.start, "end": w.end, "text": w.text, "cluster": spk}
        if cur:
            out.append(cur)
    for s in out:
        s["text"] = " ".join(s["text"].split())
    return [s for s in out if s["text"]]


def speech_units(asr: list[AsrSegment], pause_s: float = 0.5, max_s: float = 4.0) -> list[tuple[float, float]]:
    """Découpe la parole en unités courtes d'après l'horodatage des MOTS.

    Les segments de Whisper (VAD + lots) peuvent durer plus de 30 s et contenir plusieurs
    voix : on coupe à chaque pause ≥ `pause_s` (changement de tour probable) et au plus
    tard après `max_s` secondes (un changement sans pause reste ainsi localisé).
    """
    units: list[tuple[float, float]] = []
    cur: list[float] | None = None
    for seg in asr:
        spans = [(w.start, w.end) for w in seg.words] if seg.words else [(seg.start, seg.end)]
        for ws, we in spans:
            if cur is not None and ws - cur[1] < pause_s and we - cur[0] <= max_s:
                cur[1] = max(cur[1], we)
            else:
                if cur is not None:
                    units.append((cur[0], cur[1]))
                cur = [ws, we]
    if cur is not None:
        units.append((cur[0], cur[1]))
    return units


def _absorb_small_clusters(labels: np.ndarray, X: np.ndarray, durations: list[float],
                           min_cluster_s: float) -> np.ndarray:
    """Rattache chaque unité d'un groupe trop court au groupe principal de centroïde le plus proche.

    Un groupe de quelques secondes donne une empreinte peu fiable : c'est le plus souvent
    de la parole superposée ou un fragment d'une voix déjà présente. S'il n'y a aucun
    groupe principal, rien n'est changé.
    """
    labels = np.asarray(labels).copy()
    total: dict[int, float] = defaultdict(float)
    for lab, d in zip(labels, durations):
        total[int(lab)] += d
    big = [lab for lab, t in total.items() if t >= min_cluster_s]
    if not big or len(big) == len(total):
        return labels
    cent = {}
    for lab in big:
        c = X[labels == lab].mean(axis=0)
        cent[lab] = c / (np.linalg.norm(c) + 1e-9)
    for k, lab in enumerate(labels):
        if int(lab) not in cent:
            labels[k] = max(cent, key=lambda b: float(X[k] @ cent[b]))
    return labels


def fallback_diarize(audio: np.ndarray, asr: list[AsrSegment], embedder, threshold: float = 0.55,
                     pause_s: float = 0.5, max_s: float = 3.0, min_cluster_s: float = 3.0) -> list[Turn]:
    """Diarisation de repli sans pyannote : empreinte par unité de parole + regroupement hiérarchique.

    Les unités trop courtes pour une empreinte (< 0,8 s) prennent la voix de l'unité
    voisine la plus proche dans le temps. Les groupes de moins de `min_cluster_s` secondes
    (souvent de la parole superposée) sont rattachés au groupe principal le plus proche.
    """
    from scipy.cluster.hierarchy import fcluster, linkage

    units = speech_units(asr, pause_s, max_s)
    if not units:
        return []
    embs = [embedder.embed(audio[int(a * RATE):int(b * RATE)]) for a, b in units]
    valid = [i for i, e in enumerate(embs) if e is not None]
    if len(valid) < 2:
        return [Turn(a, b, "SPEAKER_00") for a, b in units]
    X = np.vstack([embs[i] for i in valid])
    labels = fcluster(linkage(X, method="average", metric="cosine"), t=1 - threshold, criterion="distance")
    labels = _absorb_small_clusters(labels, X, [units[i][1] - units[i][0] for i in valid], min_cluster_s)
    lab_of = {i: f"SPEAKER_{int(labels[k]):02d}" for k, i in enumerate(valid)}
    turns: list[Turn] = []
    for i, (a, b) in enumerate(units):
        if i not in lab_of:
            near = min(valid, key=lambda j: min(abs(units[j][1] - a), abs(units[j][0] - b)))
            lab_of[i] = lab_of[near]
        turns.append(Turn(a, b, lab_of[i]))
    return turns


def remove_mic_echo(mic: list[dict], app: list[dict], ratio: int = 80) -> tuple[list[dict], int]:
    """Supprime les segments micro qui répètent un segment application (haut-parleurs sans casque)."""
    kept, dropped = [], 0
    for m in mic:
        echo = False
        for a in app:
            ov = min(m["end"], a["end"]) - max(m["start"], a["start"])
            if ov <= 0:
                continue
            if ov / max(0.1, m["end"] - m["start"]) >= 0.5 and fuzz.partial_ratio(m["text"], a["text"]) >= ratio:
                echo = True
                break
        if echo:
            dropped += 1
        else:
            kept.append(m)
    return kept, dropped


def participants_stats(segments: list[dict], lexicon, assignments: dict[str, dict]) -> list[dict]:
    talk = defaultdict(float)
    count = Counter()
    for s in segments:
        talk[s["speaker"]] += max(0.0, s["end"] - s["start"])
        count[s["speaker"]] += 1
    info = {}
    for a in assignments.values():
        info[a["label"]] = a
    out = []
    for label in sorted(talk, key=lambda x: -talk[x]):
        a = info.get(label, {})
        agent = lexicon.find_agent(a.get("agent_id") or "") if a.get("agent_id") else None
        out.append({"label": label, "agent_id": a.get("agent_id"), "grade": agent.grade if agent else "",
                    "temps_parole": round(talk[label], 1), "nb_interventions": count[label],
                    "method": a.get("method", ""), "score": a.get("score", 0.0)})
    return out


# ---------------------------------------------------------------------------- pipeline
def process_meeting(meeting_dir: Path, services, skip_asr: bool = False) -> dict:
    """Exécute toute la passe finale. Retourne le méta-résumé (et écrit les fichiers)."""
    cfg = services.cfg
    bus = services.bus
    meeting_dir = Path(meeting_dir)
    meta_path = meeting_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    prog = Progress(bus, meeting_dir.name)
    lex = services.lexicon
    me_label = services.me_label()
    me = lex.me()
    q: dict = {}

    services.free_live_models()

    # 1. audio --------------------------------------------------------------------
    prog.stage("chargement", 0, "Chargement des pistes audio")
    tracks = {}
    for name in ("micro", "application"):
        for ext in (".flac", ".wav"):
            p = meeting_dir / "audio" / f"{name}{ext}"
            if p.exists():
                tracks[name] = load_track_16k(p)
                break
    duration = max((len(a) / RATE for a in tracks.values()), default=0.0)
    meta["duree_s"] = round(duration, 1)

    # 2. ASR --------------------------------------------------------------------------
    asr_cache = meeting_dir / "asr_final.json"
    asr_results: dict[str, list[AsrSegment]] = {}
    if skip_asr and asr_cache.exists():
        raw = json.loads(asr_cache.read_text(encoding="utf-8"))
        from .asr.engine import Word

        for k, segs in raw.items():
            asr_results[k] = [AsrSegment(s["start"], s["end"], s["text"], [Word(**w) for w in s.get("words", [])],
                                         s.get("avg_logprob", 0), s.get("no_speech_prob", 0)) for s in segs]
    else:
        engine = services.final_engine().load()
        prompt, hot = services.whisper_prompt(engine)
        for name, stage in (("micro", "asr_micro"), ("application", "asr_application")):
            if name not in tracks:
                continue
            prog.stage(stage, 0, f"Transcription finale ({name})")
            asr_results[name] = engine.transcribe_full(
                tracks[name], language=cfg.asr.langue, beam_size=cfg.asr.final.beam_size,
                batch_size=cfg.asr.final.batch_size, initial_prompt=prompt, hotwords=hot, vad=cfg.asr.vad,
                progress=lambda f, st=stage: prog.stage(st, f))
        engine.unload()
        asr_cache.write_text(json.dumps({k: [asdict(s) for s in v] for k, v in asr_results.items()},
                                        ensure_ascii=False), encoding="utf-8")
    meta["asr_modele"] = cfg.asr.modele_final

    # 3-5. intervenants de la piste application ----------------------------------------
    assignments: dict[str, Assignment] = {}
    app_segments: list[dict] = []
    cluster_embs: dict[str, np.ndarray] = {}
    if "application" in tracks and asr_results.get("application"):
        audio = tracks["application"]
        embedder = services.embedder()
        turns: list[Turn] = []
        prog.stage("diarisation", 0, "Séparation des voix (pyannote)")
        diar = None
        try:
            diar = Diarizer(cfg.locuteurs.diarisation_modele, get_hf_token(), cfg.asr.device)
            turns, _pyannote_embs = diar.run(audio, cfg.locuteurs.nb_min, cfg.locuteurs.nb_max)
            meta["diarisation"] = "pyannote"
        except Exception as e:
            log.warning("pyannote indisponible (%s) : diarisation de repli", e)
            bus.publish("info", message=f"pyannote indisponible ({e}). Diarisation de repli par empreintes.")
            turns = fallback_diarize(audio, asr_results["application"], embedder, cfg.locuteurs.seuil_similarite + 0.1)
            meta["diarisation"] = "repli-empreintes"
        finally:
            if diar is not None:
                diar.unload()
        prog.stage("diarisation", 1.0)

        app_segments = words_to_speaker_segments(asr_results["application"], turns)
        prog.stage("locuteurs", 0, "Reconnaissance des agents inscrits")
        for spk in sorted({t.speaker for t in turns}):
            emb = embedder.embed(cluster_audio(audio, turns, spk))
            if emb is not None:
                cluster_embs[spk] = emb
        store = services.voice_store()
        voiceprints = {a: v for a, v in store.all().items() if not (me and a == me.id)}
        labels = services.agent_labels()
        assignments = assign_clusters(cluster_embs, voiceprints, labels, cfg.locuteurs.seuil_similarite,
                                      cfg.locuteurs.seuil_fort)
        for spk in {s["cluster"] for s in app_segments} - set(assignments):
            assignments[spk] = Assignment(spk, None, "Intervenant ?", 0.0, "inconnu")
        _apply_hints(assignments, app_segments, lex, labels, cfg.locuteurs.seuil_fort, me)
        _renumber_unknowns(assignments)
        for s in app_segments:
            a = assignments[s["cluster"]]
            s["speaker"] = a.label
            s["agent_id"] = a.agent_id
            s["speaker_method"] = a.method
            s["track"] = "application"
        embedder.unload()
        # sauvegarde des empreintes de groupe (apprentissage lors d'un renommage)
        np.savez(meeting_dir / "groupes_voix.npz", **{k: v for k, v in cluster_embs.items()})

    # micro = moi, toujours
    mic_asr = asr_results.get("micro", [])
    mic_turns = [Turn(0.0, duration + 1.0, "MICRO")]
    mic_segments = []
    for seg in words_to_speaker_segments(mic_asr, mic_turns):
        seg.update({"speaker": me_label, "agent_id": me.id if me else None, "speaker_method": "micro",
                    "track": "micro"})
        mic_segments.append(seg)
    mic_segments, echoes = remove_mic_echo(mic_segments, app_segments)
    q["echos_micro_supprimes"] = echoes

    segments = sorted(mic_segments + app_segments, key=lambda s: s["start"])
    for i, s in enumerate(segments):
        s["id"] = i
        s["text_brut"] = s["text"]

    # 7. corrections ------------------------------------------------------------------
    prog.stage("lexique", 0, "Correction lexique")
    n_det = 0
    for s in segments:
        r = services.normalizer.normalize(s["text"])
        s["text"] = r.text
        n_det += len(r.changes)
    q["corrections_lexique"] = n_det

    llm = services.llm()
    journal: list[dict] = []
    if cfg.lexique.correction_llm and llm.available():
        prog.stage("relecture_llm", 0, "Relecture LLM avec lexique et documents")
        rag = None
        try:
            rag = services.rag()
            rag.embedder.device = services.rag_device(busy=False)
            rag.update(lex)
        except Exception as e:
            log.warning("Index documentaire indisponible : %s", e)
            rag = None
        from .llm.corrector import correct_segments

        journal = correct_segments(segments, lex, llm, rag, progress=lambda f: prog.stage("relecture_llm", f))
        if rag is not None:
            rag.embedder.unload()
        # le LLM peut avoir réintroduit une forme orale : on repasse le lexique
        for s in segments:
            s["text"] = services.normalizer.normalize(s["text"]).text
    q["corrections_llm"] = sum(1 for j in journal if j["acceptee"])
    q["corrections_llm_proposees"] = len(journal)
    (meeting_dir / "corrections_llm.json").write_text(json.dumps(journal, ensure_ascii=False, indent=1), encoding="utf-8")

    # 8. compte rendu ------------------------------------------------------------------
    assign_dump = {k: asdict(v) for k, v in assignments.items()}
    assign_dump["MICRO"] = {"cluster": "MICRO", "agent_id": me.id if me else None, "label": me_label,
                            "score": 1.0, "method": "micro"}
    (meeting_dir / "locuteurs.json").write_text(json.dumps(assign_dump, ensure_ascii=False, indent=1), encoding="utf-8")
    participants = participants_stats(segments, lex, assign_dump)
    meta["titre_date"] = meta.get("titre_date") or meeting_dir.name
    meta["qualite"] = q
    write_transcript(meeting_dir, segments, meta)
    report = _make_report(meeting_dir, segments, participants, services, prog, meta)
    prog.done()
    q["duree_traitement_s"] = round(time.perf_counter() - prog.t0, 1)
    q["durees_etapes_s"] = prog.timings
    meta["qualite"] = q
    meta["etat"] = "termine"
    try:  # version d'écoute pour l'interface (non bloquant : la transcription est déjà faite)
        from .audio.mixdown import make_mp3

        make_mp3(meeting_dir, force=True)
    except Exception:
        log.warning("Version MP3 non créée", exc_info=True)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    _write(meeting_dir, segments, participants, report, services, meta)
    bus.publish("progress", reunion=meeting_dir.name, etape="termine", valeur=1.0,
                message=f"Compte rendu prêt ({q['duree_traitement_s']} s)")
    return meta


def _apply_hints(assignments: dict[str, Assignment], app_segments: list[dict], lex, labels: dict, strong: float, me) -> None:
    texts = defaultdict(list)
    for s in app_segments:
        texts[s["cluster"]].append(s["text"])
    scores = aggregate(texts, HintExtractor([a for a in lex.agents if not (me and a.id == me.id)]))
    taken_strong = {a.agent_id for a in assignments.values() if a.method == "voix-forte" and a.agent_id}
    for cluster, counter in scores.items():
        a = assignments.get(cluster)
        if a is None or not counter:
            continue
        agent_id, score = counter.most_common(1)[0]
        if score < 1.0:
            continue
        if a.method == "voix-forte":
            continue  # une correspondance vocale forte n'est jamais écrasée
        if a.agent_id == agent_id:
            a.method = "voix+indice"
            continue
        if agent_id in taken_strong:
            continue
        if a.method == "voix" and score < 2.0:
            continue  # voix faible mais indice unique : on garde la voix
        assignments[cluster] = Assignment(cluster, agent_id, labels.get(agent_id, agent_id), a.score, "indice")


def _renumber_unknowns(assignments: dict[str, Assignment]) -> None:
    n = 1
    for k in sorted(assignments):
        a = assignments[k]
        if a.agent_id is None:
            a.label = f"Intervenant {n}"
            n += 1


def _make_report(meeting_dir, segments, participants, services, prog, meta) -> dict:
    """Récap court (toujours) + compte rendu détaillé (si llm.compte_rendu_detaille)."""
    from .llm.recap import make_recap, roster

    cfg = services.cfg
    llm = services.llm()
    meta["llm_modele"] = cfg.llm.modele
    empty = {"titre": meeting_dir.name, "resume": "", "decisions": [], "taches": [], "points_a_suivre": [],
             "par_agent": [], "incertitudes": [], "detaille": False}
    if not llm.available():
        services.bus.publish("error", message="Ollama n'est pas lancé : pas de récap (transcription disponible). "
                                              "Lancez Ollama puis « Régénérer ».")
        return {**empty, "recap": {"titre": meeting_dir.name, "avis": [],
                                   "points": ["Récap indisponible : Ollama n'était pas lancé"]}}
    detailed = bool(cfg.llm.get("compte_rendu_detaille", False))
    prog.stage("compte_rendu", 0, "Rédaction du récap")
    try:
        span = 0.5 if detailed else 1.0
        recap = make_recap(segments, llm, roster(services.lexicon), cfg.llm.taille_morceau,
                           progress=lambda f: prog.stage("compte_rendu", f * span))
        report = dict(empty, titre=recap["titre"])
        if detailed:
            lex = services.lexicon
            hint = "Codes radio du serveur : " + ", ".join(f"{c.code}={c.signification}" for c in lex.codes[:70])
            report = summarize(segments, llm, participants, hint, cfg.llm.taille_morceau,
                               progress=lambda f: prog.stage("compte_rendu", 0.5 + f * 0.5))
            report["detaille"] = True
        report["recap"] = recap
        return report
    except Exception as e:
        log.exception("Récap LLM impossible")
        services.bus.publish("error", message=f"Récap LLM impossible : {e}")
        return {**empty, "recap": {"titre": meeting_dir.name, "avis": [], "points": [f"Erreur LLM : {e}"]}}
    finally:
        # Récap fini : on rend tout de suite la VRAM au jeu (≈ 9 Go pour gemma4:12b) au lieu
        # d'attendre l'expiration de keep_alive.
        threading.Thread(target=llm.unload, name="llm-unload", daemon=True).start()


def _write(meeting_dir, segments, participants, report, services, meta) -> None:
    from .llm.recap import render_discord

    if report.get("recap"):
        (meeting_dir / "recap.md").write_text(render_discord(report["recap"], meta.get("titre_date", "")),
                                              encoding="utf-8")
    glossary, mentions = build_glossary(segments, services.lexicon)
    write_report(meeting_dir, report, segments, participants, glossary, mentions, meta)


# ---------------------------------------------------------------------------- après coup
def regenerate_report(meeting_dir: Path, services) -> dict:
    """Refait uniquement le compte rendu (LLM) à partir de transcription.json."""
    meeting_dir = Path(meeting_dir)
    data = json.loads((meeting_dir / "transcription.json").read_text(encoding="utf-8"))
    segments, meta = data["segments"], data.get("meta", {})
    assign = json.loads((meeting_dir / "locuteurs.json").read_text(encoding="utf-8")) \
        if (meeting_dir / "locuteurs.json").exists() else {}
    participants = participants_stats(segments, services.lexicon, assign)
    prog = Progress(services.bus, meeting_dir.name)
    report = _make_report(meeting_dir, segments, participants, services, prog, meta)
    _write(meeting_dir, segments, participants, report, services, meta)
    services.bus.publish("progress", reunion=meeting_dir.name, etape="termine", valeur=1.0, message="Compte rendu régénéré")
    return meta


def rename_speaker(meeting_dir: Path, services, old_label: str, agent_id: str | None, new_label: str | None = None,
                   learn: bool = True) -> dict:
    """Renomme un intervenant dans une réunion ; met à jour l'empreinte vocale de l'agent si demandé."""
    meeting_dir = Path(meeting_dir)
    tp = meeting_dir / "transcription.json"
    data = json.loads(tp.read_text(encoding="utf-8"))
    lp = meeting_dir / "locuteurs.json"
    assign = json.loads(lp.read_text(encoding="utf-8")) if lp.exists() else {}
    agent = services.lexicon.find_agent(agent_id) if agent_id else None
    label = agent.label if agent else (new_label or old_label)
    clusters = [k for k, a in assign.items() if a.get("label") == old_label]
    for s in data["segments"]:
        if s["speaker"] == old_label:
            s["speaker"] = label
            s["agent_id"] = agent.id if agent else None
            s["speaker_method"] = "renommage"
    for k in clusters:
        assign[k].update({"label": label, "agent_id": agent.id if agent else None, "method": "renommage"})
    tp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    lp.write_text(json.dumps(assign, ensure_ascii=False, indent=1), encoding="utf-8")
    learned = False
    gp = meeting_dir / "groupes_voix.npz"
    if learn and agent and gp.exists() and services.cfg.locuteurs.apprentissage_renommage:
        embs = np.load(gp)
        store = services.voice_store()
        for k in clusters:
            if k in embs.files and k != "MICRO":
                store.set(agent.id, embs[k], replace=store.get(agent.id) is None)
                learned = True
        if learned and not agent.empreinte:
            agent.empreinte = str(store.path_for(agent.id).relative_to(services.cfg.knowledge_dir))
            services.lexicon.save_agents()
    # met à jour le compte rendu existant sans rappeler le LLM (remplacement du libellé)
    cr = meeting_dir / "compte_rendu.json"
    if cr.exists():
        rep = json.loads(cr.read_text(encoding="utf-8"))
        report = json.loads(json.dumps(rep["compte_rendu"], ensure_ascii=False).replace(
            json.dumps(old_label, ensure_ascii=False)[1:-1], json.dumps(label, ensure_ascii=False)[1:-1]))
        participants = participants_stats(data["segments"], services.lexicon, assign)
        write_transcript(meeting_dir, data["segments"], data.get("meta", {}))
        _write(meeting_dir, data["segments"], participants, report, services, rep.get("meta", {}))
    return {"label": label, "segments": sum(1 for s in data["segments"] if s["speaker"] == label),
            "empreinte_mise_a_jour": learned}
