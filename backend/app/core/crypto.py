"""Encryption of personal identifiers at rest (PLAN.md §2.2: ``*_enc`` columns).

AES-256-GCM with a random 96-bit nonce. The key is SHA-256 of FIELD_ENCRYPTION_KEY, so any
long random string works as configuration. Each value is bound to its column through the
associated data (``purpose``), so a ciphertext copied into another column fails to decrypt.

Stored format: ``v1:<urlsafe base64 of nonce + ciphertext>``. The version prefix leaves room
for key rotation (decrypt with the old key, write ``v2`` with the new one).
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

_PREFIX = "v1:"
_NONCE_BYTES = 12


class DecryptionError(Exception):
    """The value was not produced by this key for this purpose."""


def _cipher(key: str | None = None) -> AESGCM:
    material = key if key is not None else get_settings().field_encryption_key.get_secret_value()
    return AESGCM(hashlib.sha256(material.encode()).digest())


def encrypt(plaintext: str, *, purpose: str, key: str | None = None) -> str:
    nonce = os.urandom(_NONCE_BYTES)
    sealed = _cipher(key).encrypt(nonce, plaintext.encode(), purpose.encode())
    return _PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode()


def decrypt(token: str, *, purpose: str, key: str | None = None) -> str:
    if not token.startswith(_PREFIX):
        msg = "unknown ciphertext format"
        raise DecryptionError(msg)
    try:
        raw = base64.urlsafe_b64decode(token[len(_PREFIX) :])
        nonce, sealed = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
        return _cipher(key).decrypt(nonce, sealed, purpose.encode()).decode()
    except (InvalidTag, ValueError) as exc:
        raise DecryptionError(str(exc) or "decryption failed") from exc
