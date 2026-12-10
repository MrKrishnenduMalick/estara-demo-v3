"""Encryption at rest for secrets entered in the dashboard (Fernet: AES-128-CBC + HMAC)."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.settings import get_settings


class SecretError(RuntimeError):
    pass


def _fernet() -> Fernet:
    s = get_settings()
    material = (
        s.secrets_encryption_key.get_secret_value()
        if s.secrets_encryption_key
        else "estara-secretbox:" + s.session_secret.get_secret_value()
    )
    key = base64.urlsafe_b64encode(hashlib.sha256(material.encode()).digest())
    return Fernet(key)


def seal(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def open_(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise SecretError(
            "A saved secret can no longer be read (the encryption key changed). "
            "Enter it again on the Vapi integration page."
        ) from None


def hint(value: str) -> str:
    """What the dashboard may show: the last four characters."""
    return "…" + value[-4:] if len(value) >= 8 else "…"
