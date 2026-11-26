"""Jeton Hugging Face (pour pyannote) : stocké HORS du dépôt.

Ordre de recherche : variable d'environnement HF_TOKEN, puis Gestionnaire
d'identifiants Windows (via keyring, service « RPMeetingAssistant »).
Le jeton ne sert qu'au téléchargement initial des modèles ; en fonctionnement
normal l'outil tourne hors ligne (HF_HUB_OFFLINE=1).
"""

from __future__ import annotations

import os

SERVICE = "RPMeetingAssistant"
USER = "huggingface"


def get_hf_token() -> str | None:
    tok = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if tok:
        return tok.strip()
    try:
        import keyring

        tok = keyring.get_password(SERVICE, USER)
        return tok.strip() if tok else None
    except Exception:
        return None


def set_hf_token(token: str) -> None:
    import keyring

    keyring.set_password(SERVICE, USER, token.strip())


def delete_hf_token() -> None:
    try:
        import keyring

        keyring.delete_password(SERVICE, USER)
    except Exception:
        pass
