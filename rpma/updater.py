"""Mises à jour automatiques de Scribo à partir des versions publiées.

Principe (simple) :
  1. Le développeur publie une version (tools/publier_version.py) : un zip « Scribo-vX.Y.Z.zip » est
     attaché à une « release » GitHub du dépôt PUBLIC etomit/Scribo. Le zip contient un manifeste
     (scribo_manifest.json : version + empreinte SHA-256 de chaque fichier livré).
  2. Au lancement de Scribo, si Internet répond, on demande à GitHub la dernière version publiée.
     Si elle est plus récente que la version installée, on télécharge le zip et on remplace les
     fichiers du programme, puis Scribo redémarre tout seul.
  3. Les fichiers que l'utilisateur personnalise (config.yaml, agents, lexique) ne sont remplacés
     QUE s'il ne les a pas modifiés (comparaison avec le manifeste de la version installée) ; sinon
     la nouvelle version est déposée à côté (« lexique.yaml.nouvelle-version ») et l'interface le
     signale. Réunions, voix, documents, modèles, .venv : jamais touchés.

Aucune donnée n'est envoyée : seule une requête de lecture vers GitHub (comme le téléchargement
des modèles). Désactivable : « mises_a_jour.actives: false » dans config.yaml.
Une installation qui est un dépôt git (PC de développement) n'est JAMAIS mise à jour ici.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from . import __version__

log = logging.getLogger(__name__)

DEFAULT_REPO = "etomit/Scribo"
MANIFEST = "scribo_manifest.json"
ASSET_RX = re.compile(r"^Scribo-v?\d+\.\d+\.\d+\.zip$")
# fichiers que l'utilisateur personnalise : remplacés seulement s'il ne les a pas modifiés
USER_FILES = {"config.yaml", "knowledge/agents.yaml", "knowledge/lexique.yaml"}
# jamais écrits par une mise à jour (données, modèles, environnement)
PROTECTED_PREFIXES = (".git/", ".venv/", ".uv/", "models/", "data/", "reunions/", "knowledge/voix/",
                      "knowledge/docs/", "knowledge/modeles/")
UA = {"User-Agent": "Scribo-updater", "Accept": "application/vnd.github+json"}
# entrée « Applications » de Windows créée par l'installateur (AppId de installer/scribo.iss)
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{5B98FE31-6F63-47E5-9064-9B9205BC6385}_is1"


# ---------------------------------------------------------------------------- versions
def parse_version(v: str) -> tuple[int, int, int]:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------- réseau
def online(host: str = "api.github.com", timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, 443), timeout=timeout):
            return True
    except OSError:
        return False


def latest_release(repo: str = DEFAULT_REPO, timeout: float = 10.0) -> dict | None:
    """Dernière version publiée : {"version", "tag", "zip_url", "notes"} ou None."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest", headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    asset = next((a for a in data.get("assets", []) if ASSET_RX.match(a.get("name", ""))), None)
    if not asset:
        return None
    return {"version": ".".join(map(str, parse_version(data.get("tag_name", "")))), "tag": data.get("tag_name"),
            "zip_url": asset["browser_download_url"],
            "notes": (data.get("body") or "").split("\n---")[0].strip()}   # sans la config requise


def download(url: str, dest: Path, timeout: float = 60.0) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
    tmp = dest.with_suffix(".part")
    with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(dest)
    return dest


# ---------------------------------------------------------------------------- application
def is_dev_checkout(root: Path) -> bool:
    return (Path(root) / ".git").exists()


def _safe_rel(rel: str) -> str | None:
    rel = rel.replace("\\", "/").lstrip("/")
    if not rel or rel.endswith("/") or ".." in rel.split("/") or ":" in rel:
        return None
    if rel.startswith(PROTECTED_PREFIXES):
        return None
    return rel


def load_manifest(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": "0.0.0", "fichiers": {}}


def apply_zip(zip_path: Path, root: Path) -> dict:
    """Installe le contenu du zip dans `root`. Retourne le bilan (fichiers écrits, conservés…)."""
    root = Path(root)
    old = load_manifest(root / MANIFEST).get("fichiers", {})
    report = {"ecrits": [], "supprimes": [], "conserves": [], "dependances": False}
    with tempfile.TemporaryDirectory(prefix="scribo-maj-") as tmpd:
        tmp = Path(tmpd)
        with zipfile.ZipFile(zip_path) as z:
            for info in z.infolist():
                rel = _safe_rel(info.filename)
                if rel:
                    z.extract(info, tmp)
        new_m = load_manifest(tmp / MANIFEST)
        new = new_m.get("fichiers", {})
        if not new:
            raise RuntimeError("Archive de mise à jour sans manifeste : abandon")
        # tout vérifier AVANT d'écrire quoi que ce soit (jamais d'installation à moitié mise à jour)
        for rel, h in new.items():
            rel = _safe_rel(rel)
            if rel and (not (tmp / rel).exists() or sha256(tmp / rel) != h):
                raise RuntimeError(f"Archive corrompue : {rel}")
        for rel, h in new.items():
            rel = _safe_rel(rel)
            if not rel:
                continue
            src, dst = tmp / rel, root / rel
            if dst.exists():
                cur = sha256(dst)
                if cur == h:
                    continue
                if rel in USER_FILES and cur != old.get(rel):
                    # modifié par l'utilisateur : on garde le sien, la nouvelle version à côté
                    shutil.copyfile(src, dst.with_name(dst.name + ".nouvelle-version"))
                    report["conserves"].append(rel)
                    continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            part = dst.with_name(dst.name + ".maj-tmp")
            shutil.copyfile(src, part)
            os.replace(part, dst)
            report["ecrits"].append(rel)
            if rel == "requirements.lock.txt":
                report["dependances"] = True
        # fichiers retirés de la nouvelle version (seulement s'ils n'ont pas été modifiés)
        for rel, h in old.items():
            rel = _safe_rel(rel)
            if not rel or rel in new or rel in USER_FILES:
                continue
            p = root / rel
            if p.exists() and sha256(p) == h:
                p.unlink()
                report["supprimes"].append(rel)
        shutil.copyfile(tmp / MANIFEST, root / MANIFEST)
    report["version"] = new_m.get("version", "?")
    return report


def find_uv() -> str | None:
    cands = [shutil.which("uv"),
             os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"),
             os.path.expanduser(r"~\.local\bin\uv.exe")]
    cands += [str(p) for p in Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")).glob("astral-sh.uv*/uv.exe")]
    return next((c for c in cands if c and Path(c).exists()), None)


def install_dependencies(root: Path) -> bool:
    """requirements.lock.txt a changé : mêmes réglages que install.ps1 (Python et cache dans .uv\\)."""
    uv = find_uv()
    if not uv:
        log.warning("uv introuvable : relancez install.ps1 pour mettre à jour les dépendances")
        return False
    env = dict(os.environ, UV_PYTHON_INSTALL_DIR=str(root / ".uv" / "python"), UV_CACHE_DIR=str(root / ".uv" / "cache"))
    py = root / ".venv" / "Scripts" / "python.exe"
    r = subprocess.run([uv, "pip", "install", "--python", str(py), "-r", str(root / "requirements.lock.txt")],
                       cwd=root, env=env, capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        log.warning("Dépendances non mises à jour : %s", r.stderr[-500:])
    return r.returncode == 0


def set_installed_version(version: str) -> bool:
    """Version affichée dans Paramètres > Applications, après une mise à jour automatique."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
        return True
    except OSError:
        return False   # installé sans l'installateur (ancien zip, dépôt git) : rien à mettre à jour


def record(root: Path, info: dict) -> None:
    d = Path(root) / "data" / "maj"
    d.mkdir(parents=True, exist_ok=True)
    (d / "derniere.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")


def last_update(root: Path) -> dict | None:
    p = Path(root) / "data" / "maj" / "derniere.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------- orchestration
def check(repo: str = DEFAULT_REPO) -> dict | None:
    """Version plus récente disponible ? (None si hors ligne, à jour, ou erreur)."""
    if not online():
        log.info("Mises à jour : hors ligne, vérification ignorée")
        return None
    try:
        rel = latest_release(repo)
    except Exception as e:
        log.info("Mises à jour : vérification impossible (%s)", e)
        return None
    if rel and is_newer(rel["version"]):
        return rel
    return None


def update(root: Path, rel: dict) -> dict:
    """Télécharge et installe `rel` (résultat de check()). Lève une exception en cas d'échec."""
    root = Path(root)
    if is_dev_checkout(root):
        raise RuntimeError("Installation de développement (dépôt git) : utilisez git pull")
    work = root / "data" / "maj"
    work.mkdir(parents=True, exist_ok=True)
    lock = work / "verrou"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if time.time() - lock.stat().st_mtime < 900:
            raise RuntimeError("Une mise à jour est déjà en cours")
        lock.unlink(missing_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.close(fd)
    try:
        zp = download(rel["zip_url"], work / f"Scribo-{rel['version']}.zip")
        rep = apply_zip(zp, root)
        if rep["dependances"]:
            rep["dependances_ok"] = install_dependencies(root)
        zp.unlink(missing_ok=True)
        info = {"version": rep["version"], "depuis": __version__, "notes": rel.get("notes", ""),
                "date": time.strftime("%Y-%m-%d %H:%M"), "conserves": rep["conserves"], "vu": False}
        record(root, info)
        set_installed_version(rep["version"])
        log.info("Mis à jour %s -> %s (%d fichiers, conservés : %s)", __version__, rep["version"],
                 len(rep["ecrits"]), rep["conserves"])
        return info
    finally:
        lock.unlink(missing_ok=True)


def write_manifest(root: Path, files: list[str], version: str) -> Path:
    """Manifeste d'une version (utilisé par tools/publier_version.py)."""
    root = Path(root)
    m = {"version": version, "fichiers": {f: sha256(root / f) for f in sorted(files) if (root / f).is_file()}}
    p = root / MANIFEST
    p.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


if __name__ == "__main__":  # python -m rpma.updater : vérification manuelle
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    r = check()
    print(f"Version installée : {__version__}")
    print(f"Nouvelle version : {r['version']}" if r else "À jour (ou hors ligne).")
    sys.exit(0)
