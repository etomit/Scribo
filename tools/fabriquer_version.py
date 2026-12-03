"""Fabrique les fichiers d'une version SANS la publier : Scribo-vX.Y.Z.zip (+ manifeste) et Scribo-Setup-vX.Y.Z.exe.

    python tools\\fabriquer_version.py v1.3.1            # depuis une étiquette (ou un commit) du dépôt
    python tools\\fabriquer_version.py v1.3.1 --sans-installateur

Utilisé par tools/publier_version.py (publication depuis le PC) et par la CI GitHub (.github/workflows/version.yml,
déclenchée par une étiquette vX.Y.Z), qui fabrique l'installateur sur une machine Windows.
Le contenu vient de « git archive » : .gitattributes en exclut tout ce qui est personnel (modèles, documents,
tests, docs, CLAUDE.md…).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rpma.updater import MANIFEST, parse_version, write_manifest  # noqa: E402

ISS = ROOT / "installer" / "scribo.iss"


def find_iscc() -> str | None:
    """Compilateur d'Inno Setup (installation utilisateur par winget, ou pour tous les utilisateurs)."""
    cands = [shutil.which("iscc"),
             os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
             os.path.expandvars(r"%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"),
             os.path.expandvars(r"%ProgramFiles%\Inno Setup 6\ISCC.exe")]
    return next((c for c in cands if c and Path(c).exists()), None)


# ---------------------------------------------------------------------------- signature (facultative)
# Sans certificat, Windows affiche « Windows a protégé votre ordinateur » / « Éditeur inconnu ».
# La signature s'active toute seule dès qu'UNE de ces variables d'environnement est définie (voir docs/SIGNATURE.md) :
#   SCRIBO_SIGN_CMD            commande complète, « {fichier} » = fichier à signer (tout fournisseur : SSL.com,
#                              Certum, SignPath, clé USB…)
#   SCRIBO_SIGN_THUMBPRINT     empreinte SHA-1 d'un certificat du magasin Windows (ou de la clé matérielle)
#   SCRIBO_SIGN_AZURE_DLIB + SCRIBO_SIGN_AZURE_METADATA   Azure Artifact Signing (ex-Trusted Signing)
#   SCRIBO_SIGN_TIMESTAMP      serveur d'horodatage (défaut : DigiCert)
TIMESTAMP = "http://timestamp.digicert.com"


def find_signtool() -> str | None:
    """signtool.exe du kit de développement Windows (Windows SDK)."""
    if shutil.which("signtool"):
        return shutil.which("signtool")
    kits = Path(os.path.expandvars(r"%ProgramFiles(x86)%\Windows Kits\10\bin"))
    cands = sorted(kits.glob(r"*\x64\signtool.exe"), reverse=True) if kits.is_dir() else []
    return str(cands[0]) if cands else None


def signer_command(env=None, signtool: str | None = None) -> str | None:
    """Modèle de commande de signature (« {fichier} » à remplacer), ou None si aucune signature n'est configurée."""
    env = os.environ if env is None else env
    if env.get("SCRIBO_SIGN_CMD"):
        return env["SCRIBO_SIGN_CMD"]
    ts = env.get("SCRIBO_SIGN_TIMESTAMP", TIMESTAMP)
    st = signtool or find_signtool() or "signtool.exe"
    if env.get("SCRIBO_SIGN_THUMBPRINT"):
        return f'"{st}" sign /sha1 {env["SCRIBO_SIGN_THUMBPRINT"]} /fd sha256 /tr {ts} /td sha256 "{{fichier}}"'
    if env.get("SCRIBO_SIGN_AZURE_DLIB") and env.get("SCRIBO_SIGN_AZURE_METADATA"):
        return (f'"{st}" sign /fd sha256 /tr http://timestamp.acs.microsoft.com /td sha256 '
                f'/dlib "{env["SCRIBO_SIGN_AZURE_DLIB"]}" /dmdf "{env["SCRIBO_SIGN_AZURE_METADATA"]}" "{{fichier}}"')
    return None


def sign_file(cmd: str, path: Path) -> None:
    r = subprocess.run(cmd.replace("{fichier}", str(path)), shell=True, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"Signature impossible de {path.name} :\n{r.stdout}\n{r.stderr}")
    print(f"✔ Signé : {path.name}")


def _run(*cmd, cwd=ROOT) -> str:
    r = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        sys.exit(f"Échec : {' '.join(map(str, cmd))}\n{r.stdout}\n{r.stderr}")
    return (r.stdout or "").strip()


def build(ref: str, version: str, dist: Path, iscc: str | None, src: Path) -> tuple[Path, Path | None]:
    """Extrait la version `ref` dans `src`, écrit le manifeste, le zip et (si iscc) l'installateur dans `dist`."""
    tag = f"v{version}"
    src.mkdir(parents=True, exist_ok=True)
    tar = src.parent / "src.tar"
    _run("git", "archive", "--format=tar", "-o", str(tar), ref)
    shutil.unpack_archive(str(tar), str(src))
    tar.unlink()
    # Vitrine publique (publication/README.md en anglais, README.fr.md) à la place du README technique, et
    # réglages par défaut publics (publication/defauts/ : config.yaml, lexique, participants) à la place des
    # fichiers personnels du dépôt de développement.
    overlay = {f"publication/{n}": n for n in ("README.md", "README.fr.md")}
    listing = _run("git", "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", ref, "--", "publication/defauts")
    overlay.update({f: f[len("publication/defauts/"):] for f in listing.splitlines() if f.strip()})
    for git_path, rel in overlay.items():
        r = subprocess.run(["git", "show", f"{ref}:{git_path}"], cwd=ROOT, capture_output=True)
        if r.returncode == 0 and r.stdout:
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / rel).write_bytes(r.stdout)
    sign = signer_command()
    if sign:   # exécutables du programme signés AVANT le manifeste (empreintes = fichiers signés)
        for exe in src.rglob("*.exe"):
            sign_file(sign, exe)
    files = [p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_file()]
    write_manifest(src, files, version)
    dist.mkdir(parents=True, exist_ok=True)
    zpath = dist / f"Scribo-{tag}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files + [MANIFEST]:
            z.write(src / f, f)
        for d in ("knowledge/docs", "reunions"):     # dossiers attendus, vides
            z.writestr(d + "/", "")
    print(f"✔ Archive : {zpath.name} ({zpath.stat().st_size // 1024} Ko, {len(files)} fichiers)")
    setup = None
    if iscc:
        extra = []
        if sign:   # Inno Setup signe l'installateur ET le désinstallateur ($f = fichier)
            extra = [f"/Sscribosign={sign.replace('{fichier}', '$f')}", "/DSigner=1"]
        else:
            print("⚠ Installateur NON signé : Windows affichera « Windows a protégé votre ordinateur » "
                  "(voir docs/SIGNATURE.md).")
        _run(iscc, "/Qp", f"/DAppVersion={version}", f"/DSrcDir={src}", f"/DOutDir={dist}", *extra, str(ISS))
        setup = dist / f"Scribo-Setup-{tag}.exe"
        if not setup.exists():
            sys.exit(f"Installateur non fabriqué : {setup}")
        print(f"✔ Installateur : {setup.name} ({setup.stat().st_size // 1024} Ko)")
    return zpath, setup


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ref", help="étiquette vX.Y.Z (ou commit)")
    ap.add_argument("--version", help="numéro de version (défaut : déduit de l'étiquette)")
    ap.add_argument("--sortie", default=str(ROOT / "dist"))
    ap.add_argument("--sans-installateur", action="store_true")
    args = ap.parse_args()
    v = ".".join(map(str, parse_version(args.version or args.ref)))
    iscc = None if args.sans_installateur else find_iscc()
    if not args.sans_installateur and not iscc:
        sys.exit("Inno Setup introuvable : winget install JRSoftware.InnoSetup (ou --sans-installateur)")
    with tempfile.TemporaryDirectory(prefix="scribo-build-") as tmpd:
        build(args.ref, v, Path(args.sortie), iscc, Path(tmpd) / "src")


if __name__ == "__main__":
    main()
