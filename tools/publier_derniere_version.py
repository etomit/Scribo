"""Publie la version préparée dans le dépôt (numéro de rpma/__init__.py, notes du dernier commit « Version X : … »).

    py -3.12 tools\\publier_derniere_version.py

Appelé par Publier-Scribo.cmd (sur le Bureau) : rien à taper. Ne fait rien si la version est déjà publiée.
Tout ce qui s'affiche est aussi écrit dans Publier-Scribo.log sur le Bureau (pour le relire ou l'envoyer).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, s):
        for st in self.streams:
            st.write(s)
            st.flush()

    def flush(self):
        for st in self.streams:
            st.flush()


def git(*args) -> str:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return (r.stdout or "").strip() if r.returncode == 0 else ""


def main() -> None:
    log = Path.home() / "Desktop" / "Publier-Scribo.log"
    try:
        f = log.open("a", encoding="utf-8")
        sys.stdout, sys.stderr = Tee(sys.__stdout__, f), Tee(sys.__stderr__, f)
    except OSError:
        pass
    version = re.search(r'__version__ = "([^"]+)"', (ROOT / "rpma" / "__init__.py").read_text(encoding="utf-8")).group(1)
    sujet = git("log", "-1", "--format=%s", "--grep=^Version " + re.escape(version) + " ")
    notes = sujet.split(" : ", 1)[1] if " : " in sujet else f"Scribo {version}"
    print(f"Version {version} : {notes}")
    if git("ls-remote", "--tags", "origin", f"v{version}"):
        print(f"La version {version} est déjà publiée : rien à faire.")
        return
    sys.argv = ["publier_version.py", version, notes]
    sys.path.insert(0, str(ROOT))
    from tools.publier_version import main as publier

    publier()


if __name__ == "__main__":
    main()
