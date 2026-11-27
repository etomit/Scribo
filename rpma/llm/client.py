"""Client minimal pour Ollama (http://127.0.0.1:11434), 100 % local."""

from __future__ import annotations

import json
import logging
import re
import threading
import time

import httpx

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, host: str = "http://127.0.0.1:11434", model: str = "qwen3:14b",
                 num_ctx: int = 16384, temperature: float = 0.2, keep_alive: str = "5m",
                 timeout: float = 900.0, max_output_tokens: int = 4096):
        self.host = host.rstrip("/")
        self.model = model
        self.num_ctx = num_ctx
        self.temperature = temperature
        self.keep_alive = keep_alive
        self.timeout = timeout
        # Plafond de sortie : sans lui, un modèle qui part en boucle (JSON répété sans fin) génère jusqu'au
        # délai d'expiration (constaté : 7 min 30 au lieu de 27 s). Avec 4096 jetons, une boucle coûte ~75 s.
        self.max_output_tokens = max_output_tokens
        self._think_supported: bool | None = None
        self.last_stats: dict = {}

    # ------------------------------------------------------------------ état
    def available(self) -> bool:
        try:
            r = httpx.get(f"{self.host}/api/tags", timeout=3)
            return r.status_code == 200
        except Exception:
            return False

    def models(self) -> list[str]:
        try:
            r = httpx.get(f"{self.host}/api/tags", timeout=5)
            return [m["name"] for m in r.json().get("models", [])]
        except Exception:
            return []

    def unload(self, model: str | None = None) -> None:
        """Libère la VRAM occupée par le modèle."""
        try:
            httpx.post(f"{self.host}/api/generate", json={"model": model or self.model, "keep_alive": 0}, timeout=30)
        except Exception:
            pass

    def unload_async(self) -> None:
        """unload() en arrière-plan : rend la VRAM au jeu sans retarder l'appelant."""
        threading.Thread(target=self.unload, name="llm-unload", daemon=True).start()

    # ------------------------------------------------------------------ appels
    def chat(self, system: str, user: str, schema: dict | None = None, temperature: float | None = None,
             max_tokens: int | None = None) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {"temperature": self.temperature if temperature is None else temperature,
                        "num_ctx": self.num_ctx},
        }
        cap = max_tokens or self.max_output_tokens
        if cap:
            payload["options"]["num_predict"] = int(cap)
        if schema is not None:
            payload["format"] = schema
        # Les modèles « à raisonnement » (qwen3…) sont bien plus lents en mode réflexion :
        # on la désactive pour ces tâches d'extraction.
        if self._think_supported is not False:
            payload["think"] = False
        t0 = time.perf_counter()
        try:
            r = httpx.post(f"{self.host}/api/chat", json=payload, timeout=self.timeout)
            if r.status_code == 400 and "think" in r.text.lower():
                self._think_supported = False
                payload.pop("think", None)
                r = httpx.post(f"{self.host}/api/chat", json=payload, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise LLMError(f"Ollama injoignable sur {self.host} : {e}. Ollama est-il lancé ?") from e
        if r.status_code != 200:
            raise LLMError(f"Ollama a répondu {r.status_code} : {r.text[:300]}")
        data = r.json()
        self.last_stats = {
            "duree_s": round(time.perf_counter() - t0, 2),
            "jetons_entree": data.get("prompt_eval_count"),
            "jetons_sortie": data.get("eval_count"),
            "jetons_par_s": round(data.get("eval_count", 0) / max(1e-9, data.get("eval_duration", 1) / 1e9), 1),
        }
        content = data.get("message", {}).get("content", "")
        return _strip_think(content)

    def chat_json(self, system: str, user: str, schema: dict, retries: int = 2, **kw) -> dict:
        last_err = None
        base_t = kw.pop("temperature", None)
        for attempt in range(retries + 1):
            # nouvel essai un peu moins « figé » : une boucle de répétition se reproduit souvent à l'identique
            t = base_t if attempt == 0 else min(1.0, (self.temperature if base_t is None else base_t) + 0.3 * attempt)
            txt = self.chat(system, user, schema=schema, temperature=t, **kw)
            try:
                return parse_json(txt)
            except ValueError as e:
                last_err = e
                log.warning("Réponse JSON invalide (essai %d) : %s", attempt + 1, e)
                user = user + "\n\nRAPPEL : réponds UNIQUEMENT avec un objet JSON valide conforme au schéma."
        raise LLMError(f"Le modèle n'a pas produit de JSON valide : {last_err}")


def _strip_think(s: str) -> str:
    return re.sub(r"<think>.*?</think>", "", s, flags=re.DOTALL).strip()


def parse_json(txt: str) -> dict:
    txt = txt.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.DOTALL)
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", txt, flags=re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError as e:
                raise ValueError(str(e)) from e
        raise ValueError("aucun objet JSON trouvé")


def estimate_tokens(text: str) -> int:
    """Estimation grossière pour le français (≈ 3,5 caractères par jeton)."""
    return int(len(text) / 3.5) + 1
