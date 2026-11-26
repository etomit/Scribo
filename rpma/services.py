"""Conteneur des services partagés (config, lexique, modèles, index, LLM, bus d'événements)."""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from .config import Config
from .events import EventBus
from .lexicon.model import Lexicon
from .lexicon.normalizer import Normalizer
from .lexicon.prompt import build_prompt
from .llm.client import OllamaClient
from .secrets import get_hf_token

log = logging.getLogger(__name__)


class Services:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.bus = EventBus()
        self._lock = threading.RLock()
        self.lexicon = Lexicon.load(cfg.knowledge_dir)
        self.normalizer = Normalizer(self.lexicon, fuzzy=cfg.lexique.correction_floue,
                                     fuzzy_threshold=cfg.lexique.seuil_flou,
                                     fuzzy_phonetic_threshold=cfg.lexique.seuil_flou_phonetique)
        self._prompt_cache: tuple[str, str] | None = None
        self._live_engine = None
        self._embedder = None
        self._rag = None
        self.session = None          # LiveSession en cours
        self.jobs: dict[str, dict] = {}  # traitements post-réunion {dossier: état}

    # ------------------------------------------------------------------ lexique
    def reload_lexicon(self) -> None:
        with self._lock:
            try:
                lex = Lexicon.load(self.cfg.knowledge_dir)
            except Exception as e:
                self.bus.publish("error", message=f"Lexique invalide, ancienne version conservée : {e}")
                raise
            self.lexicon = lex
            self.normalizer.rebuild(lex)
            self._prompt_cache = None
            self.bus.publish("info", message=f"Lexique rechargé : {len(lex.terms)} termes, {len(lex.codes)} codes, "
                                             f"{len(lex.agents)} agents")

    def whisper_prompt(self, engine=None) -> tuple[str, str]:
        with self._lock:
            if self._prompt_cache is None:
                counter = engine.count_tokens if engine is not None and engine.loaded else None
                self._prompt_cache = build_prompt(self.lexicon, self.cfg.asr.prompt.max_tokens, count_tokens=counter)
            return self._prompt_cache

    def me_label(self) -> str:
        me = self.lexicon.me()
        return me.label if me else self.cfg.general.nom_moi

    def agent_labels(self) -> dict[str, str]:
        return {a.id: a.label for a in self.lexicon.agents}

    # ------------------------------------------------------------------ modèles
    def live_engine(self):
        from .asr.engine import WhisperEngine

        with self._lock:
            if self._live_engine is None:
                c = self.cfg.asr
                self._live_engine = WhisperEngine(c.modele_live, c.device, c.compute_type,
                                                  cpu_threads=self.cfg.performance.threads_cpu)
            return self._live_engine

    def final_engine(self):
        from .asr.engine import WhisperEngine

        c = self.cfg.asr
        return WhisperEngine(c.modele_final, c.device, c.compute_type, cpu_threads=self.cfg.performance.threads_cpu)

    def embedder(self):
        from .speakers.embedder import SpeakerEmbedder

        with self._lock:
            if self._embedder is None:
                c = self.cfg.locuteurs
                self._embedder = SpeakerEmbedder(c.empreinte, self.cfg.asr.device, get_hf_token(), c.normaliser)
            return self._embedder

    def voice_store(self):
        from .speakers.store import VoiceStore

        return VoiceStore(self.cfg.knowledge_dir, self.cfg.locuteurs.empreinte)

    def rag(self):
        from .rag.index import DocIndex, Embedder

        with self._lock:
            if self._rag is None:
                r = self.cfg.rag
                self._rag = DocIndex(self.cfg.knowledge_dir, self.cfg.data_dir,
                                     Embedder(r.modele_embeddings, r.device), r.taille_morceau, r.recouvrement)
            return self._rag

    def rag_device(self, busy: bool) -> str:
        d = self.cfg.rag.device
        if d != "auto":
            return d
        return "cpu" if busy else self.cfg.asr.device

    def llm(self) -> OllamaClient:
        c = self.cfg.llm
        return OllamaClient(c.hote, c.modele, c.contexte, c.temperature, c.keep_alive,
                            max_output_tokens=int(c.get("max_jetons_sortie", 4096)))

    def free_live_models(self) -> None:
        """Libère la VRAM des modèles du direct (avant la passe finale / le LLM)."""
        with self._lock:
            if self._live_engine is not None:
                self._live_engine.unload()
            if self._embedder is not None:
                self._embedder.unload()

    @property
    def meetings_dir(self) -> Path:
        p = self.cfg.meetings_dir
        p.mkdir(parents=True, exist_ok=True)
        return p
