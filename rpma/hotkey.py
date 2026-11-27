"""Raccourcis clavier globaux Windows (RegisterHotKey), utilisables jeu au premier plan.

RegisterHotKey ne nécessite ni droits administrateur ni crochet clavier (pas de
détection anti-triche) ; le raccourci est reçu même quand FiveM a le focus.
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Callable

log = logging.getLogger(__name__)

MODS = {"alt": 0x0001, "ctrl": 0x0002, "control": 0x0002, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

_VK = {f"f{i}": 0x6F + i for i in range(1, 25)}
_VK.update({"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "pause": 0x13, "insert": 0x2D,
            "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
            "scrolllock": 0x91, "printscreen": 0x2C})
_VK.update({c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"})
_VK.update({f"num{i}": 0x60 + i for i in range(10)})


def parse_hotkey(spec: str) -> tuple[int, int]:
    parts = [p.strip().lower() for p in spec.replace(" ", "").split("+") if p.strip()]
    mods, vk = 0, None
    for p in parts:
        if p in MODS:
            mods |= MODS[p]
        elif p in _VK:
            vk = _VK[p]
        else:
            raise ValueError(f"Touche inconnue dans le raccourci « {spec} » : {p}")
    if vk is None:
        raise ValueError(f"Raccourci « {spec} » sans touche principale")
    return mods, vk


ALONE_OK = {f"f{i}" for i in range(13, 25)} | {"pause", "scrolllock"}


def validate_hotkey(spec: str) -> str:
    """Normalise un raccourci (« Ctrl + Alt + N » -> « ctrl+alt+n ») ou lève ValueError avec un message clair."""
    parts = [p.strip().lower() for p in str(spec or "").replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise ValueError("Raccourci vide")
    mods = [p for p in parts if p in MODS]
    keys = [p for p in parts if p not in MODS]
    if len(keys) != 1:
        raise ValueError(f"« {spec} » : il faut exactement une touche principale (ex. Ctrl+Alt+N)")
    parse_hotkey("+".join(parts))  # touche inconnue -> ValueError
    if not mods and keys[0] not in ALONE_OK:
        raise ValueError(f"« {spec} » : ajoutez Ctrl, Alt, Maj ou Win, sinon la touche ne marcherait plus ailleurs")
    order = ["ctrl", "alt", "shift", "win"]
    norm_mods = sorted({"ctrl" if m == "control" else m for m in mods}, key=order.index)
    return "+".join(norm_mods + keys)


def beep(kind: str = "start") -> None:
    if sys.platform != "win32":
        return
    try:
        import winsound

        freq = {"start": 1200, "stop": 600, "pause": 900, "error": 300}.get(kind, 800)
        winsound.Beep(freq, 120)
        if kind == "stop":
            winsound.Beep(450, 120)
    except Exception:
        pass


class HotkeyManager:
    def __init__(self):
        self._bindings: list[tuple[str, Callable[[], None]]] = []
        self._thread: threading.Thread | None = None
        self._thread_id = None
        self.errors: list[str] = []

    def add(self, spec: str, callback: Callable[[], None]) -> None:
        if spec:
            self._bindings.append((spec, callback))

    def start(self) -> None:
        if sys.platform != "win32" or not self._bindings:
            return
        self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        ids = {}
        for i, (spec, cb) in enumerate(self._bindings, start=1):
            try:
                mods, vk = parse_hotkey(spec)
            except ValueError as e:
                self.errors.append(str(e))
                continue
            if not user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                msg = f"Raccourci {spec} déjà utilisé par une autre application"
                self.errors.append(msg)
                log.warning(msg)
                continue
            ids[i] = cb
            log.info("Raccourci global actif : %s", spec)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                try:
                    ids[msg.wParam]()
                except Exception:
                    log.exception("Erreur du raccourci")
        for i in ids:
            user32.UnregisterHotKey(None, i)

    def stop(self) -> None:
        if sys.platform == "win32" and self._thread_id:
            import ctypes

            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
