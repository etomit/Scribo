"""Liste des processus ciblables (FiveM, Discord, autres) et résolution du processus racine.

La capture « process loopback » de Windows inclut l'arborescence du PID donné :
on vise donc le processus RACINE (ex. FiveM.exe), dont les enfants
(FiveM_b3258_GTAProcess.exe qui joue le son du jeu et du chat vocal, navigateur
CEF…) sont inclus automatiquement — même s'ils sont relancés.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field

import psutil


@dataclass
class ProcessTarget:
    key: str              # "fivem", "discord", "pid:1234"
    label: str
    pid: int | None
    exe: str = ""
    children: list[str] = field(default_factory=list)
    has_audio: bool = False

    def to_dict(self) -> dict:
        return {"key": self.key, "label": self.label, "pid": self.pid, "exe": self.exe,
                "children": self.children, "has_audio": self.has_audio}


def _matches(name: str, patterns: list[str]) -> bool:
    return any(re.search(p, name, re.IGNORECASE) for p in patterns)


def find_root(patterns: list[str]) -> psutil.Process | None:
    """Processus correspondant aux motifs dont le parent NE correspond PAS (= racine)."""
    candidates = []
    for p in psutil.process_iter(["pid", "name", "ppid", "create_time"]):
        try:
            name = p.info["name"] or ""
            if not _matches(name, patterns):
                continue
            parent_name = ""
            try:
                parent = psutil.Process(p.info["ppid"]) if p.info["ppid"] else None
                parent_name = parent.name() if parent else ""
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            is_root = not _matches(parent_name, patterns)
            candidates.append((not is_root, p.info.get("create_time") or 0, p))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if not candidates:
        return None
    # racines d'abord, puis la plus ancienne
    candidates.sort(key=lambda c: (c[0], c[1]))
    return candidates[0][2]


def children_names(proc: psutil.Process, limit: int = 12) -> list[str]:
    try:
        names = sorted({c.name() for c in proc.children(recursive=True)})
        return names[:limit]
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return []


def audio_session_pids() -> set[int]:
    """PID des processus qui ont une session audio Windows active (pycaw, optionnel)."""
    if sys.platform != "win32":
        return set()
    try:
        from pycaw.pycaw import AudioUtilities  # type: ignore
        pids = set()
        for s in AudioUtilities.GetAllSessions():
            if s.Process is not None:
                pids.add(s.Process.pid)
        return pids
    except Exception:
        return set()


def list_targets(profiles: dict) -> list[ProcessTarget]:
    """Cibles proposées dans l'interface : profils configurés + processus produisant du son."""
    out: list[ProcessTarget] = []
    audio_pids = audio_session_pids()
    used_pids = set()
    for key, prof in profiles.items():
        root = find_root(prof.get("motifs", []))
        label = prof.get("libelle", key)
        if root is not None:
            tree = {root.pid} | {c.pid for c in _safe_children(root)}
            used_pids |= tree
            out.append(ProcessTarget(key=key, label=f"{label} — {root.name()} (PID {root.pid})",
                                     pid=root.pid, exe=root.name(), children=children_names(root),
                                     has_audio=bool(tree & audio_pids)))
        else:
            out.append(ProcessTarget(key=key, label=f"{label} — non lancé", pid=None))
    # Autres processus avec une session audio (navigateur, lecteur…)
    for pid in sorted(audio_pids - used_pids):
        try:
            p = psutil.Process(pid)
            out.append(ProcessTarget(key=f"pid:{pid}", label=f"{p.name()} (PID {pid})", pid=pid,
                                     exe=p.name(), has_audio=True))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return out


def _safe_children(p: psutil.Process) -> list[psutil.Process]:
    try:
        return p.children(recursive=True)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return []


def resolve_target(target: str, profiles: dict) -> tuple[int | None, str]:
    """« fivem » / « discord » / « pid:1234 » / « exe:Nom.exe » -> (pid racine, libellé)."""
    target = (target or "").strip()
    if target.startswith("pid:"):
        pid = int(target[4:])
        try:
            return pid, psutil.Process(pid).name()
        except psutil.NoSuchProcess:
            return None, f"PID {pid} introuvable"
    if target.startswith("exe:"):
        root = find_root(["^" + re.escape(target[4:]) + "$"])
        return (root.pid, root.name()) if root else (None, target[4:])
    prof = profiles.get(target)
    if not prof:
        return None, target
    root = find_root(prof.get("motifs", []))
    return (root.pid, root.name()) if root else (None, prof.get("libelle", target))
