"""Ligne de commande : python -m rpma <commande>

  serve                 lance l'interface dans sa fenêtre (défaut ; --navigateur pour le navigateur)
  diagnostic            vérifie GPU, CUDA, module natif, Ollama, modèles, jeton HF
  telecharger-modeles   télécharge tous les modèles (install.ps1)
  token                 enregistre le jeton Hugging Face dans le Gestionnaire d'identifiants Windows
  traiter DOSSIER       (re)lance la passe finale sur une réunion
  regenerer DOSSIER     refait uniquement le compte rendu
  inscrire AGENT FICHIER  inscrit la voix d'un agent depuis un fichier audio
  normaliser "TEXTE"    teste la correction lexique
  reindexer             reconstruit l'index des documents
  capture-test          enregistre N secondes du processus cible (vérification)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from . import env

env.setup()

from .config import Config  # noqa: E402


def _services(cfg):
    from .services import Services

    return Services(cfg)


def cmd_serve(args, cfg):
    _lower_priority(cfg)
    from .ui.server import run

    mode = "serveur" if args.no_browser else ("navigateur" if args.navigateur else None)
    run(_services(cfg), mode=mode)
    # Interface fermée et nettoyage fait : on quitte franchement. Des threads de bibliothèques
    # (pythonnet / WebView2, CUDA…) gardaient le processus en vie après une réunion traitée
    # (constaté : pythonw.exe toujours présent, 4,6 Go de RAM, après « Arrêt terminé »).
    logging.shutdown()
    os._exit(0)


def _log_to_file(cfg):
    """Journal de l'interface dans data/rpma.log (la console est masquée quand on lance par le raccourci)."""
    from logging.handlers import RotatingFileHandler

    try:
        path = cfg.root / "data" / "rpma.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=2, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s : %(message)s", "%Y-%m-%d %H:%M:%S"))
        logging.getLogger().addHandler(h)
    except OSError:
        pass


def _lower_priority(cfg):
    if not cfg.performance.priorite_basse:
        return
    try:
        import psutil

        p = psutil.Process()
        if sys.platform == "win32":
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            p.nice(5)
    except Exception:
        pass
    try:
        import torch

        torch.set_num_threads(int(cfg.performance.threads_cpu))
    except Exception:
        pass


def cmd_diagnostic(args, cfg):
    ok = True

    def line(status, label, detail=""):
        nonlocal ok
        mark = {"ok": "[OK]  ", "warn": "[!!]  ", "err": "[ERR] "}[status]
        if status == "err":
            ok = False
        print(f"{mark}{label}" + (f" : {detail}" if detail else ""))

    import platform

    line("ok", "Python", sys.version.split()[0])
    from . import sysreq

    pcr = sysreq.check(cfg.root)
    line({"recommandee": "ok", "minimum": "warn"}.get(pcr["niveau"], "err" if pcr["niveau"] == "incompatible" else "warn"),
         "Configuration du PC", pcr["resume"])
    for p in pcr["problemes"]:
        print(f"        - {p['message']}")
    if sys.platform == "win32":
        build = sys.getwindowsversion().build
        line("ok" if build >= 19041 else "err", "Windows", f"build {build} (process loopback exige ≥ 19041)")
    else:
        line("warn", "Système", f"{platform.system()} — la capture par processus n'existe que sous Windows")
    try:
        import torch

        if torch.cuda.is_available():
            p = torch.cuda.get_device_properties(0)
            line("ok", "PyTorch CUDA", f"torch {torch.__version__}, CUDA {torch.version.cuda}, {p.name}, {p.total_memory // 2**20} Mo")
        else:
            line("err" if cfg.asr.device == "cuda" else "warn", "PyTorch CUDA", f"indisponible (torch {torch.__version__})")
    except Exception as e:
        line("err", "PyTorch", str(e))
    try:
        import ctranslate2

        n = ctranslate2.get_cuda_device_count()
        line("ok" if n else "err", "CTranslate2 (faster-whisper)", f"v{ctranslate2.__version__}, {n} GPU CUDA")
        if n:
            types = ctranslate2.get_supported_compute_types("cuda")
            line("ok" if cfg.asr.compute_type in types else "warn", "Types de calcul CUDA", ", ".join(sorted(types)))
            from .env import missing_ctranslate2_cuda_dlls

            missing = missing_ctranslate2_cuda_dlls()
            line("err" if missing else "ok", "DLL CUDA de CTranslate2",
                 ("introuvables : " + ", ".join(missing) + " (relancez install.ps1)") if missing else "cuBLAS/cuDNN chargeables")
    except Exception as e:
        line("err", "CTranslate2", str(e))
    if args.whisper:
        try:
            import numpy as np

            from .asr.engine import WhisperEngine

            # Le modèle du direct est téléchargé par l'installation (« tiny » ne l'est pas,
            # et le diagnostic tourne hors ligne).
            eng = WhisperEngine(cfg.asr.modele_live, cfg.asr.device, cfg.asr.compute_type).load()
            eng.transcribe_chunk(np.zeros(16000, np.float32))
            line("ok", "Test Whisper sur GPU", f"{cfg.asr.modele_live} {eng.device}/{eng.compute_type}")
        except Exception as e:
            line("err", "Test Whisper sur GPU", str(e))
    try:
        from .audio.proccap import find_helper

        h = find_helper(cfg.native_dir)
        line("ok", "Module natif proccap", str(h))
    except Exception as e:
        line("err", "Module natif proccap", str(e))
    try:
        from .audio.mic import list_input_devices

        mics = list_input_devices(cfg.audio.micro.api)
        line("ok" if mics else "warn", "Micros WASAPI", f"{len(mics)} trouvé(s)")
    except Exception as e:
        line("warn", "Micros", str(e))
    from .llm.client import OllamaClient

    llm = OllamaClient(cfg.llm.hote, cfg.llm.modele)
    if llm.available():
        models = llm.models()
        has = any(m == cfg.llm.modele or m.startswith(cfg.llm.modele + ":") for m in models)
        line("ok" if has else "err", "Ollama", f"modèle {cfg.llm.modele} {'présent' if has else 'ABSENT (ollama pull ' + cfg.llm.modele + ')'}")
    else:
        line("warn", "Ollama", f"non joignable sur {cfg.llm.hote} (nécessaire pour le compte rendu)")
    from .secrets import get_hf_token

    line("ok" if get_hf_token() else "warn", "Jeton Hugging Face", "présent" if get_hf_token() else
         "absent (diarisation pyannote indisponible, repli par empreintes)")
    hf = Path(os.environ.get("HF_HOME", ""))
    line("ok", "Cache des modèles", str(hf))
    print("\nRésultat :", "tout est prêt." if ok else "des éléments bloquants sont à corriger (voir README, Dépannage).")
    return 0 if ok else 1


def cmd_download(args, cfg):
    """Télécharge les modèles une fois (réseau requis), ensuite tout tourne hors ligne."""
    os.environ.pop("HF_HUB_OFFLINE", None)
    os.environ.pop("TRANSFORMERS_OFFLINE", None)
    from .secrets import get_hf_token

    token = get_hf_token()
    steps = []
    from faster_whisper.utils import download_model

    for name in dict.fromkeys([cfg.asr.modele_live, cfg.asr.modele_final] + (args.extra_whisper or [])):
        steps.append((f"Whisper {name}", lambda n=name: download_model(n)))
    from huggingface_hub import snapshot_download

    steps.append((f"Embeddings {cfg.rag.modele_embeddings}", lambda: snapshot_download(cfg.rag.modele_embeddings)))

    def ecapa():
        from .speakers.embedder import SpeakerEmbedder

        SpeakerEmbedder("speechbrain", "cpu").load()

    steps.append(("Empreintes vocales ECAPA (speechbrain)", ecapa))
    if token:
        steps.append(("Empreintes WeSpeaker (pyannote)", lambda: snapshot_download("pyannote/wespeaker-voxceleb-resnet34-LM", token=token)))

        def diar():
            from .speakers.diarize import Diarizer

            Diarizer(cfg.locuteurs.diarisation_modele, token, "cpu").load()

        steps.append((f"Diarisation {cfg.locuteurs.diarisation_modele}", diar))
    else:
        print("[!!] Pas de jeton Hugging Face : modèles pyannote ignorés (voir README).")
    failed = 0
    for label, fn in steps:
        print(f"→ {label}…", flush=True)
        try:
            fn()
            print("   ok")
        except Exception as e:
            failed += 1
            print(f"   ÉCHEC : {e}")
            if "gated" in str(e).lower() or "403" in str(e) or "401" in str(e):
                print("   Acceptez les conditions du modèle sur huggingface.co avec votre compte, puis relancez.")
    return 1 if failed else 0


def cmd_token(args, cfg):
    from .secrets import set_hf_token

    tok = args.valeur or os.environ.get("RPMA_TOKEN_IN", "")
    if not tok:
        import getpass

        tok = getpass.getpass("Jeton Hugging Face (lecture seule suffit, rien ne s'affiche) : ")
    if not tok.strip():
        print("Aucun jeton saisi.")
        return 1
    set_hf_token(tok)
    print("Jeton enregistré dans le Gestionnaire d'identifiants Windows (service « RPMeetingAssistant »).")
    return 0


def cmd_choisir_llm(args, cfg):
    """Écrit le modèle Ollama choisi dans config.yaml (section llm) en gardant les commentaires."""
    import re

    p = cfg.root / "config.yaml"
    txt = p.read_text(encoding="utf-8")
    m = re.search(r"(?ms)^llm:\n(.*?)(?=^\S)", txt + "\nzz")
    if not m:
        print("Section llm introuvable dans config.yaml")
        return 1
    block = re.sub(r"(?m)^(\s+modele:\s*).*$", lambda mm: mm.group(1) + args.modele, m.group(1), count=1)
    p.write_text(txt[:m.start(1)] + block + txt[m.end(1):], encoding="utf-8")
    print(f"config.yaml : llm.modele = {args.modele}")
    return 0


def cmd_traiter(args, cfg):
    from .postprocess import process_meeting

    s = _services(cfg)
    meta = process_meeting(_meeting(cfg, args.dossier), s, skip_asr=args.garder_asr)
    print(json.dumps(meta.get("qualite", {}), ensure_ascii=False, indent=1))


def cmd_regenerer(args, cfg):
    from .postprocess import regenerate_report

    regenerate_report(_meeting(cfg, args.dossier), _services(cfg))
    print("Compte rendu régénéré.")


def _meeting(cfg, d: str) -> Path:
    p = Path(d)
    return p if p.is_dir() else cfg.meetings_dir / d


def cmd_inscrire(args, cfg):
    import soundfile as sf

    from .audio.track import load_track_16k
    from .meeting import enroll_agent

    s = _services(cfg)
    _ = sf
    print(enroll_agent(s, args.agent, load_track_16k(Path(args.fichier))))


def cmd_normaliser(args, cfg):
    s = _services(cfg)
    r = s.normalizer.normalize(args.texte)
    print(r.text)
    for c in r.changes:
        print(f"  [{c.rule}] {c.before!r} -> {c.after!r}")


def cmd_reindexer(args, cfg):
    s = _services(cfg)
    rag = s.rag()
    rag.embedder.device = s.rag_device(False)
    print(rag.update(s.lexicon, force=True))


def cmd_capture_test(args, cfg):
    import time

    import numpy as np
    import soundfile as sf

    from .audio.proccap import ProcessCapture, find_helper
    from .audio.processes import resolve_target

    app = cfg.audio.application
    pid, label = resolve_target(args.cible or app.cible, dict(app.profils))
    if pid is None:
        print(f"{label} n'est pas lancé.")
        return 1
    frames = []
    cap = ProcessCapture(find_helper(cfg.native_dir), pid, int(app.frequence), int(app.canaux),
                         on_audio=lambda f, t: frames.append(f))
    print(f"Capture de {label} (PID {pid}) pendant {args.secondes} s…")
    cap.start()
    time.sleep(args.secondes)
    cap.stop()
    audio = np.concatenate(frames) if frames else np.zeros((0, int(app.canaux)), np.float32)
    out = Path(args.sortie)
    sf.write(str(out), audio, int(app.frequence))
    rms = float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
    print(f"{len(audio) / int(app.frequence):.1f} s capturées, {cap.packets} paquets, niveau RMS {20 * np.log10(rms + 1e-9):.1f} dBFS -> {out}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="rpma", description="Scribo")
    ap.add_argument("--config", default=None, help="chemin de config.yaml")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("serve")
    p.add_argument("--no-browser", action="store_true", help="serveur seul : n'ouvre ni fenêtre ni navigateur")
    p.add_argument("--navigateur", action="store_true", help="ouvre l'interface dans le navigateur au lieu de sa fenêtre")
    p = sub.add_parser("diagnostic")
    p.add_argument("--whisper", action="store_true", help="teste aussi le modèle Whisper du direct sur le GPU")
    p = sub.add_parser("telecharger-modeles")
    p.add_argument("--extra-whisper", nargs="*", help="modèles Whisper supplémentaires (bancs d'essai)")
    p = sub.add_parser("token")
    p.add_argument("valeur", nargs="?")
    p = sub.add_parser("traiter")
    p.add_argument("dossier")
    p.add_argument("--garder-asr", action="store_true")
    p = sub.add_parser("regenerer")
    p.add_argument("dossier")
    p = sub.add_parser("inscrire")
    p.add_argument("agent")
    p.add_argument("fichier")
    p = sub.add_parser("normaliser")
    p.add_argument("texte")
    sub.add_parser("reindexer")
    p = sub.add_parser("choisir-llm")
    p.add_argument("modele")
    p = sub.add_parser("capture-test")
    p.add_argument("--cible", default=None)
    p.add_argument("--secondes", type=float, default=10)
    p.add_argument("--sortie", default="capture_test.wav")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s : %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "urllib3", "speechbrain", "lightning", "pytorch_lightning", "numba", "matplotlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    cfg = Config.load(args.config)
    cmd = args.cmd or "serve"
    if cmd == "serve":
        _log_to_file(cfg)
    if cmd == "serve" and not hasattr(args, "no_browser"):
        args.no_browser, args.navigateur = False, False
    fn = {"serve": cmd_serve, "diagnostic": cmd_diagnostic, "telecharger-modeles": cmd_download, "token": cmd_token,
          "traiter": cmd_traiter, "regenerer": cmd_regenerer, "inscrire": cmd_inscrire, "normaliser": cmd_normaliser,
          "reindexer": cmd_reindexer, "choisir-llm": cmd_choisir_llm, "capture-test": cmd_capture_test}[cmd]
    rc = fn(args, cfg)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
