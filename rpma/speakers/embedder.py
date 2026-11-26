"""Empreintes vocales (embeddings de locuteur).

Deux moteurs au choix (config `locuteurs.empreinte`) :
  - speechbrain : ECAPA-TDNN (speechbrain/spkrec-ecapa-voxceleb), 192 dimensions, libre d'accès ;
  - pyannote    : WeSpeaker ResNet34 (pyannote/wespeaker-voxceleb-resnet34-LM), 256 dimensions,
                  le même que celui utilisé par la diarisation community-1.
`tools/eval_testset.py` compare les deux sur le jeu de test.
"""

from __future__ import annotations

import logging
import threading

import numpy as np

from ..env import project_root

log = logging.getLogger(__name__)
RATE = 16000


def l2norm(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    return v / n if n > 0 else v


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(l2norm(a), l2norm(b)))


def normalize_level(audio: np.ndarray, target_dbfs: float = -23.0) -> np.ndarray:
    """Normalisation de niveau (RMS) : la radio en jeu est souvent plus faible/plus forte."""
    rms = float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
    if rms < 1e-5:
        return audio
    gain = 10 ** (target_dbfs / 20) / rms
    return np.clip(audio * min(gain, 20.0), -1.0, 1.0).astype(np.float32)


class SpeakerEmbedder:
    def __init__(self, backend: str = "speechbrain", device: str = "cuda", hf_token: str | None = None,
                 normalize: bool = True):
        self.backend = backend
        self.device = device
        self.hf_token = hf_token
        self.normalize = normalize
        self._model = None
        self._lock = threading.Lock()

    def _torch_device(self):
        import torch

        if self.device.startswith("cuda") and not torch.cuda.is_available():
            return torch.device("cpu")
        return torch.device(self.device)

    def load(self) -> "SpeakerEmbedder":
        if self._model is not None:
            return self
        dev = self._torch_device()
        if self.backend == "pyannote":
            from pyannote.audio import Inference, Model

            model = Model.from_pretrained("pyannote/wespeaker-voxceleb-resnet34-LM", token=self.hf_token)
            self._model = Inference(model, window="whole", device=dev)
        else:
            from speechbrain.inference.speaker import EncoderClassifier

            kwargs = {}
            try:
                from speechbrain.utils.fetching import LocalStrategy

                kwargs["local_strategy"] = LocalStrategy.COPY  # pas de liens symboliques sous Windows
            except Exception:
                pass
            savedir = project_root() / "models" / "spkrec-ecapa-voxceleb"
            self._model = EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb",
                                                         savedir=str(savedir),
                                                         run_opts={"device": str(dev)}, **kwargs)
        log.info("Empreintes vocales : %s sur %s", self.backend, dev)
        return self

    def unload(self) -> None:
        self._model = None
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def _embed_one(self, audio: np.ndarray) -> np.ndarray:
        import torch

        if self.backend == "pyannote":
            wav = torch.from_numpy(audio).float().unsqueeze(0)
            emb = self._model({"waveform": wav, "sample_rate": RATE})
            return np.asarray(emb, dtype=np.float32).reshape(-1)
        wav = torch.from_numpy(audio).float().unsqueeze(0)
        with torch.no_grad():
            emb = self._model.encode_batch(wav)
        return emb.squeeze().detach().cpu().numpy().astype(np.float32)

    def embed(self, audio: np.ndarray, window_s: float = 3.0, hop_s: float = 1.5) -> np.ndarray | None:
        """Empreinte L2-normalisée d'un extrait 16 kHz mono (moyenne de fenêtres pour les longs extraits)."""
        if audio is None or len(audio) < int(0.8 * RATE):
            return None
        self.load()
        if self.normalize:
            audio = normalize_level(audio)
        with self._lock:
            if len(audio) <= int(2 * window_s * RATE):
                return l2norm(self._embed_one(audio))
            w, h = int(window_s * RATE), int(hop_s * RATE)
            embs = []
            for s in range(0, len(audio) - w + 1, h):
                piece = audio[s:s + w]
                if np.sqrt(np.mean(piece ** 2)) < 1e-3:
                    continue  # fenêtre silencieuse
                embs.append(l2norm(self._embed_one(piece)))
            if not embs:
                return l2norm(self._embed_one(audio))
            return l2norm(np.mean(embs, axis=0))
