"""Passe finale après la réunion : transcription de qualité, intervenants, corrections, compte rendu.

Étapes (chacune publie sa progression sur le bus d'événements) :
  1. chargement des pistes brutes -> 16 kHz mono ;
  2. Whisper « final » (large-v3, beam 5, horodatage au mot) sur la piste micro et la piste application ;
  3. diarisation pyannote de la piste application, ou du micro en présentiel (repli : regroupement des
     empreintes par segment) ;
  4. attribution des mots aux tours de parole, construction des segments par intervenant ;
  5. empreintes des groupes de voix -> agents inscrits (cosinus + algorithme hongrois),
     puis indices textuels (« ici 59 »…) pour les groupes inconnus ou faibles ;
  6. suppression des échos (voix du jeu captée par le micro) ;
  7. correction lexique déterministe, puis relecture LLM + RAG ;
  8. compte rendu hiérarchique (LLM), glossaire, écriture Markdown + JSON.
Les modèles sont chargés l'un après l'autre et déchargés pour tenir dans les 16 Go de VRAM.
"""

from __future__ import annotations

import html
import json
import re
import logging
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

import numpy as np
from rapidfuzz import fuzz

from .asr.engine import AsrSegment, Word
from .audio.track import load_track_16k
from .llm.corrector import correct_segments
from .llm.parts import make_parts, render_parts
from .llm.recap import make_recap, render_discord, roster
from .llm.summarizer import summarize
from .llm.trame import write_answers
from .preparation import load_for_meeting
from .report.glossary import build_glossary
from .report.writer import write_report, write_transcript
from .secrets import get_hf_token
from .speakers.diarize import Diarizer, Turn, cluster_audio
from .speakers.embedder import cosine
from .speakers.hints import HintExtractor, aggregate
from .speakers.matcher import Assignment, assign_clusters
from .trame_html import fixed_colors

log = logging.getLogger(__name__)
RATE = 16000


def _read_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _write_json(p: Path, data) -> None:
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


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
PAUSE = "…"


def words_to_speaker_segments(asr: list[AsrSegment], turns: list[Turn], max_gap: float = 1.2,
                              pause_mark: float = 0.0) -> list[dict]:
    """Attribue chaque mot au tour de parole qui le recouvre le plus, puis regroupe.

    pause_mark > 0 (mode mot pour mot) : un silence d'au moins pause_mark secondes entre deux mots d'une même
    personne est écrit « … » (hésitation), sauf s'il y a déjà une ponctuation."""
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
                if pause_mark and w.start - cur["end"] >= pause_mark \
                        and not cur["text"].rstrip().endswith((".", ",", "?", "!", PAUSE, "...", ";", ":")):
                    cur["text"] = cur["text"].rstrip() + PAUSE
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
    def echo(m: dict, a: dict) -> bool:
        ov = min(m["end"], a["end"]) - max(m["start"], a["start"])
        return ov / max(0.1, m["end"] - m["start"]) >= 0.5 and fuzz.partial_ratio(m["text"], a["text"]) >= ratio

    kept = [m for m in mic if not any(echo(m, a) for a in app)]
    return kept, len(mic) - len(kept)


def participants_stats(segments: list[dict], lexicon, assignments: dict[str, dict]) -> list[dict]:
    talk = defaultdict(float)
    count = Counter()
    for s in segments:
        talk[s["speaker"]] += max(0.0, s["end"] - s["start"])
        count[s["speaker"]] += 1
    info = {a["label"]: a for a in assignments.values()}
    out = []
    for label in sorted(talk, key=lambda x: -talk[x]):
        a = info.get(label, {})
        agent = lexicon.find_agent(a["agent_id"]) if a.get("agent_id") else None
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
    meta = _read_json(meta_path)
    prog = Progress(bus, meeting_dir.name)
    lex = services.lexicon
    template = services.template_for(meta.get("modele"))
    meta["modele"], meta["modele_nom"] = template.id, template.nom
    me_label = services.me_label()
    me = lex.me()
    # présentiel : une seule piste (le micro de la salle) où parlent tout le monde, vous compris ;
    # en ligne : micro = vous, piste application = les autres
    room = bool(meta.get("presentiel"))
    voice_track = "micro" if room else "application"
    q: dict = {}
    pause_mark = 0.7 if template.verbatim else 0.0

    services.free_models()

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
        for k, segs in raw.items():
            asr_results[k] = [AsrSegment(s["start"], s["end"], s["text"], [Word(**w) for w in s.get("words", [])],
                                         s.get("avg_logprob", 0), s.get("no_speech_prob", 0)) for s in segs]
    else:
        engine = services.final_engine().load()
        prompt, hot = services.whisper_prompt(engine, template)
        wanted = cfg.asr.final.batch_size
        if engine.fit_batch(wanted) < wanted:
            bus.publish("info", message="La carte graphique est très occupée (application 3D ouverte ?) : transcription en mode "
                                        "économe, plus lente. Fermer les applications gourmandes pendant le traitement l'accélère.")
        q["lots_asr"] = {}
        for name, stage in (("micro", "asr_micro"), ("application", "asr_application")):
            if name not in tracks:
                continue
            prog.stage(stage, 0, f"Transcription finale ({name})")
            # par tranches, lot ajusté à la mémoire libre de la carte (un jeu ouvert peut la saturer en cours de route)
            asr_results[name], q["lots_asr"][name] = engine.transcribe_adaptive(
                tracks[name], batch_size=wanted, language=cfg.asr.langue, beam_size=cfg.asr.final.beam_size,
                initial_prompt=prompt, hotwords=hot, vad=cfg.asr.vad,
                progress=lambda f, st=stage: prog.stage(st, f))
        engine.unload()
        asr_cache.write_text(json.dumps({k: [asdict(s) for s in v] for k, v in asr_results.items()},
                                        ensure_ascii=False), encoding="utf-8")
    meta["asr_modele"] = cfg.asr.modele_final

    # 3-5. intervenants de la piste à plusieurs voix (application, ou micro de la salle en présentiel) ------
    assignments: dict[str, Assignment] = {}
    app_segments: list[dict] = []
    cluster_embs: dict[str, np.ndarray] = {}
    if voice_track in tracks and asr_results.get(voice_track):
        audio = tracks[voice_track]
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
            turns = fallback_diarize(audio, asr_results[voice_track], embedder, cfg.locuteurs.seuil_similarite + 0.1)
            meta["diarisation"] = "repli-empreintes"
        finally:
            if diar is not None:
                diar.unload()
        prog.stage("diarisation", 1.0)

        app_segments = words_to_speaker_segments(asr_results[voice_track], turns, pause_mark=pause_mark)
        prog.stage("locuteurs", 0, "Reconnaissance des participants inscrits")
        for spk in sorted({t.speaker for t in turns}):
            emb = embedder.embed(cluster_audio(audio, turns, spk))
            if emb is not None:
                cluster_embs[spk] = emb
        store = services.voice_store()
        # en présentiel, votre voix est dans la salle : votre empreinte sert aussi à vous reconnaître
        voiceprints = {a: v for a, v in store.all().items() if room or not (me and a == me.id)}
        labels = services.agent_labels()
        assignments = assign_clusters(cluster_embs, voiceprints, labels, cfg.locuteurs.seuil_similarite,
                                      cfg.locuteurs.seuil_fort)
        for spk in {s["cluster"] for s in app_segments} - set(assignments):
            assignments[spk] = Assignment(spk, None, "Intervenant ?", 0.0, "inconnu")
        _apply_hints(assignments, app_segments, lex, labels, me)
        _renumber_unknowns(assignments)
        if template.moteur == "trame":   # entretien : un seul candidat, le reste = recruteurs
            label_candidate(assignments, app_segments, cluster_embs, load_for_meeting(meeting_dir).get("candidat", ""))
        # voix superposées : petits groupes proches d'une personne reconnue, bouts de phrase coupés
        q["voix_superposees_rattachees"] = (
            absorb_overlap_voices(assignments, app_segments, cluster_embs, cfg.locuteurs.seuil_similarite)
            + continue_sentences(app_segments, assignments))
        _number_unknowns(assignments, app_segments)
        for s in app_segments:
            a = assignments[s["cluster"]]
            s.update(speaker=a.label, agent_id=a.agent_id, speaker_method=a.method,
                     track="salle" if room else "application")
        embedder.unload()
        # sauvegarde des empreintes de groupe (apprentissage lors d'un renommage)
        np.savez(meeting_dir / "groupes_voix.npz", **cluster_embs)

    # en ligne : micro = moi, toujours (en présentiel, le micro a déjà été séparé par voix ci-dessus)
    mic_segments: list[dict] = []
    if not room:
        mic_segments = words_to_speaker_segments(asr_results.get("micro", []), [Turn(0.0, duration + 1.0, "MICRO")],
                                                 pause_mark=pause_mark)
        for seg in mic_segments:
            seg.update(speaker=me_label, agent_id=me.id if me else None, speaker_method="micro", track="micro")
        mic_segments, echoes = remove_mic_echo(mic_segments, app_segments)
        q["echos_micro_supprimes"] = echoes
    elif me is not None and not any(a.agent_id == me.id for a in assignments.values()):
        bus.publish("info", message="Présentiel : votre voix n'a pas été reconnue. Inscrivez-la dans « Participants & "
                                    "voix » (ou renommez-vous dans la réunion : Scribo l'apprendra).")

    segments = sorted(mic_segments + app_segments, key=lambda s: s["start"])
    for i, s in enumerate(segments):
        s["id"] = i
        s["text_brut"] = s["text"]

    # 7. corrections ------------------------------------------------------------------
    prog.stage("lexique", 0, "Correction lexique")
    n_det = 0
    if template.lexique_rp:  # modèle hors RP : pas de correction LSPD / codes 10
        for s in segments:
            r = services.normalizer.normalize(s["text"])
            s["text"] = r.text
            n_det += len(r.changes)
    q["corrections_lexique"] = n_det

    llm = services.llm()
    journal: list[dict] = []
    if template.lexique_rp and cfg.lexique.correction_llm and llm.available():
        prog.stage("relecture_llm", 0, "Relecture LLM avec lexique et documents")
        rag = None
        try:
            rag = services.rag(busy=False)
            rag.update(lex)
        except Exception as e:
            log.warning("Index documentaire indisponible : %s", e)
            rag = None
        journal = correct_segments(segments, lex, llm, rag, progress=lambda f: prog.stage("relecture_llm", f))
        if rag is not None:
            rag.embedder.unload()
        # le LLM peut avoir réintroduit une forme orale : on repasse le lexique
        for s in segments:
            s["text"] = services.normalizer.normalize(s["text"]).text
    q["corrections_llm"] = sum(1 for j in journal if j["acceptee"])
    q["corrections_llm_proposees"] = len(journal)
    _write_json(meeting_dir / "corrections_llm.json", journal)

    # 8. compte rendu ------------------------------------------------------------------
    assign_dump = {k: asdict(v) for k, v in assignments.items()}
    if not room:
        assign_dump["MICRO"] = {"cluster": "MICRO", "agent_id": me.id if me else None, "label": me_label,
                                "score": 1.0, "method": "micro"}
    _write_json(meeting_dir / "locuteurs.json", assign_dump)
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
    _write_json(meta_path, meta)
    _write(meeting_dir, segments, participants, report, services, meta)
    bus.publish("progress", reunion=meeting_dir.name, etape="termine", valeur=1.0,
                message=f"Compte rendu prêt ({q['duree_traitement_s']} s)")
    return meta


def _apply_hints(assignments: dict[str, Assignment], app_segments: list[dict], lex, labels: dict, me) -> None:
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


def label_candidate(assignments: dict[str, Assignment], app_segments: list[dict], cluster_embs: dict,
                    name: str = "", same_voice: float = 0.5) -> str | None:
    """Entretien : il n'y a qu'UN candidat. Les recruteurs inscrits sont reconnus à la voix ; parmi les voix
    inconnues, celle qui parle le plus est le candidat (les voix proches de la sienne aussi : la diarisation
    coupe parfois une même voix en deux) ; les autres voix inconnues sont des recruteurs non inscrits."""
    unknown = [k for k, a in assignments.items() if a.agent_id is None]
    if not unknown:
        return None
    talk: Counter = Counter()
    for s in app_segments:
        talk[s["cluster"]] += max(0.0, s["end"] - s["start"])
    main = max(unknown, key=lambda k: talk[k])
    label = f"Candidat — {name.strip()}" if name and name.strip() else "Candidat"
    n = 1
    for k in sorted(unknown, key=lambda k: -talk[k]):
        a = assignments[k]
        same = k == main or (k in cluster_embs and main in cluster_embs
                             and cosine(cluster_embs[k], cluster_embs[main]) >= same_voice)
        if same:
            a.label, a.method = label, "candidat"
        else:
            a.label, a.method = f"Recruteur non identifié {n}", "inconnu"
            n += 1
    return main


def interview_roster(participants: list[dict], lexicon) -> str:
    """Participants d'un entretien avec rôle et matricule (pour écrire « 59 - relance : »)."""
    lines = []
    for p in participants:
        label = p["label"]
        if p.get("method") == "candidat" or label.startswith("Candidat"):
            lines.append(f"- {label} : le candidat")
            continue
        agent = lexicon.find_agent(p["agent_id"]) if p.get("agent_id") else None
        mat = agent.matricule if agent and agent.matricule else ""
        lines.append(f"- {label} : recruteur" + (f", matricule {mat}" if mat else ", matricule inconnu"))
    return "\n".join(lines)


def _talk(app_segments: list[dict]) -> Counter:
    talk: Counter = Counter()
    for s in app_segments:
        talk[s["cluster"]] += max(0.0, s["end"] - s["start"])
    return talk


def _identity(a: Assignment) -> str | None:
    """Personne reconnue : agent inscrit, ou le candidat d'un entretien."""
    return a.agent_id or ("candidat" if a.method == "candidat" else None)


def absorb_overlap_voices(assignments: dict[str, Assignment], app_segments: list[dict], cluster_embs: dict,
                          threshold: float, max_s: float = 20.0, margin: float = 0.1) -> int:
    """Voix superposées : quand deux personnes parlent en même temps, l'empreinte du mélange ne ressemble assez à
    personne et la diarisation en fait une voix de plus (« Intervenant 3 », « Recruteur non identifié 2 »).
    Un groupe inconnu COURT (< max_s secondes en tout) qui ressemble nettement à une personne déjà reconnue DANS
    CETTE RÉUNION (sa voix du jour, pas seulement son inscription) lui est rattaché. Une voix qui ne ressemble à
    personne reste à part (ce peut être une vraie personne de plus). Retourne le nombre de groupes rattachés."""
    talk = _talk(app_segments)
    groups: dict[str, list[str]] = defaultdict(list)
    for k, a in assignments.items():
        if _identity(a) and k in cluster_embs:
            groups[_identity(a)].append(k)
    cent = {}
    for idt, ks in groups.items():
        v = sum(cluster_embs[k] / (np.linalg.norm(cluster_embs[k]) + 1e-9) * max(talk[k], 0.1) for k in ks)
        cent[idt] = v / (np.linalg.norm(v) + 1e-9)
    moved = 0
    for k, a in list(assignments.items()):
        if _identity(a) or k not in cluster_embs or talk[k] >= max_s or not cent:
            continue
        e = cluster_embs[k] / (np.linalg.norm(cluster_embs[k]) + 1e-9)
        sims = sorted(((float(e @ c), idt) for idt, c in cent.items()), reverse=True)
        best, idt = sims[0]
        second = sims[1][0] if len(sims) > 1 else 0.0
        if best >= threshold and best - second >= margin:
            ref = assignments[max(groups[idt], key=lambda c: talk[c])]
            assignments[k] = Assignment(k, ref.agent_id, ref.label, round(best, 3),
                                        ref.method if ref.method == "candidat" else "voix-proche", second)
            moved += 1
    return moved


def continue_sentences(app_segments: list[dict], assignments: dict[str, Assignment], max_len_s: float = 3.0,
                       gap_s: float = 0.6) -> int:
    """Bout de phrase pris par une voix inconnue (souvent pendant une superposition) : un passage court qui CONTINUE
    sans pause la phrase de la personne précédente (« …laisser ma place à d'autres » + « agents qui ») lui revient.
    Retourne le nombre de passages réattribués."""
    unknown = {k for k, a in assignments.items() if not _identity(a)}
    segs = sorted(app_segments, key=lambda s: s["start"])
    n = 0
    for prev, cur in zip(segs, segs[1:]):
        txt = cur["text"].strip()
        if cur["cluster"] not in unknown or prev["cluster"] in unknown or not txt:
            continue
        if cur["end"] - cur["start"] > max_len_s or not 0 <= cur["start"] - prev["end"] <= gap_s:
            continue
        if prev["text"].rstrip().endswith((".", "?", "!")) or not txt[0].islower():
            continue
        cur["cluster"] = prev["cluster"]
        n += 1
    return n


def _number_unknowns(assignments: dict[str, Assignment], app_segments: list[dict]) -> None:
    """Numérote les voix inconnues restantes par temps de parole (« Intervenant 1 », « Recruteur non identifié 1 »)."""
    talk = _talk(app_segments)
    n = 1
    for k in sorted((k for k, a in assignments.items() if not _identity(a) and talk[k] > 0), key=lambda k: -talk[k]):
        a = assignments[k]
        a.label = re.sub(r"\s*\d+$", "", a.label) + f" {n}"
        n += 1


def _renumber_unknowns(assignments: dict[str, Assignment]) -> None:
    n = 1
    for k in sorted(assignments):
        a = assignments[k]
        if a.agent_id is None:
            a.label = f"Intervenant {n}"
            n += 1


def _make_report(meeting_dir, segments, participants, services, prog, meta) -> dict:
    """Rédaction par l'IA locale selon le modèle de la réunion (meta["modele"]).

    Moteurs : « avis » (récap court), « compte_rendu » (détaillé), « parties » (libre : entretien…).
    Le texte final (Markdown compatible Discord) est dans report["sortie"]["texte"].
    """
    cfg = services.cfg
    llm = services.llm()
    template = services.template_for(meta.get("modele"))
    meta["modele"], meta["modele_nom"] = template.id, template.nom
    meta["llm_modele"] = cfg.llm.modele
    empty = {"titre": meeting_dir.name, "resume": "", "decisions": [], "taches": [], "points_a_suivre": [],
             "par_agent": [], "incertitudes": [], "detaille": False}

    def sortie(texte: str, **extra) -> dict:
        return {"modele": template.id, "nom": template.nom, "moteur": template.moteur, "texte": texte, **extra}

    def failed(msg: str) -> dict:
        return {**empty, "sortie": sortie(f"**{template.nom}**\n\n_{msg}_\n")}

    if not llm.available():
        services.bus.publish("error", message="Ollama n'est pas lancé : pas de compte rendu IA (transcription "
                                              "disponible). Lancez Ollama puis « Régénérer ».")
        return failed("Compte rendu indisponible : Ollama n'était pas lancé.")
    prog.stage("compte_rendu", 0, f"Rédaction : {template.nom}")
    step = lambda f: prog.stage("compte_rendu", f)  # noqa: E731
    date_txt = meta.get("titre_date", "")
    try:
        if template.moteur == "avis":
            recap = make_recap(segments, llm, roster(services.lexicon), cfg.llm.taille_morceau,
                               progress=step, template=template)
            report = dict(empty, titre=recap["titre"], recap=recap)
            texte = render_discord(recap, date_txt)
        elif template.moteur == "compte_rendu":
            codes = services.lexicon.codes[:70] if template.lexique_rp else []
            hint = ("Codes radio du serveur : " + ", ".join(f"{c.code}={c.signification}" for c in codes)) if codes else ""
            report = summarize(segments, llm, participants, hint, cfg.llm.taille_morceau, progress=step,
                               template=template)
            report["detaille"] = True
            texte = _render_detailed(report, date_txt)
        elif template.moteur == "trame":
            prep = load_for_meeting(meeting_dir)
            trame_html = prep["html"] if prep.get("modele") == template.id and prep.get("html") else template.trame_html
            parts_txt = interview_roster(participants, services.lexicon)
            res = write_answers(template, trame_html, segments, llm, parts_txt, cfg.llm.taille_morceau,
                                int(cfg.llm.get("contexte_long", 0) or 0), progress=step)
            titre = template.nom + (f" — {prep['candidat']}" if prep.get("candidat") else "")
            return dict(empty, titre=titre, sortie=sortie(res["texte"], html=res["html"], mode=res["mode"],
                                                          preparee=bool(prep)))
        else:
            parts_txt = "\n".join(f"- {p['label']}" + (f" ({p['grade']})" if p.get("grade") else "")
                                  for p in participants)
            res = make_parts(segments, llm, template, parts_txt, cfg.llm.taille_morceau, progress=step)
            report = dict(empty, titre=res["titre"], incertitudes=res["incertitudes"], parties=res)
            texte = render_parts(res, template, date_txt)
        report["sortie"] = sortie(texte)
        return report
    except Exception as e:
        log.exception("Compte rendu LLM impossible")
        services.bus.publish("error", message=f"Compte rendu IA impossible : {e}")
        return failed(f"Erreur de l'IA locale : {e}")
    finally:
        # Fini : on rend tout de suite la VRAM au jeu (≈ 9 Go pour gemma4:12b) au lieu
        # d'attendre l'expiration de keep_alive.
        llm.unload_async()


def _render_detailed(r: dict, date_txt: str) -> str:
    """Version courte (Discord) du compte rendu détaillé ; le détail complet est dans compte_rendu.md."""
    L = [f"**{r.get('titre') or 'Réunion'}**" + (f" — {date_txt}" if date_txt else ""), "", r.get("resume", "").strip(), ""]
    if r.get("decisions"):
        L += ["**Décisions**"] + [f"- {d.get('decision', '')} ({d.get('par', '')})" for d in r["decisions"]] + [""]
    if r.get("taches"):
        L += ["**Tâches**"] + [f"- {t.get('qui', '')} : {t.get('quoi', '')} — {t.get('echeance', 'non précisé')}"
                               for t in r["taches"]] + [""]
    if r.get("points_a_suivre"):
        L += ["**Points à suivre**"] + [f"- {p.get('point', '')}" for p in r["points_a_suivre"]] + [""]
    return "\n".join(L).strip() + "\n"


def _write(meeting_dir, segments, participants, report, services, meta) -> None:
    if report.get("sortie"):
        (meeting_dir / "recap.md").write_text(report["sortie"]["texte"], encoding="utf-8")
        doc = meeting_dir / "document.html"
        if report["sortie"].get("html"):   # trame remplie : mise en forme d'origine (couleurs) conservée
            doc.write_text('<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>'
                           + html.escape(report.get("titre") or "") + "</title></head><body>"
                           + fixed_colors(report["sortie"]["html"]) + "</body></html>", encoding="utf-8")
        elif doc.exists():
            doc.unlink()
    elif report.get("recap"):
        (meeting_dir / "recap.md").write_text(render_discord(report["recap"], meta.get("titre_date", "")),
                                              encoding="utf-8")
    glossary, mentions = build_glossary(segments, services.lexicon)
    write_report(meeting_dir, report, segments, participants, glossary, mentions, meta)


# ---------------------------------------------------------------------------- après coup
def regenerate_report(meeting_dir: Path, services, modele: str | None = None) -> dict:
    """Refait uniquement le compte rendu (LLM) à partir de transcription.json, éventuellement avec un autre modèle."""
    meeting_dir = Path(meeting_dir)
    data = json.loads((meeting_dir / "transcription.json").read_text(encoding="utf-8"))
    segments, meta = data["segments"], data.get("meta", {})
    meta_path = meeting_dir / "meta.json"
    disk_meta = _read_json(meta_path)
    meta["modele"] = modele or disk_meta.get("modele") or meta.get("modele")
    participants = participants_stats(segments, services.lexicon, _read_json(meeting_dir / "locuteurs.json"))
    prog = Progress(services.bus, meeting_dir.name)
    report = _make_report(meeting_dir, segments, participants, services, prog, meta)
    _write(meeting_dir, segments, participants, report, services, meta)
    if meta_path.exists():
        disk_meta.update({"modele": meta["modele"], "modele_nom": meta.get("modele_nom")})
        _write_json(meta_path, disk_meta)
    services.bus.publish("progress", reunion=meeting_dir.name, etape="termine", valeur=1.0,
                         message=f"Compte rendu régénéré ({meta.get('modele_nom')})")
    return meta


def rename_speaker(meeting_dir: Path, services, old_label: str, agent_id: str | None, new_label: str | None = None,
                   learn: bool = True) -> dict:
    """Renomme un intervenant dans une réunion ; met à jour l'empreinte vocale de l'agent si demandé."""
    meeting_dir = Path(meeting_dir)
    tp = meeting_dir / "transcription.json"
    data = json.loads(tp.read_text(encoding="utf-8"))
    lp = meeting_dir / "locuteurs.json"
    assign = _read_json(lp)
    agent = services.lexicon.find_agent(agent_id) if agent_id else None
    label = agent.label if agent else (new_label or old_label)
    clusters = [k for k, a in assign.items() if a.get("label") == old_label]
    agent_id = agent.id if agent else None
    for s in data["segments"]:
        if s["speaker"] == old_label:
            s.update(speaker=label, agent_id=agent_id, speaker_method="renommage")
    for k in clusters:
        assign[k].update(label=label, agent_id=agent_id, method="renommage")
    _write_json(tp, data)
    _write_json(lp, assign)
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
