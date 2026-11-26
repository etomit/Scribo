"""Bus d'événements thread-safe : les threads audio/ASR publient, l'interface web écoute."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections import deque


class EventBus:
    def __init__(self, history: int = 400):
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._lock = threading.Lock()
        self.history: deque = deque(maxlen=history)

    def subscribe(self) -> asyncio.Queue:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subs.append((loop, q))
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs = [(lp, qq) for lp, qq in self._subs if qq is not q]

    def publish(self, kind: str, **data) -> None:
        evt = {"type": kind, "ts": time.time(), **data}
        if kind in ("segment", "partial", "status", "progress", "error", "info"):
            self.history.append(evt)
        msg = json.dumps(evt, ensure_ascii=False, default=str)
        with self._lock:
            subs = list(self._subs)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(_put_nowait, q, msg)
            except RuntimeError:
                pass  # boucle fermée


def _put_nowait(q: asyncio.Queue, msg: str) -> None:
    try:
        q.put_nowait(msg)
    except asyncio.QueueFull:
        pass
