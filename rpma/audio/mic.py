"""Capture du micro (WASAPI via sounddevice / PortAudio)."""

from __future__ import annotations

import logging
import time
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)


def list_input_devices(api_name: str = "Windows WASAPI") -> list[dict]:
    """Micros disponibles pour l'API demandée (repli : toutes les entrées)."""
    import sounddevice as sd

    apis = sd.query_hostapis()
    wanted = {i for i, a in enumerate(apis) if api_name.lower() in a["name"].lower()}
    devices = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] <= 0:
            continue
        if wanted and d["hostapi"] not in wanted:
            continue
        devices.append({"index": i, "name": d["name"], "rate": int(d["default_samplerate"]),
                        "channels": int(d["max_input_channels"]), "api": apis[d["hostapi"]]["name"]})
    if not devices and wanted:
        return list_input_devices(api_name="")
    return devices


def resolve_device(wanted: str | int | None, api_name: str) -> dict:
    import sounddevice as sd

    devs = list_input_devices(api_name)
    if not devs:
        raise RuntimeError("Aucun micro détecté")
    if wanted is None or wanted == "":
        # périphérique d'entrée par défaut de l'API choisie
        try:
            apis = sd.query_hostapis()
            for a in apis:
                if api_name.lower() in a["name"].lower() and a["default_input_device"] >= 0:
                    for d in devs:
                        if d["index"] == a["default_input_device"]:
                            return d
        except Exception:
            pass
        return devs[0]
    if isinstance(wanted, int) or str(wanted).isdigit():
        for d in devs:
            if d["index"] == int(wanted):
                return d
    for d in devs:
        if str(wanted).lower() in d["name"].lower():
            return d
    # micro de config.yaml absent de ce PC (autre utilisateur, micro débranché) : micro par défaut
    log.warning("Micro « %s » introuvable, micro par défaut utilisé. Disponibles : %s",
                wanted, [d["name"] for d in devs])
    return resolve_device(None, api_name)


class MicCapture:
    """Capture micro ; appelle on_audio(frames (n, c) float32, t_perf du 1er échantillon)."""

    def __init__(self, device: dict, on_audio: Callable[[np.ndarray, float], None], blocksize_ms: int = 20):
        self.device = device
        self.on_audio = on_audio
        self.rate = int(device["rate"])
        self.channels = 1
        self.blocksize = int(self.rate * blocksize_ms / 1000)
        self._stream = None
        self._offset: float | None = None  # perf_counter - temps PortAudio

    def start(self) -> None:
        import sounddevice as sd

        extra = None
        try:
            # WASAPI partagé : n'empêche pas Discord/FiveM d'utiliser le micro
            if "wasapi" in self.device.get("api", "").lower():
                extra = sd.WasapiSettings(exclusive=False)
        except Exception:
            extra = None

        def callback(indata, frames, time_info, status):  # thread audio : rester léger
            if status:
                log.debug("micro : %s", status)
            now = time.perf_counter()
            try:
                adc = time_info.inputBufferAdcTime
                cur = time_info.currentTime
                if adc and cur:
                    t_first = now - (cur - adc)
                else:
                    t_first = now - frames / self.rate
            except Exception:
                t_first = now - frames / self.rate
            self.on_audio(indata.copy(), t_first)

        self._stream = sd.InputStream(device=self.device["index"], samplerate=self.rate, channels=self.channels,
                                      dtype="float32", blocksize=self.blocksize, callback=callback,
                                      extra_settings=extra, latency="low")
        self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None
