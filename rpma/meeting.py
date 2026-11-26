"""Session de réunion : capture des deux pistes (transcription en direct facultative), puis passe finale."""

from __future__ import annotations

import itertools
import json
import logging
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from .asr.segmenter import StreamSegmenter, Utterance
from .audio.track import Track, TrackInfo

log = logging.getLogger(__name__)


def new_meeting_dir(base: Path) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    p = base / stamp
    n = 2
    while p.exists():
        p = base / f"{stamp}_{n}"
        n += 1
    (p / "audio").mkdir(parents=True)
    return p


class _Feeder:
    """Sort l'analyse VAD du thread audio : le callback micro / proccap reste instantané."""

    def __init__(self, seg: StreamSegmenter):
        self.seg = seg
        self.q: queue.Queue = queue.Queue(maxsize=5000)
        self.t = threading.Thread(target=self._run, name=f"vad-{seg.track}", daemon=True)
        self.t.start()

    def feed(self, audio: np.ndarray, t: float) -> None:
        try:
            self.q.put_nowait((audio, t))
        except queue.Full:
            pass

    def _run(self) -> None:
        while True:
            item = self.q.get()
            if item is None:
                break
            try:
                self.seg.feed(*item)
            except Exception:
                log.exception("VAD %s", self.seg.track)

    def close(self) -> None:
        self.q.put(None)
        self.t.join(timeout=10)


class LiveSession:
    """Une réunion : start() -> [pause()/resume()] -> stop() (lance la passe finale)."""

    def __init__(self, services, mic_device: str | int | None = None, target: str | None = None,
                 title: str = "", capture_mic: bool = True, capture_app: bool = True):
        self.s = services
        self.cfg = services.cfg
        self.mic_device = mic_device if mic_device not in ("", None) else self.cfg.audio.micro.peripherique
        self.target = target or self.cfg.audio.application.cible
        self.title = title
        self.capture_mic, self.capture_app = capture_mic, capture_app
        self.dir: Path | None = None
        self.state = "pret"   # pret | enregistrement | pause | arret | traitement | termine | erreur
        self.t0 = 0.0
        self.started_at = None
        self._tracks: dict[str, Track] = {}
        self._segmenters: dict[str, StreamSegmenter] = {}
        self._feeders: list[_Feeder] = []
        self._mic = None
        self._app = None
        self._q: queue.PriorityQueue = queue.PriorityQueue()
        self._seq = itertools.count()
        self._asr_thread: threading.Thread | None = None
        self._stop_asr = threading.Event()
        self._live_file = None
        self._live_identifier = None
        self.segments: list[dict] = []
        self.latencies: list[float] = []
        self.perf = None
        self.app_status = ""
        self._paused_total = 0.0
        self._pause_t = None
        self._done_uids: set[tuple[str, int]] = set()

    # ------------------------------------------------------------------ démarrage
    def start(self) -> Path:
        from .audio.mic import MicCapture, resolve_device
        from .audio.proccap import ResilientProcessCapture, find_helper
        from .audio.processes import resolve_target
        from .perf import PerfMonitor

        cfg = self.cfg
        self.dir = new_meeting_dir(self.s.meetings_dir)
        ext = ".flac" if cfg.audio.format_brut == "flac" else ".wav"
        self.t0 = time.perf_counter()
        self.started_at = datetime.now()
        self._live_file = open(self.dir / "direct.jsonl", "a", encoding="utf-8")

        # Le LLM d'un compte rendu récent peut encore occuper la VRAM (keep_alive d'Ollama) :
        # on le libère pour le jeu. En arrière-plan, l'appel à Ollama ne doit pas retarder le départ.
        threading.Thread(target=self.s.llm().unload, name="llm-unload", daemon=True).start()

        # moteur live (chargé avant la capture pour ne pas perdre les premières secondes)
        if cfg.asr.live.activer:
            engine = self.s.live_engine()
            self.s.bus.publish("status", etat="chargement", message=f"Chargement de {cfg.asr.modele_live}…")
            engine.load()
        # identification vocale en direct : seulement avec le direct (sinon rien sur le GPU pendant le jeu)
        if cfg.asr.live.activer and cfg.asr.live.identifier_locuteurs and self.capture_app:
            self._setup_live_identifier()

        vad = cfg.asr.vad
        live = cfg.asr.live

        def make_segmenter(track: str) -> StreamSegmenter:
            return StreamSegmenter(track, self._on_utterance, self._on_partial, threshold=vad.seuil,
                                   min_speech_ms=vad.duree_min_parole_ms, min_silence_ms=300,
                                   end_silence_s=live.silence_fin_s, max_len_s=live.fenetre_max_s,
                                   partial_interval_s=live.partiel_intervalle_s)

        errors = []
        if self.capture_mic:
            try:
                dev = resolve_device(self.mic_device, cfg.audio.micro.api)
                seg = make_segmenter("micro") if live.activer else None
                mic_track = Track(TrackInfo("micro", int(dev["rate"]), 1), self.t0, self.dir / "audio" / f"micro{ext}",
                                  on_audio16k=self._feeder(seg), gain_db=cfg.audio.micro.gain_db)
                self._tracks["micro"] = mic_track
                if seg:
                    self._segmenters["micro"] = seg
                # Une variable PAR piste, liée à la création du callback (mic_track.push) : avec une variable
                # « tr » réutilisée pour la piste application, le callback du micro écrivait dans la piste
                # APPLICATION (liaison tardive des lambdas Python) -> piste micro vide (zéros), voix de
                # l'utilisateur mélangée au son du jeu. Bug constaté sur la machine cible le 26/11/2026.
                self._mic = MicCapture(dev, mic_track.push)
                self._mic.start()
            except Exception as e:
                errors.append(f"micro : {e}")
                log.exception("micro")
        if self.capture_app:
            try:
                helper = find_helper(cfg.native_dir)
                app_cfg = cfg.audio.application
                rate, ch = int(app_cfg.frequence), int(app_cfg.canaux)
                seg = make_segmenter("application") if live.activer else None
                app_track = Track(TrackInfo("application", rate, ch), self.t0, self.dir / "audio" / f"application{ext}",
                                  on_audio16k=self._feeder(seg))
                self._tracks["application"] = app_track
                if seg:
                    self._segmenters["application"] = seg
                profiles = dict(app_cfg.profils)
                self._app = ResilientProcessCapture(
                    helper, lambda: resolve_target(self.target, profiles), rate, ch,
                    on_audio=app_track.push, on_status=self._on_app_status,
                    auto_reconnect=app_cfg.reconnexion_auto)
                self._app.start()
            except Exception as e:
                errors.append(f"application : {e}")
                log.exception("application")
        if not self._tracks:
            self.state = "erreur"
            raise RuntimeError("Aucune source audio n'a pu démarrer : " + " ; ".join(errors))

        if cfg.asr.live.activer:
            self._asr_thread = threading.Thread(target=self._asr_loop, name="asr-live", daemon=True)
            self._asr_thread.start()
        if cfg.performance.surveiller:
            self.perf = PerfMonitor(self.dir / "perf.csv", cfg.performance.intervalle_s,
                                    game_pid_fn=lambda: self._app.current_pid if self._app else None)
            self.perf.start()
        self.state = "enregistrement"
        self._write_meta()
        msg = "Enregistrement démarré" + (" (avec erreurs : " + " ; ".join(errors) + ")" if errors else "")
        self.s.bus.publish("status", etat=self.state, reunion=self.dir.name, message=msg)
        return self.dir

    def _feeder(self, seg: StreamSegmenter | None):
        if seg is None:
            return None
        f = _Feeder(seg)
        self._feeders.append(f)
        return f.feed

    def _setup_live_identifier(self) -> None:
        from .speakers.matcher import LiveIdentifier

        try:
            store = self.s.voice_store()
            me = self.s.lexicon.me()
            prints = {a: v for a, v in store.all().items() if not (me and a == me.id)}
            self.s.embedder().load()
            self._live_identifier = LiveIdentifier(prints, self.s.agent_labels(), self.cfg.locuteurs.seuil_similarite)
        except Exception as e:
            log.warning("Identification vocale en direct désactivée : %s", e)
            self._live_identifier = None

    def _on_app_status(self, evt: dict) -> None:
        msg = evt.get("message") or evt.get("event")
        self.app_status = msg
        if evt.get("event") in ("connected", "waiting", "error"):
            self.s.bus.publish("status", etat=self.state, source="application", message=msg)

    # ------------------------------------------------------------------ live ASR
    def _on_utterance(self, utt: Utterance) -> None:
        self._q.put((0, next(self._seq), utt, time.perf_counter()))

    def _on_partial(self, utt: Utterance) -> None:
        # les provisoires ne s'accumulent jamais : on les saute si Whisper est occupé
        if self._q.qsize() < 2:
            self._q.put((1, next(self._seq), utt, time.perf_counter()))

    def _asr_loop(self) -> None:
        engine = self.s.live_engine()
        live = self.cfg.asr.live
        while not self._stop_asr.is_set() or not self._q.empty():
            try:
                prio, _, utt, t_enq = self._q.get(timeout=0.3)
            except queue.Empty:
                continue
            if utt.partial and (utt.track, utt.uid) in self._done_uids:
                continue
            if utt.partial and self._q.qsize() > 0:
                continue  # un énoncé définitif attend : priorité au définitif
            try:
                prompt, hot = self.s.whisper_prompt(engine)
                text = engine.transcribe_chunk(utt.audio, self.cfg.asr.langue, live.beam_size, prompt, hot)
            except Exception as e:
                log.exception("ASR live")
                self.s.bus.publish("error", message=f"Erreur de transcription : {e}")
                continue
            if not text:
                if not utt.partial:
                    self._done_uids.add((utt.track, utt.uid))
                    self.s.bus.publish("partial_clear", track=utt.track, uid=utt.uid)
                continue
            text = self.s.normalizer.normalize(text).text
            speaker, agent_id, score = self._speaker_for(utt)
            seg = {"id": f"{utt.track}-{utt.uid}", "track": utt.track, "uid": utt.uid,
                   "start": round(utt.start, 2), "end": round(utt.end, 2), "speaker": speaker,
                   "agent_id": agent_id, "score": round(score, 2), "text": text, "partial": utt.partial}
            if utt.partial:
                self.s.bus.publish("partial", **seg)
            else:
                self._done_uids.add((utt.track, utt.uid))
                latency = time.perf_counter() - t_enq
                # latence perçue = fin de parole -> affichage (silence de clôture inclus)
                seg["latence_s"] = round(latency + live.silence_fin_s, 2)
                self.latencies.append(seg["latence_s"])
                self.segments.append(seg)
                self.s.bus.publish("segment", **seg)
                if self._live_file:
                    self._live_file.write(json.dumps(seg, ensure_ascii=False) + "\n")
                    self._live_file.flush()

    def _speaker_for(self, utt: Utterance) -> tuple[str, str | None, float]:
        if utt.track == "micro":
            me = self.s.lexicon.me()
            return self.s.me_label(), (me.id if me else None), 1.0
        if self._live_identifier is None or utt.partial:
            return ("Intervenant ?" if utt.partial else "Application"), None, 0.0
        try:
            emb = self.s.embedder().embed(utt.audio)
        except Exception:
            emb = None
        return self._live_identifier.identify(emb)

    # ------------------------------------------------------------------ contrôle
    def pause(self) -> None:
        if self.state == "enregistrement":
            for t in self._tracks.values():
                t.pause(True)
            self._pause_t = time.perf_counter()
            self.state = "pause"
            self.s.bus.publish("status", etat=self.state, message="En pause (rien n'est enregistré)")

    def resume(self) -> None:
        if self.state == "pause":
            for t in self._tracks.values():
                t.pause(False)
            if self._pause_t:
                self._paused_total += time.perf_counter() - self._pause_t
            self.state = "enregistrement"
            self.s.bus.publish("status", etat=self.state, message="Reprise de l'enregistrement")

    def toggle_pause(self) -> None:
        self.pause() if self.state == "enregistrement" else self.resume()

    def stop(self, process: bool = True) -> Path:
        if self.state not in ("enregistrement", "pause"):
            return self.dir
        self.state = "arret"
        self.s.bus.publish("status", etat=self.state, message="Arrêt : finalisation des pistes…")
        end = time.perf_counter()
        if self._mic:
            self._mic.stop()
        if self._app:
            self._app.stop()
        for t in self._tracks.values():
            t.close(end_time=end)
        for f in self._feeders:
            f.close()
        for seg in self._segmenters.values():
            seg.flush()
        self._stop_asr.set()
        if self._asr_thread:
            self._asr_thread.join(timeout=60)
        if self._live_file:
            self._live_file.close()
            self._live_file = None
        perf = self.perf.stop() if self.perf else {}
        self._write_meta(perf=perf, ended=True)
        if process:
            self.state = "traitement"
            self.s.bus.publish("status", etat=self.state, reunion=self.dir.name,
                               message="Passe finale en cours (transcription, intervenants, compte rendu)…")
            threading.Thread(target=self._postprocess, name="postprocess", daemon=True).start()
        else:
            self.state = "termine"
        return self.dir

    def _postprocess(self) -> None:
        from .postprocess import process_meeting

        try:
            self.s.jobs[self.dir.name] = {"etat": "traitement"}
            process_meeting(self.dir, self.s)
            self.state = "termine"
            self.s.jobs[self.dir.name] = {"etat": "termine"}
            self.s.bus.publish("status", etat="termine", reunion=self.dir.name, message="Compte rendu prêt")
        except Exception as e:
            log.exception("passe finale")
            self.state = "erreur"
            self.s.jobs[self.dir.name] = {"etat": "erreur", "message": str(e)}
            self.s.bus.publish("error", reunion=self.dir.name, message=f"Passe finale en échec : {e}")

    def _write_meta(self, perf: dict | None = None, ended: bool = False) -> None:
        meta_p = self.dir / "meta.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
        meta.update({
            "titre": self.title, "debut": self.started_at.isoformat(timespec="seconds"),
            "titre_date": self.started_at.strftime("%d/%m/%Y %H:%M") + (f" — {self.title}" if self.title else ""),
            "source_application": (self._app.label if self._app else "—"), "cible": self.target,
            "pistes": list(self._tracks), "asr_live": self.cfg.asr.modele_live,
        })
        if ended:
            meta["fin"] = datetime.now().isoformat(timespec="seconds")
            meta["pause_s"] = round(self._paused_total, 1)
            lat = sorted(self.latencies)
            if lat:
                meta["latence_direct_s"] = {"mediane": lat[len(lat) // 2], "p90": lat[int(len(lat) * 0.9)],
                                            "max": lat[-1], "n": len(lat)}
            meta["performance"] = perf or {}
            meta["etat"] = "a_traiter"
        meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    MIC_SILENCE_ALERT_S = 5.0

    def mic_blocked(self) -> bool:
        """Micro qui ne renvoie que des zéros exacts depuis plus de 5 s (accès bloqué par Windows)."""
        tr = self._tracks.get("micro")
        # durée de la SESSION (pas de la piste) : si le micro n'envoie aucun bloc, la piste reste à 0 s
        elapsed = time.perf_counter() - self.t0 - self._paused_total if self.t0 else 0.0
        return bool(tr and self.state == "enregistrement" and not tr.signal_seen
                    and elapsed > self.MIC_SILENCE_ALERT_S)

    def status(self) -> dict:
        elapsed = time.perf_counter() - self.t0 if self.t0 else 0
        alerts = []
        if self.mic_blocked():
            alerts.append("Le micro ne renvoie que du silence absolu : Windows bloque probablement son accès. "
                          "Paramètres Windows > Confidentialité et sécurité > Microphone : activez « Autoriser les "
                          "applications de bureau à accéder au micro », puis relancez l'outil depuis son raccourci.")
            if not getattr(self, "_mic_alert_sent", False):
                self._mic_alert_sent = True
                log.warning("Micro : uniquement des zéros, accès probablement bloqué par Windows")
                self.s.bus.publish("error", message=alerts[0])
        return {"etat": self.state, "reunion": self.dir.name if self.dir else None, "duree_s": round(elapsed, 1),
                "alertes": alerts,
                "niveaux": {k: round(t.level, 4) for k, t in self._tracks.items()},
                "source_application": self.app_status, "perf": self.perf.latest if self.perf else {},
                "nb_segments": len(self.segments)}


# ------------------------------------------------------------------ inscription des voix
def record_enrollment(services, source: str, seconds: float, mic_device=None, target=None) -> np.ndarray:
    """Enregistre `seconds` secondes depuis le micro ou l'application, retourne l'audio 16 kHz mono."""
    from .audio.track import ASR_RATE, Track, TrackInfo

    chunks: list[np.ndarray] = []
    t0 = time.perf_counter()
    cfg = services.cfg
    if source == "micro":
        from .audio.mic import MicCapture, resolve_device

        dev = resolve_device(mic_device if mic_device not in ("", None) else cfg.audio.micro.peripherique,
                             cfg.audio.micro.api)
        tr = Track(TrackInfo("enr", int(dev["rate"]), 1), t0, None, on_audio16k=lambda a, t: chunks.append(a))
        cap = MicCapture(dev, lambda f, t: tr.push(f, t))
        cap.start()
        time.sleep(seconds)
        cap.stop()
    else:
        from .audio.proccap import ProcessCapture, find_helper
        from .audio.processes import resolve_target

        app = cfg.audio.application
        pid, label = resolve_target(target or app.cible, dict(app.profils))
        if pid is None:
            raise RuntimeError(f"{label} n'est pas lancé")
        tr = Track(TrackInfo("enr", int(app.frequence), int(app.canaux)), t0, None,
                   on_audio16k=lambda a, t: chunks.append(a))
        cap = ProcessCapture(find_helper(cfg.native_dir), pid, int(app.frequence), int(app.canaux),
                             on_audio=lambda f, t: tr.push(f, t))
        cap.start()
        time.sleep(seconds)
        cap.stop()
    tr.close(end_time=t0 + seconds)
    audio = np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
    _ = ASR_RATE
    return audio


def speech_only(audio: np.ndarray) -> np.ndarray:
    """Garde uniquement la parole (VAD) pour une empreinte propre."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        ts = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=100))
        if ts:
            return np.concatenate([audio[t["start"]:t["end"]] for t in ts])
    except Exception:
        pass
    return audio


def enroll_agent(services, agent_id: str, audio16k: np.ndarray, replace: bool = True) -> dict:
    agent = services.lexicon.find_agent(agent_id)
    if agent is None:
        raise ValueError(f"Agent inconnu : {agent_id}")
    speech = speech_only(audio16k)
    dur = len(speech) / 16000
    if dur < 5:
        raise ValueError(f"Pas assez de parole détectée ({dur:.1f} s) : il faut au moins 5 s, idéalement 15-30 s.")
    emb = services.embedder().embed(speech)
    store = services.voice_store()
    path = store.set(agent.id, emb, seconds=dur, replace=replace)
    agent.empreinte = str(path.relative_to(services.cfg.knowledge_dir)).replace("\\", "/")
    services.lexicon.save_agents()
    return {"agent": agent.label, "parole_s": round(dur, 1), "empreinte": agent.empreinte}
