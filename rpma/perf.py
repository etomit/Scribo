"""Mesure de l'impact sur la machine pendant une session (CPU, RAM, GPU, VRAM).

Écrit `perf.csv` dans le dossier de la réunion et produit un résumé (moyenne / max)
repris dans le compte rendu et documenté dans le README.
"""

from __future__ import annotations

import csv
import logging
import threading
import time
from pathlib import Path

import psutil

log = logging.getLogger(__name__)


class PerfMonitor:
    def __init__(self, out_csv: Path | None, interval_s: float = 2.0, game_pid_fn=None):
        self.out_csv = out_csv
        self.interval = interval_s
        self.game_pid_fn = game_pid_fn
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="perf", daemon=True)
        self.samples: list[dict] = []
        self.latest: dict = {}
        self.error: str | None = None      # exception du fil de mesure (diagnostic)
        self._procs: dict[int, psutil.Process] = {}
        self._nvml = None
        self._handle = None
        try:
            import pynvml

            pynvml.nvmlInit()
            self._nvml = pynvml
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        except Exception:
            self._nvml = None

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> dict:
        self._stop.set()
        self._thread.join(timeout=5)
        return self.summary()

    def _proc_tree(self) -> list[psutil.Process]:
        """Processus de l'outil (lui + enfants, ex. proccap.exe).

        Les objets psutil.Process sont CONSERVÉS d'une mesure à l'autre : cpu_percent(None)
        renvoie toujours 0,0 au premier appel sur un nouvel objet (cpu_outil_pct restait à 0).
        """
        me = psutil.Process()
        try:
            current = [me] + me.children(recursive=True)
        except psutil.Error:
            current = [me]
        tree = [self._procs.get(p.pid, p) for p in current]
        self._procs = {p.pid: p for p in tree}
        return tree

    def _run(self) -> None:
        try:
            self._measure()
        except Exception as e:  # le fil ne doit jamais mourir en silence
            self.error = f"{type(e).__name__}: {e}"
            log.warning("Mesure de performance interrompue : %s", self.error)

    def _measure(self) -> None:
        procs = self._proc_tree()
        for p in procs:
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass
        psutil.cpu_percent(None)
        game = None
        writer = None
        fh = None
        if self.out_csv:
            self.out_csv.parent.mkdir(parents=True, exist_ok=True)
            fh = open(self.out_csv, "w", newline="", encoding="utf-8")
            writer = csv.DictWriter(fh, fieldnames=["t", "cpu_systeme_pct", "cpu_outil_pct", "ram_outil_mo",
                                                    "gpu_util_pct", "vram_totale_mo", "vram_outil_mo",
                                                    "cpu_jeu_pct"])
            writer.writeheader()
        t0 = time.monotonic()
        try:
            while not self._stop.wait(self.interval):
                procs = self._proc_tree()
                cpu_tool, ram_tool = 0.0, 0.0
                for p in procs:
                    try:
                        cpu_tool += p.cpu_percent(None)
                        ram_tool += p.memory_info().rss / 2**20
                    except psutil.Error:
                        pass
                row = {"t": round(time.monotonic() - t0, 1), "cpu_systeme_pct": psutil.cpu_percent(None),
                       "cpu_outil_pct": round(cpu_tool / psutil.cpu_count(), 1), "ram_outil_mo": round(ram_tool),
                       "gpu_util_pct": "", "vram_totale_mo": "", "vram_outil_mo": "", "cpu_jeu_pct": ""}
                if self._nvml is not None:
                    try:
                        util = self._nvml.nvmlDeviceGetUtilizationRates(self._handle)
                        mem = self._nvml.nvmlDeviceGetMemoryInfo(self._handle)
                        row["gpu_util_pct"] = util.gpu
                        row["vram_totale_mo"] = round(mem.used / 2**20)
                        pids = {p.pid for p in procs}
                        used = 0
                        for fn in ("nvmlDeviceGetComputeRunningProcesses", "nvmlDeviceGetGraphicsRunningProcesses"):
                            try:
                                for gp in getattr(self._nvml, fn)(self._handle):
                                    if gp.pid in pids and gp.usedGpuMemory:
                                        used += gp.usedGpuMemory
                            except Exception:
                                pass
                        row["vram_outil_mo"] = round(used / 2**20) if used else ""
                    except Exception:
                        pass
                if self.game_pid_fn:
                    try:
                        gpid = self.game_pid_fn()
                        if gpid and (game is None or game.pid != gpid):
                            game = psutil.Process(gpid)
                            game.cpu_percent(None)
                        elif game is not None:
                            row["cpu_jeu_pct"] = round(game.cpu_percent(None) / psutil.cpu_count(), 1)
                    except psutil.Error:
                        game = None
                self.samples.append(row)
                self.latest = row
                if writer:
                    writer.writerow(row)
                    fh.flush()
        finally:
            if fh:
                fh.close()

    def summary(self) -> dict:
        out = {}
        keys = ["cpu_systeme_pct", "cpu_outil_pct", "ram_outil_mo", "gpu_util_pct", "vram_totale_mo", "vram_outil_mo", "cpu_jeu_pct"]
        for k in keys:
            vals = [float(s[k]) for s in self.samples if s.get(k) not in ("", None)]
            if vals:
                out[k] = {"moyenne": round(sum(vals) / len(vals), 1), "max": round(max(vals), 1)}
        out["nb_mesures"] = len(self.samples)
        return out
