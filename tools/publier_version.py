"""Publie une nouvelle version de Scribo pour tous les utilisateurs.

    .venv\\Scripts\\python.exe tools\\publier_version.py 1.1.0 "Ce qui change, en une phrase"

Étapes :
  1. vérifie que le code est commité (vos fichiers perso — agents, config, lexique — peuvent rester modifiés :
     c'est la version COMMITÉE qui est publiée) ;
  2. met la version dans rpma/__init__.py, commit, étiquette vX.Y.Z, push (dépôt privé de développement) ;
  3. fabrique Scribo-vX.Y.Z.zip (git archive ; .gitattributes exclut CLAUDE.md, docs/, tests/, knowledge/docs/)
     avec le manifeste scribo_manifest.json (empreinte de chaque fichier) ;
  4. met le dépôt PUBLIC etomit/Scribo au contenu de cette version et y crée la « release » avec le zip
     et l'installateur « Installer Scribo.cmd ».
Au prochain lancement, chaque Scribo connecté à Internet installe cette version tout seul.
Nécessite git et gh (GitHub CLI) connectés au compte propriétaire.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rpma.updater import MANIFEST, USER_FILES, parse_version, write_manifest  # noqa: E402

PUBLIC = "etomit/Scribo"
INSTALLER = ROOT / "installer" / "Installer Scribo.cmd"


def run(*cmd, cwd=ROOT, check=True, capture=True) -> str:
    r = subprocess.run(list(cmd), cwd=cwd, capture_output=capture, text=True, encoding="utf-8")
    if check and r.returncode != 0:
        sys.exit(f"Échec : {' '.join(cmd)}\n{r.stdout}\n{r.stderr}")
    return (r.stdout or "").strip()


def current_version() -> str:
    m = re.search(r'__version__ = "([^"]+)"', (ROOT / "rpma" / "__init__.py").read_text(encoding="utf-8"))
    return m.group(1)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", help="ex. 1.1.0")
    ap.add_argument("notes", help="ce qui change (affiché aux utilisateurs après la mise à jour)")
    args = ap.parse_args()
    v = ".".join(map(str, parse_version(args.version)))
    tag = f"v{v}"
    cur = current_version()
    if parse_version(v) < parse_version(cur) or (parse_version(v) == parse_version(cur) and run("git", "tag", "-l", tag)):
        sys.exit(f"La version {v} doit être plus récente que {cur} (ou pas encore publiée).")

    # 1. code commité (hors fichiers personnels)
    dirty = [f for f in run("git", "-c", "core.quotepath=false", "diff", "--name-only", "HEAD").splitlines()
             if f.strip() and f.strip() not in USER_FILES]
    if dirty:
        sys.exit("Commitez d'abord vos changements :\n  " + "\n  ".join(dirty))

    # 2. version, commit, étiquette, push (dépôt privé)
    if v != cur:
        init = ROOT / "rpma" / "__init__.py"
        init.write_text(re.sub(r'__version__ = "[^"]+"', f'__version__ = "{v}"', init.read_text(encoding="utf-8")),
                        encoding="utf-8")
        run("git", "add", "rpma/__init__.py")
        run("git", "commit", "-q", "-m", f"Version {v} : {args.notes}")
    run("git", "tag", "-a", tag, "-m", f"Scribo {v} : {args.notes}")
    run("git", "push", "-q", "origin", "HEAD", tag)
    print(f"✔ Dépôt de développement : {tag}")

    with tempfile.TemporaryDirectory(prefix="scribo-pub-") as tmpd:
        tmp = Path(tmpd)
        # 3. contenu de la version + manifeste + zip
        src = tmp / "src"
        src.mkdir()
        tar = tmp / "src.tar"
        run("git", "archive", "--format=tar", "-o", str(tar), tag)
        shutil.unpack_archive(str(tar), str(src))
        files = [p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_file()]
        write_manifest(src, files, v)
        dist = ROOT / "dist"
        dist.mkdir(exist_ok=True)
        zpath = dist / f"Scribo-{tag}.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files + [MANIFEST]:
                z.write(src / f, f)
            for d in ("knowledge/docs", "reunions"):     # dossiers attendus, vides
                z.writestr(d + "/", "")
        print(f"✔ Archive : {zpath.name} ({zpath.stat().st_size // 1024} Ko, {len(files)} fichiers)")

        # 4. dépôt public : contenu = cette version, puis release
        pub = tmp / "public"
        run("gh", "repo", "clone", PUBLIC, str(pub), "--", "-q")
        for p in pub.iterdir():
            if p.name != ".git":
                shutil.rmtree(p) if p.is_dir() else p.unlink()
        shutil.copytree(src, pub, dirs_exist_ok=True)
        run("git", "checkout", "-q", "-B", "main", cwd=pub)
        run("git", "add", "-A", cwd=pub)
        run("git", "-c", "user.name=Scribo", "-c", "user.email=scribo@users.noreply.github.com",
            "commit", "-q", "--allow-empty", "-m", f"Scribo {v} : {args.notes}", cwd=pub)
        run("git", "tag", tag, cwd=pub)
        run("git", "push", "-q", "-u", "origin", "main", tag, cwd=pub)
        from rpma.sysreq import requirements_text

        body = (f"{args.notes}\n\n---\n## Installation\nTéléchargez **Installer.Scribo.cmd** ci-dessous et "
                "double-cliquez dessus (Windows : « Informations complémentaires » → « Exécuter quand même »). "
                "Il vérifie votre PC, puis installe Scribo ; ensuite Scribo se met à jour tout seul.\n\n"
                "## Configuration requise\n" + requirements_text())
        run("gh", "release", "create", tag, "--repo", PUBLIC, "--title", f"Scribo {v}", "--notes", body,
            str(zpath), str(INSTALLER))
    print(f"✔ Publié : https://github.com/{PUBLIC}/releases/tag/{tag}")
    print("  Chaque Scribo connecté installera cette version à son prochain lancement.")


if __name__ == "__main__":
    main()
