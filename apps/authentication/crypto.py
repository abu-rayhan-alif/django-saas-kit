"""Fernet helpers for TOTP field encryption at rest."""

from __future__ import annotations

import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

_ENC_PREFIX = "enc:"


def _fernet() -> Fernet:
    raw = get_str_key()
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def get_str_key() -> str:
    return getattr(settings, "TOTP_ENCRYPTION_KEY", None) or settings.SECRET_KEY


def encrypt_value(plaintext: str) -> str:
    if plaintext.startswith(_ENC_PREFIX):
        return plaintext
    token = _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")
    return f"{_ENC_PREFIX}{token}"


def decrypt_value(ciphertext: str) -> str:
    if not ciphertext.startswith(_ENC_PREFIX):
        return ciphertext
    blob = ciphertext[len(_ENC_PREFIX) :]
    try:
        return _fernet().decrypt(blob.encode("ascii")).decode("utf-8")
    except InvalidToken:
        return ciphertext


def encrypt_json(value: list) -> list:
    """Store encrypted JSON as a single-element list marker for JSONField compatibility."""
    payload = json.dumps(value)
    return [encrypt_value(payload)]


def decrypt_json(stored) -> list:
    if stored is None:
        return []
    if isinstance(stored, list):
        if len(stored) == 1 and isinstance(stored[0], str) and stored[0].startswith(_ENC_PREFIX):
            plain = decrypt_value(stored[0])
            return json.loads(plain)
        return stored
    if isinstance(stored, str):
        if stored.startswith(_ENC_PREFIX):
            return json.loads(decrypt_value(stored))
        return json.loads(stored)
    return list(stored)