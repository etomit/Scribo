"""Publie une nouvelle version de Scribo pour tous les utilisateurs.

    .venv\\Scripts\\python.exe tools\\publier_version.py 1.1.0 "Ce qui change, en une phrase"

Étapes :
  1. vérifie que le code est commité (vos fichiers perso — agents, config, lexique — peuvent rester modifiés :
     c'est la version COMMITÉE qui est publiée) ;
  2. met la version dans rpma/__init__.py, commit, étiquette vX.Y.Z, push (dépôt privé de développement) ;
  3. fabrique Scribo-vX.Y.Z.zip (git archive ; .gitattributes exclut CLAUDE.md, docs/, tests/, knowledge/docs/)
     avec le manifeste scribo_manifest.json (empreinte de chaque fichier) ;
  4. fabrique l'installateur Scribo-Setup-vX.Y.Z.exe (Inno Setup, installer/scribo.iss) avec ce même contenu ;
  5. met le dépôt PUBLIC etomit/Scribo au contenu de cette version et y crée la « release » avec
     l'installateur (pour les nouveaux utilisateurs) et le zip (lu par les mises à jour automatiques).
Au prochain lancement, chaque Scribo connecté à Internet installe cette version tout seul.
Nécessite git, gh (GitHub CLI) connectés au compte propriétaire, et Inno Setup 6.7+
(winget install JRSoftware.InnoSetup).
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rpma.updater import USER_FILES, parse_version  # noqa: E402
from tools.fabriquer_version import _run as run, build, find_iscc  # noqa: E402

PUBLIC = "etomit/Scribo"

# Auteur des commits du dépôt public : le propriétaire (etomit), avec son adresse GitHub « noreply » —
# les commits sont rattachés à son compte sans exposer d'adresse e-mail personnelle.
PUBLIC_AUTHOR = ("etomit", "76531913+etomit@users.noreply.github.com")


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
    iscc = find_iscc()
    if not iscc:   # vérifié AVANT d'étiqueter quoi que ce soit
        sys.exit("Inno Setup introuvable : winget install JRSoftware.InnoSetup")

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
        # 3. contenu de la version + manifeste + zip + installateur (même recette que la CI)
        src = tmp / "src"
        zpath, setup = build(tag, v, ROOT / "dist", iscc, src)

        # 4. dépôt public : contenu = cette version, puis release
        pub = tmp / "public"
        run("gh", "repo", "clone", PUBLIC, str(pub), "--", "-q")
        for p in pub.iterdir():
            if p.name != ".git":
                shutil.rmtree(p) if p.is_dir() else p.unlink()
        shutil.copytree(src, pub, dirs_exist_ok=True)
        # images du README public (pas dans le zip des mises à jour : inutiles dans l'application)
        if (ROOT / "publication" / "images").is_dir():
            shutil.copytree(ROOT / "publication" / "images", pub / "images", dirs_exist_ok=True)
        run("git", "checkout", "-q", "-B", "main", cwd=pub)
        run("git", "add", "-A", cwd=pub)
        name, email = PUBLIC_AUTHOR
        run("git", "-c", f"user.name={name}", "-c", f"user.email={email}",
            "commit", "-q", "--allow-empty", "-m", f"Scribo {v} : {args.notes}", cwd=pub)
        run("git", "tag", tag, cwd=pub)
        run("git", "push", "-q", "-u", "origin", "main", tag, cwd=pub)
        from rpma.sysreq import requirements_text

        body = (f"{args.notes}\n\n---\n## Installation\nTéléchargez **{setup.name}** ci-dessous et "
                "double-cliquez dessus. Windows peut afficher « Windows a protégé votre ordinateur » (installateur "
                "non signé) : cliquez sur « Informations complémentaires » puis « Exécuter quand même ».\n\n"
                "L'assistant vérifie votre PC, copie Scribo puis télécharge Python et les modèles d'IA (20 à 60 min). "
                "Ensuite Scribo se met à jour tout seul. Désinstallation : Paramètres > Applications > Scribo.\n\n"
                f"_{zpath.name} sert aux mises à jour automatiques : inutile de le télécharger._\n\n"
                "## Configuration requise\n" + requirements_text())
        run("gh", "release", "create", tag, "--repo", PUBLIC, "--title", f"Scribo {v}", "--notes", body,
            str(setup), str(zpath))
    print(f"✔ Publié : https://github.com/{PUBLIC}/releases/tag/{tag}")
    print("  Chaque Scribo connecté installera cette version à son prochain lancement.")


if __name__ == "__main__":
    main()
