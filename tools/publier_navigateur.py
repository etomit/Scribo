"""Met en ligne la version navigateur (GitHub Pages) : https://etomit.github.io/scribo-navigateur/

    .venv\\Scripts\\python.exe tools\\publier_navigateur.py

Dépôt public séparé (etomit/scribo-navigateur) : tools/publier_version.py remplace tout le contenu de etomit/Scribo
à chaque version, une page hébergée là serait effacée. Contenu publié : navigateur/index.html, un config.json
SANS rien de personnel (tools/exporter_navigateur.py --public : lexique d'exemple de publication/defauts),
les README de publication/navigateur et la LICENSE. Commits au nom du propriétaire (adresse GitHub « noreply »). Nécessite gh connecté.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "etomit/scribo-navigateur"
URL = "https://etomit.github.io/scribo-navigateur/"
AUTHOR = ("etomit", "76531913+etomit@users.noreply.github.com")

# README (anglais) et README.fr.md : publication/navigateur/, comme la vitrine de etomit/Scribo
VITRINE = ROOT / "publication" / "navigateur"


def run(*cmd, cwd=None, check=True) -> str:
    r = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode != 0:
        sys.exit(f"Échec : {' '.join(cmd)}\n{r.stdout}\n{r.stderr}")
    return (r.stdout or "").strip()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="scribo-nav-") as tmpd:
        pub = Path(tmpd) / "site"
        if run("gh", "repo", "view", REPO, "--json", "name", check=False):
            run("gh", "repo", "clone", REPO, str(pub), "--", "-q")
        else:
            run("gh", "repo", "create", REPO, "--public", "--description",
                "Transcribe meetings and interviews in your browser, nothing to install: Whisper runs on your GPU (WebGPU), nothing leaves your PC.")
            pub.mkdir(parents=True)
            run("git", "init", "-q", "-b", "main", cwd=pub)
            run("git", "remote", "add", "origin", f"https://github.com/{REPO}.git", cwd=pub)
        for p in pub.iterdir():
            if p.name != ".git":
                shutil.rmtree(p) if p.is_dir() else p.unlink()
        shutil.copyfile(ROOT / "navigateur" / "index.html", pub / "index.html")
        run(sys.executable, str(ROOT / "tools" / "exporter_navigateur.py"), "--public", "--sortie", str(pub / "config.json"))
        for f in ("README.md", "README.fr.md"):
            shutil.copyfile(VITRINE / f, pub / f)
        shutil.copyfile(ROOT / "LICENSE", pub / "LICENSE")
        (pub / ".nojekyll").write_text("", encoding="utf-8")
        run("git", "add", "-A", cwd=pub)
        if not run("git", "status", "--porcelain", cwd=pub):
            print("Rien de nouveau à publier.")
            return
        name, email = AUTHOR
        run("git", "-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-q", "-m",
            "Scribo navigateur : mise à jour", cwd=pub)
        run("git", "push", "-q", "-u", "origin", "main", cwd=pub)
    # GitHub Pages (première fois seulement ; sans effet ensuite)
    run("gh", "api", "-X", "POST", f"repos/{REPO}/pages", "-f", "source[branch]=main", "-f", "source[path]=/",
        check=False)
    print(f"✔ En ligne (quelques minutes la première fois) : {URL}")


if __name__ == "__main__":
    main()
