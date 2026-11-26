"""Pilotage du module natif proccap.exe (capture par processus) depuis Python."""

from __future__ import annotations

import json
import logging
import struct
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)

HEADER = struct.Struct("<4sIQII")  # magic, frames, qpc100ns, flags, reserved
MAGIC = b"RPMA"
FLAG_SILENT = 0x2


def find_helper(native_dir: Path) -> Path:
    for name in ("proccap.exe", "proccap"):
        p = native_dir / name
        if p.exists():
            return p
    raise FileNotFoundError(f"Module natif introuvable dans {native_dir} (lancez install.ps1)")


def parse_stream(read: Callable[[int], bytes], channels: int,
                 on_packet: Callable[[np.ndarray, float, int], None],
                 stop: threading.Event | None = None) -> None:
    """Lit les paquets « RPMA » d'un flux binaire et appelle on_packet(frames, t_perf, flags).

    t_perf est dans la même base que time.perf_counter() (QPC en secondes).
    Séparée du processus pour pouvoir être testée sur n'importe quel OS.
    """
    def read_exact(n: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < n:
            chunk = read(n - len(buf))
            if not chunk:
                return None
            buf += chunk
        return bytes(buf)

    while stop is None or not stop.is_set():
        hdr = read_exact(HEADER.size)
        if hdr is None:
            return
        magic, frames, qpc, flags, _ = HEADER.unpack(hdr)
        if magic != MAGIC:
            # désynchronisation : on cherche le prochain « RPMA »
            log.warning("flux proccap désynchronisé, resynchronisation")
            window = hdr
            while MAGIC not in window:
                b = read(1)
                if not b:
                    return
                window = (window + b)[-64:]
            rest = window[window.index(MAGIC):]
            more = read_exact(HEADER.size - len(rest))
            if more is None:
                return
            magic, frames, qpc, flags, _ = HEADER.unpack(rest + more)
        payload = read_exact(frames * channels * 2)
        if payload is None:
            return
        pcm = np.frombuffer(payload, dtype="<i2").reshape(-1, channels).astype(np.float32) / 32768.0
        on_packet(pcm, qpc * 1e-7, flags)


class ProcessCapture:
    """Lance proccap.exe sur un PID et pousse l'audio vers une callback."""

    def __init__(self, helper: Path, pid: int, rate: int = 48000, channels: int = 2,
                 on_audio: Callable[[np.ndarray, float], None] | None = None,
                 on_status: Callable[[dict], None] | None = None):
        self.helper, self.pid, self.rate, self.channels = helper, pid, rate, channels
        self.on_audio = on_audio
        self.on_status = on_status
        self.proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.started = threading.Event()
        self.error: str | None = None
        self.packets = 0

    def start(self, timeout: float = 5.0) -> None:
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW
        self.proc = subprocess.Popen(
            [str(self.helper), "--pid", str(self.pid), "--rate", str(self.rate), "--channels", str(self.channels)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            bufsize=0, creationflags=flags,
        )
        t1 = threading.Thread(target=self._read_audio, name="proccap-audio", daemon=True)
        t2 = threading.Thread(target=self._read_status, name="proccap-status", daemon=True)
        self._threads = [t1, t2]
        t1.start()
        t2.start()
        if not self.started.wait(timeout):
            err = self.error or "le module natif n'a pas démarré"
            self.stop()
            raise RuntimeError(f"Capture du processus {self.pid} impossible : {err}")

    def _read_audio(self) -> None:
        assert self.proc and self.proc.stdout
        out = self.proc.stdout

        def on_packet(pcm: np.ndarray, t: float, flags: int) -> None:
            self.packets += 1
            if self.on_audio:
                self.on_audio(pcm, t)

        try:
            parse_stream(out.read, self.channels, on_packet, self._stop)
        except Exception as e:  # pragma: no cover
            log.exception("lecture proccap : %s", e)

    def _read_status(self) -> None:
        assert self.proc and self.proc.stderr
        for raw in iter(self.proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                evt = json.loads(line)
            except json.JSONDecodeError:
                evt = {"event": "log", "message": line}
            if evt.get("event") == "started":
                self.started.set()
            elif evt.get("event") == "error":
                self.error = f"{evt.get('where')} {evt.get('hresult', '')}".strip()
            if self.on_status:
                self.on_status(evt)

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self) -> None:
        self._stop.set()
        if self.proc is not None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.write(b"q\n")
                    self.proc.stdin.close()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        for t in self._threads:
            t.join(timeout=2)


class ResilientProcessCapture:
    """Capture qui suit le processus cible : si FiveM redémarre (changement de serveur),
    le nouveau PID racine est retrouvé et la capture relancée automatiquement."""

    def __init__(self, helper: Path, resolve: Callable[[], tuple[int | None, str]], rate: int, channels: int,
                 on_audio: Callable[[np.ndarray, float], None], on_status: Callable[[dict], None] | None = None,
                 auto_reconnect: bool = True, poll_s: float = 3.0):
        self.helper, self.resolve, self.rate, self.channels = helper, resolve, rate, channels
        self.on_audio, self.on_status = on_audio, on_status
        self.auto_reconnect, self.poll_s = auto_reconnect, poll_s
        self._cap: ProcessCapture | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.current_pid: int | None = None
        self.label = ""

    def start(self) -> None:
        self._try_connect(raise_on_error=False)
        self._thread = threading.Thread(target=self._watch, name="proccap-watch", daemon=True)
        self._thread.start()

    def _status(self, evt: dict) -> None:
        if self.on_status:
            self.on_status(evt)

    def _try_connect(self, raise_on_error: bool) -> None:
        pid, label = self.resolve()
        self.label = label
        if pid is None:
            self._status({"event": "waiting", "message": f"{label} : processus non trouvé, en attente…"})
            return
        cap = ProcessCapture(self.helper, pid, self.rate, self.channels, self.on_audio, self._status)
        try:
            cap.start()
        except Exception as e:
            self._status({"event": "error", "message": str(e)})
            if raise_on_error:
                raise
            return
        self._cap, self.current_pid = cap, pid
        self._status({"event": "connected", "pid": pid, "message": f"Capture de {label} (PID {pid})"})

    def _watch(self) -> None:
        while not self._stop.wait(self.poll_s):
            if not self.auto_reconnect:
                continue
            pid, _ = self.resolve()
            dead = self._cap is None or not self._cap.alive
            if pid is not None and (dead or pid != self.current_pid):
                if self._cap is not None:
                    self._cap.stop()
                    self._cap = None
                self._try_connect(raise_on_error=False)
            elif pid is None and self._cap is not None and not self._cap.alive:
                self._cap = None
                self.current_pid = None
                self._status({"event": "waiting", "message": "Processus fermé, en attente de relance…"})

    def stop(self) -> None:
        self._stop.set()
        if self._cap is not None:
            self._cap.stop()
        if self._thread is not None:
            self._thread.join(timeout=5)
