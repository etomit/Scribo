"""Session de réunion : capture des deux pistes pendant la réunion, puis passe finale à l'arrêt."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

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


class MeetingSession:
    """Une réunion : start() -> [pause()/resume()] -> stop() (lance la passe finale)."""

    def __init__(self, services, mic_device: str | int | None = None, target: str | None = None,
                 title: str = "", capture_mic: bool = True, capture_app: bool = True, modele: str | None = None,
                 presentiel: bool = False):
        self.s = services
        self.cfg = services.cfg
        self.mic_device = mic_device if mic_device not in ("", None) else self.cfg.audio.micro.peripherique
        self.target = target or self.cfg.audio.application.cible
        self.title = title
        # modèle de compte rendu (ce que l'IA produira) : il règle aussi l'amorce Whisper et le lexique RP
        tf = getattr(services, "template_for", None)
        self.template = tf(modele) if tf else None
        # présentiel : tout le monde parle autour de ce PC -> micro seul, voix séparées sur la piste micro
        self.presentiel = bool(presentiel)
        self.capture_mic, self.capture_app = (True, False) if self.presentiel else (capture_mic, capture_app)
        self.dir: Path | None = None
        self.state = "pret"   # pret | enregistrement | pause | arret | traitement | termine | erreur
        self.t0 = 0.0
        self.started_at = None
        self._tracks: dict[str, Track] = {}
        self._mic = None
        self._app = None
        self.perf = None
        self.app_status = "Salle (micro seul)" if self.presentiel else ""
        self._paused_total = 0.0
        self._pause_t = None
        self._mic_alert_sent = False

    # ------------------------------------------------------------------ démarrage
    def start(self) -> Path:
        from .audio.mic import MicCapture, resolve_device
        from .audio.proccap import ResilientProcessCapture, find_helper
        from .audio.processes import resolve_target
        from .perf import PerfMonitor

        cfg = self.cfg
        self.dir = new_meeting_dir(self.s.meetings_dir)
        if self.template is not None and self.template.moteur == "trame":
            from .preparation import attach_to_meeting

            if attach_to_meeting(self.s, self.dir, self.template.id):
                self.s.bus.publish("info", message="Questions préparées rattachées à cet entretien")
        ext = ".flac" if cfg.audio.format_brut == "flac" else ".wav"
        self.t0 = time.perf_counter()
        self.started_at = datetime.now()

        # Le LLM d'un compte rendu récent peut encore occuper la VRAM (keep_alive d'Ollama) :
        # on le libère pour le jeu. En arrière-plan, l'appel à Ollama ne doit pas retarder le départ.
        self.s.llm().unload_async()

        errors = []
        if self.capture_mic:
            try:
                dev = resolve_device(self.mic_device, cfg.audio.micro.api)
                mic_track = Track(TrackInfo("micro", int(dev["rate"]), 1), self.t0, self.dir / "audio" / f"micro{ext}",
                                  gain_db=cfg.audio.micro.gain_db)
                self._tracks["micro"] = mic_track
                # une variable par piste : une variable partagée, liée tardivement, envoyait le micro dans
                # la piste application (bug du 26/11/2026)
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
                app_track = Track(TrackInfo("application", rate, ch), self.t0, self.dir / "audio" / f"application{ext}")
                self._tracks["application"] = app_track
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

        if cfg.performance.surveiller:
            self.perf = PerfMonitor(self.dir / "perf.csv", cfg.performance.intervalle_s,
                                    game_pid_fn=lambda: self._app.current_pid if self._app else None)
            self.perf.start()
        self.state = "enregistrement"
        self._write_meta()
        msg = "Enregistrement démarré" + (" (avec erreurs : " + " ; ".join(errors) + ")" if errors else "")
        self.s.bus.publish("status", etat=self.state, reunion=self.dir.name, message=msg)
        return self.dir

    def _on_app_status(self, evt: dict) -> None:
        msg = evt.get("message") or evt.get("event")
        self.app_status = msg
        if evt.get("event") in ("connected", "waiting", "error"):
            self.s.bus.publish("status", etat=self.state, source="application", message=msg)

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
            "modele": self.template.id if self.template else None,
            "modele_nom": self.template.nom if self.template else None,
            "titre_date": self.started_at.strftime("%d/%m/%Y %H:%M") + (f" — {self.title}" if self.title else ""),
            "source_application": ("Salle (micro seul)" if self.presentiel else (self._app.label if self._app else "—")),
            "cible": None if self.presentiel else self.target, "presentiel": self.presentiel,
            "pistes": list(self._tracks),
        })
        if ended:
            meta["fin"] = datetime.now().isoformat(timespec="seconds")
            meta["pause_s"] = round(self._paused_total, 1)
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
            if not self._mic_alert_sent:
                self._mic_alert_sent = True
                log.warning("Micro : uniquement des zéros, accès probablement bloqué par Windows")
                self.s.bus.publish("error", message=alerts[0])
        return {"etat": self.state, "reunion": self.dir.name if self.dir else None, "duree_s": round(elapsed, 1),
                "alertes": alerts,
                "niveaux": {k: round(t.level, 4) for k, t in self._tracks.items()},
                "source_application": self.app_status, "perf": self.perf.latest if self.perf else {}}


# ------------------------------------------------------------------ inscription des voix
def record_enrollment(services, source: str, seconds: float, mic_device=None, target=None) -> np.ndarray:
    """Enregistre `seconds` secondes depuis le micro ou l'application, retourne l'audio 16 kHz mono."""
    chunks: list[np.ndarray] = []
    t0 = time.perf_counter()
    cfg = services.cfg
    if source == "micro":
        from .audio.mic import MicCapture, resolve_device

        dev = resolve_device(mic_device if mic_device not in ("", None) else cfg.audio.micro.peripherique,
                             cfg.audio.micro.api)
        tr = Track(TrackInfo("enr", int(dev["rate"]), 1), t0, None, on_audio16k=chunks.append)
        cap = MicCapture(dev, tr.push)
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
        tr = Track(TrackInfo("enr", int(app.frequence), int(app.canaux)), t0, None, on_audio16k=chunks.append)
        cap = ProcessCapture(find_helper(cfg.native_dir), pid, int(app.frequence), int(app.canaux), on_audio=tr.push)
        cap.start()
        time.sleep(seconds)
        cap.stop()
    tr.close(end_time=t0 + seconds)
    return np.concatenate(chunks) if chunks else np.zeros(0, np.float32)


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
