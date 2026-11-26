"""Lancement depuis le raccourci du Bureau : pythonw.exe -m rpma.bureau

pythonw.exe ne crée aucune console : seule la fenêtre de l'interface apparaît.
(« powershell -WindowStyle Hidden » ne suffit pas quand Windows Terminal est la console
par défaut de Windows 11 : une fenêtre de terminal restait visible — constaté sur la machine cible.)

Fait ce que fait start.ps1 : mode hors ligne, démarrage d'Ollama s'il ne tourne pas.
Vérifie aussi les mises à jour publiées (rpma/updater.py) et les installe avant d'ouvrir l'interface.
Si l'outil tourne déjà, ramène sa fenêtre au premier plan au lieu d'en lancer un second.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.request

TITLE = "Scribo"


def _responds(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout):
            return True
    except Exception:
        return False


def _focus_existing_window() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes

    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, TITLE)
    if not hwnd:
        return False
    user32.ShowWindow(hwnd, 9)          # SW_RESTORE (si réduite)
    user32.SetForegroundWindow(hwnd)
    return True


def _message(text: str) -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x40)  # MB_ICONINFORMATION
    else:  # pragma: no cover
        print(text)


def _ensure_ollama(host: str) -> None:
    """Démarre « ollama serve » sans fenêtre s'il ne répond pas (compte rendu LLM)."""
    if _responds(host.rstrip("/") + "/api/tags"):
        return
    exe = shutil.which("ollama")
    if not exe:
        local = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
        exe = local if os.path.exists(local) else None
    if not exe:
        return  # l'interface signale « Ollama arrêté »
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)


def _wait_pid(pid: int, timeout: float = 60.0) -> None:
    """Relance après « Mettre à jour » dans l'interface : attend la fin de l'ancien Scribo."""
    import time

    try:
        import psutil

        psutil.Process(pid).wait(timeout=timeout)
    except Exception:
        time.sleep(3)


def splash(version: str):
    """Petite fenêtre affichée pendant l'installation d'une mise à jour (logo, barre animée)."""
    import tkinter as tk
    from pathlib import Path
    from tkinter import ttk

    bg, fg, sub = "#14244f", "#ffffff", "#b9c6e8"
    w = tk.Tk()
    w.title(TITLE)
    w.overrideredirect(True)
    w.configure(bg=bg, highlightthickness=1, highlightbackground="#e8b931")
    box = tk.Frame(w, bg=bg, padx=26, pady=20)
    box.pack()
    logo = Path(__file__).parent / "ui" / "static" / "favicon.png"
    if logo.exists():
        w._logo = tk.PhotoImage(file=str(logo))
        tk.Label(box, image=w._logo, bg=bg).grid(row=0, column=0, rowspan=3, padx=(0, 18))
    tk.Label(box, text="Scribo", fg=fg, bg=bg, font=("Segoe UI Semibold", 16)).grid(row=0, column=1, sticky="w")
    tk.Label(box, text=f"Mise à jour vers la version {version}…", fg=fg, bg=bg,
             font=("Segoe UI", 11)).grid(row=1, column=1, sticky="w")
    tk.Label(box, text="Ne fermez rien : Scribo redémarre tout seul.", fg=sub, bg=bg,
             font=("Segoe UI", 9)).grid(row=2, column=1, sticky="w")
    st = ttk.Style(w)
    st.theme_use("clam")
    st.configure("S.Horizontal.TProgressbar", troughcolor="#0b1530", background="#e8b931", bordercolor=bg,
                 lightcolor="#e8b931", darkcolor="#e8b931")
    bar = ttk.Progressbar(box, mode="indeterminate", length=300, style="S.Horizontal.TProgressbar")
    bar.grid(row=3, column=0, columnspan=2, pady=(16, 0), sticky="we")
    bar.start(12)
    w.update_idletasks()
    x = (w.winfo_screenwidth() - w.winfo_width()) // 2
    y = (w.winfo_screenheight() - w.winfo_height()) // 2
    w.geometry(f"+{x}+{y}")
    w.attributes("-topmost", True)
    return w


def _update_with_splash(root, rel) -> bool:
    """Installe la mise à jour en affichant une petite fenêtre « Mise à jour… »."""
    import threading

    from . import updater

    res: dict = {}

    def work():
        try:
            res["info"] = updater.update(root, rel)
        except Exception as e:  # on lancera l'ancienne version
            res["err"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    try:
        w = splash(rel["version"])

        def poll():
            if t.is_alive():
                w.after(200, poll)
            else:
                w.destroy()

        poll()
        w.mainloop()
    except Exception:
        pass
    t.join()
    if "err" in res:
        import logging

        logging.getLogger(__name__).warning("Mise à jour échouée : %s", res["err"])
        return False
    return True


def main() -> int:
    # avant tout import de rpma.cli (qui lit RPMA_OFFLINE à l'import)
    os.environ.setdefault("RPMA_OFFLINE", "1")
    if "--attendre" in sys.argv:
        _wait_pid(int(sys.argv[sys.argv.index("--attendre") + 1]))
    from .config import Config
    from .env import project_root

    cfg = Config.load(None)
    url = f"http://{cfg.interface.hote}:{cfg.interface.port}/api/etat"
    if _responds(url):
        if not _focus_existing_window():
            _message("Scribo est déjà lancé.")
        return 0

    # pythonw : sys.stdout / sys.stderr valent None ; certaines bibliothèques (barres de
    # progression…) planteraient en écrivant dessus -> fichier console.log (vidé à chaque lancement)
    data = project_root() / "data"
    data.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:
        fh = open(data / "console.log", "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or fh
        sys.stderr = sys.stderr or fh
    # Mise à jour au lancement : seulement si Internet répond et si une version plus récente est publiée
    maj = cfg.get("mises_a_jour", {}) or {}
    if maj.get("actives", True):
        from . import updater

        root = project_root()
        if not updater.is_dev_checkout(root):
            rel = updater.check(maj.get("depot", updater.DEFAULT_REPO))
            if rel and _update_with_splash(root, rel):
                # le nouveau code est en place : on relance Scribo (processus neuf)
                subprocess.Popen([sys.executable, "-m", "rpma.bureau"], cwd=str(root), close_fds=True)
                return 0
    try:
        _ensure_ollama(cfg.llm.hote)
    except Exception:
        pass

    from .cli import main as cli_main

    return cli_main(["serve"]) or 0


if __name__ == "__main__":
    sys.exit(main())
