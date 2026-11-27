"""Interface locale (FastAPI) : http://127.0.0.1:7860, affichée dans une fenêtre Windows dédiée.

N'écoute que sur 127.0.0.1 par défaut : rien n'est exposé sur le réseau.
Par défaut l'interface s'ouvre dans sa propre fenêtre (pywebview + Edge WebView2, intégré à
Windows 11) et non dans un onglet du navigateur ; fermer la fenêtre quitte l'outil.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import shutil
import sys
import threading
import webbrowser
from pathlib import Path

import yaml
from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from ..hotkey import HotkeyManager, beep
from ..lexicon.model import Agent, Lexicon
from .. import __version__
from ..services import Services

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


def create_app(services: Services) -> FastAPI:
    app = FastAPI(title="Scribo", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    @app.middleware("http")
    async def no_cache(request, call_next):
        # La fenêtre (WebView2, profil persistant) gardait l'ancien style.css / app.js après une mise à
        # jour : logo affiché en grand, anciens libellés (constaté sur la machine cible). Tout est local,
        # le cache n'apporte rien : on le désactive pour la page et ses fichiers.
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response
    s = services
    state = {"consent": False}
    lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def meeting_path(mid: str) -> Path:
        p = (s.meetings_dir / mid).resolve()
        if s.meetings_dir.resolve() not in p.parents or not p.is_dir():
            raise HTTPException(404, "Réunion introuvable")
        return p

    def start_session(micro=None, cible=None, titre="", capture_mic=True, capture_app=True):
        from ..meeting import LiveSession

        with lock:
            if s.session is not None and s.session.state in ("enregistrement", "pause", "arret"):
                raise HTTPException(409, "Une réunion est déjà en cours")
            sess = LiveSession(s, micro, cible, titre, capture_mic, capture_app)
            s.session = sess
        try:
            d = sess.start()
        except Exception as e:
            s.bus.publish("error", message=str(e))
            raise HTTPException(500, str(e))
        return d

    # ------------------------------------------------------------------ pages
    @app.get("/", response_class=HTMLResponse)
    def index():
        return asset_versions((STATIC / "index.html").read_text(encoding="utf-8"))

    # ------------------------------------------------------------------ mises à jour
    from .. import updater

    upd = {"disponible": None}
    maj_cfg = s.cfg.get("mises_a_jour", {}) or {}

    def maj_state() -> dict:
        last = updater.last_update(s.cfg.root)
        return {"disponible": upd["disponible"], "dev": updater.is_dev_checkout(s.cfg.root),
                "derniere": last if last and not last.get("vu") else None}

    def maj_loop():
        import time as _t

        _t.sleep(60)   # pas pendant le démarrage
        while maj_cfg.get("actives", True):
            rel = updater.check(maj_cfg.get("depot", updater.DEFAULT_REPO))
            if rel:
                upd["disponible"] = {"version": rel["version"], "notes": rel["notes"]}
            _t.sleep(6 * 3600)

    threading.Thread(target=maj_loop, name="maj", daemon=True).start()

    # ------------------------------------------------------------------ configuration du PC
    pc_state: dict = {"resultat": None}

    def pc_check():
        from .. import sysreq

        try:
            pc_state["resultat"] = sysreq.check(s.cfg.root)
        except Exception:
            log.warning("Vérification de la configuration impossible", exc_info=True)

    threading.Thread(target=pc_check, name="config-pc", daemon=True).start()

    @app.post("/api/maj/vu")
    def maj_vu():
        last = updater.last_update(s.cfg.root)
        if last:
            last["vu"] = True
            updater.record(s.cfg.root, last)
        return {"ok": True}

    @app.post("/api/maj/installer")
    def maj_installer():
        import os
        import subprocess
        import sys

        if updater.is_dev_checkout(s.cfg.root):
            raise HTTPException(409, "Installation de développement : mettez à jour avec git pull")
        busy = s.session is not None and s.session.state in ("enregistrement", "pause", "arret")
        if busy or any(j.get("etat") == "traitement" for j in s.jobs.values()):
            raise HTTPException(409, "Une réunion est en cours ou en traitement : réessayez après")
        # nouveau Scribo qui attend la fin de celui-ci, s'installe la mise à jour au lancement puis s'ouvre
        exe = Path(sys.executable)
        pyw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([str(pyw), "-m", "rpma.bureau", "--attendre", str(os.getpid())], cwd=str(s.cfg.root),
                         creationflags=flags, close_fds=True)
        threading.Timer(0.5, lambda: app.state.quit()).start()
        return {"ok": True}

    @app.get("/api/etat")
    def etat():
        sess = s.session
        llm = s.llm()
        return {
            "session": sess.status() if sess else None,
            "consentement": state["consent"],
            "ollama": llm.available(), "llm_modele": s.cfg.llm.modele,
            "asr_live": s.cfg.asr.modele_live, "asr_final": s.cfg.asr.modele_final,
            "direct": bool(s.cfg.asr.live.activer),
            "raccourcis": {"demarrer_arreter": s.cfg.interface.raccourci_demarrer_arreter,
                           "pause": s.cfg.interface.raccourci_pause},
            "jobs": s.jobs,
            "version": __version__,
            "moi_defini": s.lexicon.me() is not None,
            "config_pc": pc_state["resultat"],
            "maj": maj_state(),
            "historique": list(s.bus.history)[-80:],
        }

    @app.get("/api/sources")
    def sources():
        from ..audio.processes import list_targets

        out = {"micros": [], "cibles": [], "cible_defaut": s.cfg.audio.application.cible,
               "micro_defaut": s.cfg.audio.micro.peripherique}
        try:
            from ..audio.mic import list_input_devices

            out["micros"] = list_input_devices(s.cfg.audio.micro.api)
        except Exception as e:
            out["erreur_micro"] = str(e)
        try:
            out["cibles"] = [t.to_dict() for t in list_targets(dict(s.cfg.audio.application.profils))]
        except Exception as e:
            out["erreur_cibles"] = str(e)
        return out

    # ------------------------------------------------------------------ réunion
    @app.post("/api/reunion/demarrer")
    def demarrer(body: dict = Body(...)):
        if not body.get("consentement"):
            raise HTTPException(400, "Confirmez que les participants ont été prévenus de l'enregistrement.")
        state["consent"] = True
        d = start_session(body.get("micro"), body.get("cible"), body.get("titre", ""),
                          body.get("micro_actif", True), body.get("application_active", True))
        return {"reunion": d.name}

    @app.post("/api/reunion/pause")
    def pause():
        if not s.session:
            raise HTTPException(409, "Aucune réunion")
        s.session.toggle_pause()
        return {"etat": s.session.state}

    @app.post("/api/reunion/arreter")
    def arreter():
        if not s.session:
            raise HTTPException(409, "Aucune réunion")
        d = s.session.stop()
        return {"reunion": d.name if d else None}

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        q = s.bus.subscribe()
        try:
            while True:
                msg = await q.get()
                await websocket.send_text(msg)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            s.bus.unsubscribe(q)

    # ------------------------------------------------------------------ réunions passées
    @app.get("/api/reunions")
    def reunions():
        out = []
        for d in sorted(s.meetings_dir.iterdir(), reverse=True):
            if not d.is_dir():
                continue
            meta = {}
            if (d / "meta.json").exists():
                try:
                    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    pass
            out.append({"id": d.name, "titre": meta.get("titre_date", d.name), "duree_s": meta.get("duree_s"),
                        "etat": s.jobs.get(d.name, {}).get("etat") or meta.get("etat", ""),
                        "compte_rendu": (d / "compte_rendu.md").exists()})
        return out

    @app.get("/api/reunions/{mid}")
    def reunion(mid: str):
        d = meeting_path(mid)
        res = {"id": mid, "fichiers": sorted(p.name for p in d.iterdir() if p.is_file())}
        for name, key in (("meta.json", "meta"), ("compte_rendu.json", "compte_rendu"),
                          ("transcription.json", "transcription")):
            if (d / name).exists():
                res[key] = json.loads((d / name).read_text(encoding="utf-8"))
        if (d / "compte_rendu.md").exists():
            res["markdown"] = (d / "compte_rendu.md").read_text(encoding="utf-8")
        res["audio"] = any((d / "audio" / f).exists() for f in ("reunion.mp3", "micro.flac", "application.flac",
                                                                 "micro.wav", "application.wav"))
        if (d / "recap.md").exists():
            from ..llm.recap import render_html, split_discord

            txt = (d / "recap.md").read_text(encoding="utf-8")
            res["recap"] = {"texte": txt, "messages_discord": split_discord(txt), "html": render_html(txt)}
        if "transcription" not in res and (d / "direct.jsonl").exists():
            res["direct"] = [json.loads(line) for line in (d / "direct.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        return res

    @app.get("/api/reunions/{mid}/audio")
    def audio(mid: str):
        """Version d'écoute MP3 (micro + jeu mélangés), créée à la demande pour les anciennes réunions."""
        from ..audio.mixdown import make_mp3

        d = meeting_path(mid)
        busy = s.session is not None and s.session.dir == d and s.session.state in ("enregistrement", "pause")
        if busy:
            raise HTTPException(409, "Réunion en cours d'enregistrement")
        p = make_mp3(d)
        if p is None:
            raise HTTPException(404, "Aucun enregistrement audio")
        return FileResponse(str(p), media_type="audio/mpeg")

    @app.get("/api/reunions/{mid}/fichier/{name}")
    def fichier(mid: str, name: str):
        d = meeting_path(mid)
        p = (d / name).resolve()
        if d not in p.parents and p.parent != d / "audio":
            raise HTTPException(404)
        if not p.exists():
            p = (d / "audio" / name)
            if not p.exists():
                raise HTTPException(404)
        return FileResponse(str(p), filename=p.name)

    def run_job(mid: str, fn, *args):
        def target():
            s.jobs[mid] = {"etat": "traitement"}
            try:
                fn(*args)
                s.jobs[mid] = {"etat": "termine"}
            except Exception as e:
                log.exception("job %s", mid)
                s.jobs[mid] = {"etat": "erreur", "message": str(e)}
                s.bus.publish("error", reunion=mid, message=str(e))
        threading.Thread(target=target, daemon=True).start()

    @app.post("/api/reunions/{mid}/regenerer")
    def regenerer(mid: str):
        from ..postprocess import regenerate_report

        run_job(mid, regenerate_report, meeting_path(mid), s)
        return {"ok": True}

    @app.post("/api/reunions/{mid}/retraiter")
    def retraiter(mid: str, body: dict = Body(default={})):
        from ..postprocess import process_meeting

        run_job(mid, process_meeting, meeting_path(mid), s, bool(body.get("garder_asr", False)))
        return {"ok": True}

    @app.post("/api/reunions/{mid}/renommer")
    def renommer(mid: str, body: dict = Body(...)):
        from ..postprocess import rename_speaker

        return rename_speaker(meeting_path(mid), s, body["ancien"], body.get("agent_id") or None,
                              body.get("nouveau") or None, bool(body.get("apprendre", True)))

    @app.delete("/api/reunions/{mid}")
    def supprimer_reunion(mid: str):
        shutil.rmtree(meeting_path(mid))
        return {"ok": True}

    # ------------------------------------------------------------------ agents
    @app.get("/api/agents")
    def agents():
        store = s.voice_store()
        return [{**a.to_dict(), "id": a.id, "label": a.label,
                 "voix": store.get(a.id) is not None, "nb_echantillons": store.count(a.id)}
                for a in s.lexicon.agents]

    @app.post("/api/agents")
    def save_agent(body: dict = Body(...)):
        if not (body.get("nom") or body.get("matricule")):
            raise HTTPException(400, "Nom ou matricule requis")
        old_id = body.get("id_original")
        existing = s.lexicon.find_agent(old_id) if old_id else None
        surnoms = body.get("surnoms") or []
        if isinstance(surnoms, str):
            surnoms = [x.strip() for x in surnoms.split(",") if x.strip()]
        fields = dict(matricule=str(body.get("matricule", "")), nom=body.get("nom", ""), grade=body.get("grade", ""),
                      service=body.get("service", "LSPD"), unite=body.get("unite", ""), surnoms=surnoms,
                      moi=bool(body.get("moi", False)), notes=body.get("notes", ""))
        if fields["moi"]:
            for a in s.lexicon.agents:
                a.moi = False
        if existing:
            for k, v in fields.items():
                setattr(existing, k, v)
        else:
            s.lexicon.agents.append(Agent(**fields))
        s.lexicon.save_agents()
        s.reload_lexicon()
        return {"ok": True}

    @app.delete("/api/agents/{aid}")
    def delete_agent(aid: str):
        a = s.lexicon.find_agent(aid)
        if not a:
            raise HTTPException(404)
        s.lexicon.agents.remove(a)
        s.voice_store().delete(a.id)
        s.lexicon.save_agents()
        s.reload_lexicon()
        return {"ok": True}

    @app.post("/api/agents/{aid}/voix")
    async def enroll(aid: str, source: str = Form("micro"), secondes: float = Form(20.0),
                     cible: str = Form(""), micro: str = Form(""), fichier: UploadFile | None = File(None)):
        from ..meeting import enroll_agent, record_enrollment

        if s.session is not None and s.session.state in ("enregistrement", "pause"):
            raise HTTPException(409, "Arrêtez la réunion en cours avant d'inscrire une voix")
        if source == "fichier":
            if fichier is None:
                raise HTTPException(400, "Fichier audio manquant")
            import soundfile as sf

            from ..audio.track import Resampler

            data, rate = sf.read(io.BytesIO(await fichier.read()), dtype="float32", always_2d=True)
            audio = Resampler(rate).process(data.mean(axis=1), last=True)
        else:
            s.bus.publish("info", message=f"Inscription : parlez maintenant pendant {secondes:.0f} s…")
            audio = await asyncio.to_thread(record_enrollment, s, source, float(secondes), micro or None, cible or None)
        try:
            res = await asyncio.to_thread(enroll_agent, s, aid, audio, True)
        except ValueError as e:
            raise HTTPException(400, str(e))
        s.reload_lexicon()
        s.bus.publish("info", message=f"Voix de {res['agent']} enregistrée ({res['parole_s']} s de parole)")
        return res

    # ------------------------------------------------------------------ lexique
    @app.get("/api/lexique", response_class=PlainTextResponse)
    def lexique():
        return (s.cfg.knowledge_dir / "lexique.yaml").read_text(encoding="utf-8")

    @app.put("/api/lexique")
    def save_lexique(body: dict = Body(...)):
        txt = body.get("yaml", "")
        try:
            data = yaml.safe_load(txt) or {}
            Lexicon.from_dicts(data, {})
        except Exception as e:
            raise HTTPException(400, f"YAML invalide : {e}")
        p = s.cfg.knowledge_dir / "lexique.yaml"
        shutil.copy(p, p.with_suffix(".yaml.bak"))
        p.write_text(txt, encoding="utf-8")
        s.reload_lexicon()
        return {"ok": True, "termes": len(s.lexicon.terms), "codes": len(s.lexicon.codes)}

    @app.post("/api/lexique/tester")
    def tester(body: dict = Body(...)):
        r = s.normalizer.normalize(body.get("texte", ""))
        prompt, hot = s.whisper_prompt()
        return {"texte": r.text, "changements": [c.__dict__ for c in r.changes], "prompt": prompt, "hotwords": hot}

    # ------------------------------------------------------------------ documents
    docs_dir = s.cfg.knowledge_dir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    @app.get("/api/documents")
    def documents():
        return {"fichiers": [{"nom": p.name, "taille": p.stat().st_size} for p in sorted(docs_dir.iterdir()) if p.is_file()],
                "index": s.rag().stats()}

    @app.post("/api/documents")
    async def upload(fichier: UploadFile = File(...)):
        name = Path(fichier.filename or "document.txt").name
        (docs_dir / name).write_bytes(await fichier.read())
        return {"ok": True, "nom": name}

    @app.delete("/api/documents/{name}")
    def delete_doc(name: str):
        p = (docs_dir / Path(name).name)
        if p.exists():
            p.unlink()
        return {"ok": True}

    @app.post("/api/documents/reindexer")
    async def reindex():
        busy = s.session is not None and s.session.state in ("enregistrement", "pause")
        rag = s.rag()
        rag.embedder.device = s.rag_device(busy)
        res = await asyncio.to_thread(rag.update, s.lexicon, True)
        if not busy:
            rag.embedder.unload()
        return res

    @app.exception_handler(HTTPException)
    async def http_err(_, exc: HTTPException):
        return JSONResponse({"erreur": exc.detail}, status_code=exc.status_code)

    # ------------------------------------------------------------------ raccourcis globaux
    def hk_toggle():
        sess = s.session
        if sess is not None and sess.state in ("enregistrement", "pause"):
            sess.stop()
            if s.cfg.interface.bip:
                beep("stop")
            return
        if not state["consent"]:
            if s.cfg.interface.bip:
                beep("error")
            s.bus.publish("error", message="Raccourci : cochez d'abord « participants prévenus » dans l'interface "
                                           "(une fois par lancement).")
            return
        try:
            start_session()
            if s.cfg.interface.bip:
                beep("start")
        except Exception as e:
            if s.cfg.interface.bip:
                beep("error")
            s.bus.publish("error", message=f"Démarrage impossible : {e}")

    def hk_pause():
        if s.session is not None:
            s.session.toggle_pause()
            if s.cfg.interface.bip:
                beep("pause")

    app.state.hotkeys = HotkeyManager()
    app.state.hotkeys.add(s.cfg.interface.raccourci_demarrer_arreter, hk_toggle)
    app.state.hotkeys.add(s.cfg.interface.raccourci_pause, hk_pause)

    @app.post("/api/consentement")
    def consent(body: dict = Body(...)):
        state["consent"] = bool(body.get("ok"))
        return {"consentement": state["consent"]}

    return app


APP_MUTEX = "ScriboAppMutex"   # même nom que AppMutex dans installer/scribo.iss


def app_mutex():
    """Signale « Scribo est ouvert » à l'installateur / au désinstalleur (ils demandent de le fermer).

    Le mutex nommé vit tant que le processus tourne ; Windows le libère à sa fin."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        return ctypes.windll.kernel32.CreateMutexW(None, False, APP_MUTEX)
    except Exception:
        return None


def run(services: Services, mode: str | None = None) -> None:
    """mode : « fenetre » (défaut), « navigateur » ou « serveur » (sans rien ouvrir)."""
    import uvicorn

    from ..rag.watcher import KnowledgeWatcher

    app = create_app(services)
    cfg = services.cfg.interface
    app.state.mutex = app_mutex()
    app.state.hotkeys.start()
    app.state.quit = lambda: None     # remplacé ci-dessous selon le mode (fenêtre / serveur)

    def on_knowledge_change(paths: set[str]) -> None:
        if any(p.endswith(("lexique.yaml", "agents.yaml")) for p in paths):
            try:
                services.reload_lexicon()
            except Exception:
                return
        busy = services.session is not None and services.session.state in ("enregistrement", "pause")
        if busy:
            return  # réindexation reportée à la fin de la réunion (pas de charge pendant le jeu)
        if services.cfg.rag.surveiller:
            rag = services.rag()
            rag.embedder.device = services.rag_device(False)
            res = rag.update(services.lexicon)
            rag.embedder.unload()
            services.bus.publish("info", message=f"Documents réindexés : {res}")

    watcher = KnowledgeWatcher(services.cfg.knowledge_dir, on_knowledge_change)
    watcher.start()
    url = f"http://{cfg.hote}:{cfg.port}"
    mode = resolve_mode(cfg, mode)
    log.info("Interface : %s (mode %s)", url, mode)
    server = uvicorn.Server(uvicorn.Config(app, host=cfg.hote, port=int(cfg.port), log_level="warning",
                                           timeout_graceful_shutdown=3))
    try:
        if mode == "fenetre" and _webview_available():
            # le serveur tourne dans un thread, la fenêtre dans le thread principal (exigé par pywebview)
            t = threading.Thread(target=server.run, name="uvicorn", daemon=True)
            t.start()
            if _wait_started(server, t):
                _run_window(url, services, app)
            log.info("Fenêtre fermée : arrêt de l'outil")
            server.should_exit = True
            t.join(timeout=10)
        else:
            app.state.quit = lambda: setattr(server, "should_exit", True)
            if mode == "fenetre":
                log.warning("Fenêtre indisponible (pywebview / WebView2 absent) : ouverture dans le navigateur")
            if mode != "serveur":
                threading.Timer(1.5, lambda: webbrowser.open(url)).start()
            server.run()
    finally:
        watcher.stop()
        app.state.hotkeys.stop()
        if services.session is not None and services.session.state in ("enregistrement", "pause"):
            services.session.stop(process=False)
        log.info("Arrêt terminé")


def asset_versions(html: str) -> str:
    """Ajoute ?v=<date de modification> aux fichiers /static/ (contourne tout cache restant)."""
    import re

    def repl(m):
        f = STATIC / m.group(2)
        v = int(f.stat().st_mtime) if f.exists() else 0
        return f'{m.group(1)}/static/{m.group(2)}?v={v}"'

    return re.sub(r'((?:src|href)=")/static/([\w.\-]+)"', repl, html)


# ---------------------------------------------------------------------- fenêtre de bureau
def resolve_mode(interface_cfg: dict, mode: str | None) -> str:
    """Mode d'affichage : celui demandé en ligne de commande, sinon celui de config.yaml."""
    if mode is not None:
        return mode
    if interface_cfg.get("fenetre", True):
        return "fenetre"
    return "navigateur" if interface_cfg.get("ouvrir_navigateur", True) else "serveur"


def _webview_available() -> bool:
    try:
        import webview  # noqa: F401
    except Exception:
        return False
    return True


def _wait_started(server, thread: threading.Thread, timeout_s: float = 30.0) -> bool:
    """Attend que uvicorn écoute (sinon la fenêtre afficherait une page d'erreur)."""
    import time

    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if server.started:
            return True
        if not thread.is_alive():
            log.error("Le serveur de l'interface n'a pas démarré (port %s déjà utilisé ?)", server.config.port)
            return False
        time.sleep(0.05)
    log.error("Le serveur de l'interface n'a pas démarré en %.0f s", timeout_s)
    return False


def recording_in_progress(services: Services) -> bool:
    return services.session is not None and services.session.state in ("enregistrement", "pause")


def _run_window(url: str, services: Services, app=None) -> None:
    """Fenêtre Windows dédiée ; bloque jusqu'à sa fermeture."""
    import webview

    # Identité propre dans la barre des tâches : sinon Windows regroupe la fenêtre sous pythonw.exe
    # et affiche l'icône de Python au lieu du logo.
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Scribo.Interface")
    except Exception:
        pass

    win = webview.create_window("Scribo", url, width=1320, height=900, min_size=(900, 600),
                                text_select=True)

    def on_closing():
        # Fermer pendant une réunion : on demande confirmation (l'audio déjà capté est conservé
        # et la réunion pourra être traitée plus tard depuis la liste des réunions).
        if not recording_in_progress(services):
            return True
        try:
            ok = win.create_confirmation_dialog(
                "Réunion en cours",
                "Une réunion est en cours d'enregistrement.\n\nQuitter arrête l'enregistrement "
                "(l'audio est conservé, le compte rendu pourra être généré plus tard).\n\nQuitter quand même ?")
        except Exception:
            return True
        return bool(ok)

    def on_shown():
        # Lancée depuis un processus masqué (raccourci du Bureau sans console), Windows applique
        # « masqué » au PREMIER affichage de la fenêtre : elle existait mais restait invisible
        # (constaté sur la machine cible). Un second ShowWindow explicite l'affiche.
        try:
            import ctypes

            hwnd = int(win.native.Handle.ToInt64())
            ctypes.windll.user32.ShowWindow(hwnd, 1)        # SW_SHOWNORMAL
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception:
            log.debug("Affichage forcé de la fenêtre impossible", exc_info=True)

    win.events.shown += on_shown
    win.events.closing += on_closing
    if app is not None:
        app.state.quit = win.destroy      # « Mettre à jour et redémarrer »
    # private_mode=False : la page garde ses préférences locales (onglet choisi…) d'une fois sur l'autre
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(services.cfg.root / "data" / "webview"),
                  icon=str(STATIC / "rpma.ico"))
