"""Surveillance du dossier knowledge/ : recharge le lexique et réindexe automatiquement."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)


class KnowledgeWatcher:
    """Appelle `on_change(chemins)` après une rafale de modifications (anti-rebond)."""

    def __init__(self, folder: Path, on_change: Callable[[set[str]], None], debounce_s: float = 3.0):
        self.folder = Path(folder)
        self.on_change = on_change
        self.debounce_s = debounce_s
        self._pending: set[str] = set()
        self._last = 0.0
        self._lock = threading.Lock()
        self._observer = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="knowledge-watch", daemon=True)

    def start(self) -> None:
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except Exception:  # pragma: no cover
            log.warning("watchdog absent : pas de réindexation automatique")
            return
        parent = self

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):
                if event.is_directory:
                    return
                p = str(getattr(event, "dest_path", "") or event.src_path)
                parts = Path(p).parts
                if "voix" in parts or "modeles" in parts or p.endswith((".tmp", "~")):
                    return  # empreintes vocales et modèles de compte rendu : rien à réindexer
                with parent._lock:
                    parent._pending.add(p)
                    parent._last = time.monotonic()

        self._observer = Observer()
        self._observer.schedule(Handler(), str(self.folder), recursive=True)
        self._observer.start()
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(1.0):
            batch: set[str] = set()
            with self._lock:
                if self._pending and time.monotonic() - self._last >= self.debounce_s:
                    batch, self._pending = self._pending, set()
            if batch:
                try:
                    self.on_change(batch)
                except Exception:
                    log.exception("Erreur pendant la réindexation")

    def stop(self) -> None:
        self._stop.set()
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=3)
