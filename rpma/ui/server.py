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
import re
import shutil
import sys
import threading
import time
import webbrowser
from pathlib import Path

import yaml
from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import write_config_values
from ..hotkey import HotkeyManager, beep
from ..lexicon.model import Agent, Lexicon
from ..services import Services

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


def create_app(services: Services) -> FastAPI:
    app = FastAPI(title="Scribo", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    @app.middleware("http")
    async def no_cache(request, call_next):
        # La fenêtre (WebView2, profil persistant) gardait l'ancien style.css / app.js après une mise à
        # jour. Tout est local, le cache n'apporte rien : on le désactive pour la page et ses fichiers.
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response
    s = services
    # presentiel : dernier type de réunion choisi (au départ : celui des Paramètres)
    state = {"consent": False, "presentiel": bool(s.cfg.interface.get("presentiel", False))}
    lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def meeting_path(mid: str) -> Path:
        p = (s.meetings_dir / mid).resolve()
        if s.meetings_dir.resolve() not in p.parents or not p.is_dir():
            raise HTTPException(404, "Réunion introuvable")
        return p

    def start_session(micro=None, cible=None, titre="", capture_mic=True, capture_app=True, modele=None,
                      presentiel=False):
        from ..meeting import MeetingSession

        with lock:
            if s.session is not None and s.session.state in ("enregistrement", "pause", "arret"):
                raise HTTPException(409, "Une réunion est déjà en cours")
            sess = MeetingSession(s, micro, cible, titre, capture_mic, capture_app, modele=modele or None,
                                  presentiel=presentiel)
            s.session = sess
        try:
            return sess.start()
        except Exception as e:
            s.bus.publish("error", message=str(e))
            raise HTTPException(500, str(e))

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
        time.sleep(60)   # pas pendant le démarrage
        while maj_cfg.get("actives", True):
            rel = updater.check(maj_cfg.get("depot", updater.DEFAULT_REPO))
            if rel:
                upd["disponible"] = {"version": rel["version"], "notes": rel["notes"]}
            time.sleep(6 * 3600)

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
            "asr_final": s.cfg.asr.modele_final,
            "raccourcis": hk_specs(),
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

        prefs = s.cfg.interface
        out = {"micros": [], "cibles": [], "cible_defaut": prefs.get("application_preferee") or s.cfg.audio.application.cible,
               "micro_defaut": prefs.get("micro_prefere") or s.cfg.audio.micro.peripherique,
               "presentiel_defaut": bool(prefs.get("presentiel", False))}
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
        state["presentiel"] = bool(body.get("presentiel", False))
        d = start_session(body.get("micro"), body.get("cible"), body.get("titre", ""),
                          body.get("micro_actif", True), body.get("application_active", True), body.get("modele"),
                          bool(body.get("presentiel", False)))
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
            meta = res.get("meta") or {}
            res["recap"] = {"texte": txt, "messages_discord": split_discord(txt), "html": render_html(txt),
                            "modele": meta.get("modele"), "modele_nom": meta.get("modele_nom") or "Récap"}
            if (d / "document.html").exists():   # trame remplie (entretien) : mise en forme d'origine
                from ..trame_html import sanitize

                doc = (d / "document.html").read_text(encoding="utf-8")
                body = re.search(r"<body>(.*)</body>", doc, re.S)
                res["recap"]["riche"] = res["recap"]["html"] = sanitize(body.group(1) if body else doc)
        return res

    @app.get("/api/reunions/{mid}/audio")
    def audio(mid: str):
        """Version d'écoute MP3 (micro + application mélangés), créée à la demande pour les anciennes réunions."""
        from ..audio.mixdown import make_mp3

        d = meeting_path(mid)
        if recording_in_progress(s) and s.session.dir == d:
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
    def regenerer(mid: str, body: dict = Body(default={})):
        from ..postprocess import regenerate_report

        run_job(mid, regenerate_report, meeting_path(mid), s, (body or {}).get("modele") or None)
        return {"ok": True}

    # ------------------------------------------------------------------ modèles de compte rendu
    from ..templates import MOTEURS, from_dict, prompt_preview

    def apercu(t) -> list[dict]:
        from ..llm.recap import roster

        return prompt_preview(t, roster(s.lexicon))

    def tpl_out(t) -> dict:
        return {**t.to_dict(), "apercu": apercu(t)}

    @app.get("/api/modeles")
    def modeles():
        try:
            items = s.templates.list()
        except Exception as e:
            raise HTTPException(500, str(e))
        return {"modeles": [{"id": t.id, "nom": t.nom, "description": t.description, "moteur": t.moteur,
                             "integre": t.integre, "personnalise": t.personnalise} for t in items],
                "moteurs": MOTEURS, "defaut": s.template_for(None).id}

    @app.get("/api/modeles/{tid}")
    def modele(tid: str):
        try:
            return tpl_out(s.templates.get(tid))
        except FileNotFoundError:
            raise HTTPException(404, "Modèle introuvable")

    @app.post("/api/modeles/apercu")
    def modele_apercu(body: dict = Body(...)):
        """Prompt complet tel que l'IA le recevra, pour le formulaire en cours d'édition (sans enregistrer)."""
        try:
            t = from_dict(body.get("id") or "apercu", body)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"apercu": apercu(t)}

    @app.put("/api/modeles/{tid}")
    def modele_save(tid: str, body: dict = Body(...)):
        try:
            return tpl_out(s.templates.save(body, tid))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/modeles")
    def modele_new(body: dict = Body(...)):
        """Nouveau modèle, vide ou copie d'un modèle existant (« copier_de »)."""
        nom = (body.get("nom") or "").strip() or "Nouveau modèle"
        if body.get("copier_de"):
            base = s.templates.get(body["copier_de"]).to_yaml_dict()
        else:
            base = {"moteur": "parties", "contexte": "Tu analyses la transcription d'un échange enregistré.",
                    "lexique_rp": True, "parties": [{"titre": "Résumé", "consigne": "Ce qu'il faut retenir, en 10 lignes."}]}
        base["nom"] = nom
        tid = s.templates.new_id(nom)
        try:
            return tpl_out(s.templates.save(base, tid))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/modeles/{tid}")
    def modele_delete(tid: str):
        try:
            return {"resultat": s.templates.delete(tid)}
        except FileNotFoundError:
            raise HTTPException(404, "Ce modèle n'a pas de version personnelle à supprimer")

    # ------------------------------------------------------------------ préparation d'entretien (moteur trame)
    @app.get("/api/preparation")
    def preparation_get():
        from ..preparation import load_draft

        return load_draft(s)

    @app.post("/api/preparation/generer")
    async def preparation_generer(body: dict = Body(...)):
        from ..preparation import prepare

        if recording_in_progress(s):
            raise HTTPException(409, "Préparez les questions avant de démarrer l'enregistrement.")
        try:
            return await asyncio.to_thread(prepare, s, body.get("modele") or "", body.get("fiche", ""),
                                           body.get("candidat", ""))
        except (ValueError, RuntimeError) as e:
            raise HTTPException(400, str(e))

    @app.put("/api/preparation")
    def preparation_save(body: dict = Body(...)):
        """Retouches du recruteur (questions modifiées à la main) avant l'entretien."""
        from ..preparation import save_draft

        if not body.get("modele") or not body.get("html"):
            raise HTTPException(400, "Modèle et trame requis")
        return save_draft(s, body["modele"], body.get("fiche", ""), body["html"], body.get("candidat", ""))

    @app.delete("/api/preparation")
    def preparation_delete():
        from ..preparation import clear_draft

        clear_draft(s)
        return {"ok": True}

    @app.get("/api/modeles/{tid}/exporter")
    def modele_export(tid: str):
        """Fichier .yaml du modèle, à envoyer à un ami (il l'importera dans son onglet Modèles)."""
        try:
            name, content = s.templates.export_yaml(tid)
        except FileNotFoundError:
            raise HTTPException(404, "Modèle introuvable")
        return Response(content.encode("utf-8"), media_type="application/x-yaml",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/modeles/importer")
    async def modele_import(fichier: UploadFile = File(...)):
        try:
            raw = (await fichier.read()).decode("utf-8-sig")
            t = s.templates.import_yaml(fichier.filename or "modele.yaml", raw)
        except (ValueError, UnicodeDecodeError) as e:
            raise HTTPException(400, f"Import impossible : {e}")
        except Exception as e:  # YAML illisible
            raise HTTPException(400, f"Fichier illisible : {e}")
        return {"id": t.id, "nom": t.nom}

    @app.post("/api/modeles/{tid}/defaut")
    def modele_defaut(tid: str):
        t = s.templates.get(tid)
        write_config_values(s.cfg.root, "general", {"modele_defaut": t.id})
        s.cfg["general"]["modele_defaut"] = t.id
        return {"defaut": t.id}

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
                      service=body.get("service", ""), unite=body.get("unite", ""), surnoms=surnoms,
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

        if recording_in_progress(s):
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
        busy = recording_in_progress(s)
        rag = s.rag(busy)
        res = await asyncio.to_thread(rag.update, s.lexicon, True)
        if not busy:
            rag.embedder.unload()
        return res

    @app.exception_handler(HTTPException)
    async def http_err(_, exc: HTTPException):
        return JSONResponse({"erreur": exc.detail}, status_code=exc.status_code)

    # ------------------------------------------------------------------ raccourcis globaux
    def bip(kind: str) -> None:
        if s.cfg.interface.bip:
            beep(kind)

    def hk_toggle():
        if recording_in_progress(s):
            s.session.stop()
            bip("stop")
            return
        if not state["consent"]:
            bip("error")
            s.bus.publish("error", message="Raccourci : cochez d'abord « participants prévenus » dans l'interface "
                                           "(une fois par lancement).")
            return
        try:
            start_session(presentiel=state["presentiel"])   # même type de réunion que le dernier démarrage
            bip("start")
        except Exception as e:
            bip("error")
            s.bus.publish("error", message=f"Démarrage impossible : {e}")

    def hk_pause():
        if s.session is not None:
            s.session.toggle_pause()
            bip("pause")

    def hk_specs() -> dict:
        return {"demarrer_arreter": s.cfg.interface.raccourci_demarrer_arreter, "pause": s.cfg.interface.raccourci_pause}

    def make_hotkeys() -> HotkeyManager:
        hk = HotkeyManager()
        hk.add(s.cfg.interface.raccourci_demarrer_arreter, hk_toggle)
        hk.add(s.cfg.interface.raccourci_pause, hk_pause)
        return hk

    def restart_hotkeys() -> None:
        app.state.hotkeys.stop()
        app.state.hotkeys = make_hotkeys()
        app.state.hotkeys.start()

    app.state.hotkeys = make_hotkeys()

    @app.get("/api/raccourcis")
    def raccourcis():
        return {**hk_specs(), "erreurs": list(getattr(app.state.hotkeys, "errors", []))}

    @app.post("/api/raccourcis/suspendre")
    def raccourcis_suspendre(body: dict = Body(...)):
        """Met les raccourcis en veille pendant qu'on en saisit de nouveaux (sinon la saisie les déclencherait)."""
        if body.get("suspendre"):
            app.state.hotkeys.stop()
        else:
            restart_hotkeys()
        return {"ok": True}

    @app.put("/api/raccourcis")
    def raccourcis_save(body: dict = Body(...)):
        """Change les raccourcis globaux : validés, écrits dans config.yaml et réactivés tout de suite."""
        from ..hotkey import validate_hotkey

        try:
            start = validate_hotkey(body.get("demarrer_arreter", ""))
            pause = validate_hotkey(body.get("pause", ""))
        except ValueError as e:
            raise HTTPException(400, str(e))
        if start == pause:
            raise HTTPException(400, "Les deux raccourcis doivent être différents.")
        values = {"raccourci_demarrer_arreter": start, "raccourci_pause": pause}
        write_config_values(s.cfg.root, "interface", values)
        s.cfg["interface"].update(values)
        restart_hotkeys()
        time.sleep(0.4)  # le temps que Windows accepte (ou refuse) les nouveaux raccourcis
        return {"demarrer_arreter": start, "pause": pause, "erreurs": list(app.state.hotkeys.errors)}

    # ------------------------------------------------------------------ paramètres
    @app.get("/api/parametres")
    def parametres():
        i, cfg = s.cfg.interface, s.cfg
        return {"langue": i.get("langue", "fr"), "presentiel": bool(i.get("presentiel", False)),
                "micro_prefere": i.get("micro_prefere") or "", "application_preferee": i.get("application_preferee") or "",
                "modele_defaut": cfg.general.get("modele_defaut"), "maj_actives": bool(cfg.mises_a_jour.get("actives", True)),
                "profils": {k: p.get("libelle", k) for k, p in dict(cfg.audio.application.profils).items()},
                "version": __version__, "asr": cfg.asr.modele_final, "llm": cfg.llm.modele,
                "dossier_reunions": str(s.meetings_dir)}

    @app.put("/api/parametres")
    def parametres_save(body: dict = Body(...)):
        """Enregistre les préférences dans config.yaml (commentaires conservés) et les applique tout de suite."""
        import json as _json

        values: dict = {}
        if "langue" in body:
            if body["langue"] not in ("fr", "en"):
                raise HTTPException(400, "Langue inconnue")
            values["langue"] = body["langue"]
        if "presentiel" in body:
            values["presentiel"] = bool(body["presentiel"])
            state["presentiel"] = values["presentiel"]
        for k in ("micro_prefere", "application_preferee"):
            if k in body:
                values[k] = str(body[k]).strip() or None
        if "application_preferee" in values and values["application_preferee"] \
                and values["application_preferee"] not in dict(s.cfg.audio.application.profils):
            raise HTTPException(400, "Application inconnue")
        if values:
            yaml_vals = {k: ("null" if v is None else ("true" if v is True else "false" if v is False else _json.dumps(v)))
                         for k, v in values.items()}
            if not write_config_values(s.cfg.root, "interface", yaml_vals):
                raise HTTPException(500, "Section « interface » absente de config.yaml")
            s.cfg["interface"].update(values)
        if "maj_actives" in body:
            on = bool(body["maj_actives"])
            if not write_config_values(s.cfg.root, "mises_a_jour", {"actives": "true" if on else "false"}):
                raise HTTPException(500, "Section « mises_a_jour » absente de config.yaml")
            s.cfg["mises_a_jour"]["actives"] = on
        return parametres()

    @app.get("/api/licence", response_class=PlainTextResponse)
    def licence():
        p = s.cfg.root / "LICENSE"
        return p.read_text(encoding="utf-8") if p.exists() else "MIT License — © etomit"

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
        if recording_in_progress(services):
            return  # réindexation reportée à la fin de la réunion (pas de charge pendant la réunion)
        if services.cfg.rag.surveiller:
            rag = services.rag(busy=False)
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
        if recording_in_progress(services):
            services.session.stop(process=False)
        log.info("Arrêt terminé")


def asset_versions(html: str) -> str:
    """Ajoute ?v=<date de modification> aux fichiers /static/ (contourne tout cache restant)."""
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


def _run_window(url: str, services: Services, app) -> None:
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
    app.state.quit = win.destroy      # « Mettre à jour et redémarrer »
    # private_mode=False : la page garde ses préférences locales (onglet choisi…) d'une fois sur l'autre
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(services.cfg.root / "data" / "webview"),
                  icon=str(STATIC / "rpma.ico"))
