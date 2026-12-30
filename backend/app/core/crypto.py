"""Encryption at rest (envelope encryption, AES-256-GCM).

* The deployment master key (``DATA_ENCRYPTION_KEY``, the key-encryption key) never touches data directly. It
  wraps one random data key per workspace (``tenants.data_key_enc``) and encrypts platform secrets such as MFA
  seeds.
* Workspace files (uploaded documents) are encrypted with that workspace's data key. Purging a workspace deletes
  its wrapped key, which makes any remaining copy of its files unreadable (crypto-shredding).
* Key rotation: put the new key in ``DATA_ENCRYPTION_KEY`` and the previous one in ``DATA_ENCRYPTION_OLD_KEYS``.
  Data keys wrapped with an old key are re-wrapped with the new one the next time they are used.
* Keep the master key outside the backups. Without it, encrypted files and MFA seeds cannot be recovered.

What is *not* encrypted by the application: database rows (repository, conversations, extracted document text
used for search). Protect those with encrypted disks/volumes (LUKS, cloud-provider volume encryption), as the
README describes.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .config import get_settings

log = logging.getLogger("ea.crypto")
MAGIC = b"EAENC1"  # prefix of every encrypted blob
_warned = False


class CryptoError(RuntimeError):
    pass


def _decode_key(value: str) -> bytes:
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except Exception as exc:
        raise CryptoError("DATA_ENCRYPTION_KEY must be base64") from exc
    if len(raw) != 32:
        raise CryptoError("DATA_ENCRYPTION_KEY must decode to 32 bytes (generate: openssl rand -base64 32)")
    return raw


def _keys() -> list[bytes]:
    """Current master key first, then old keys (decrypt only)."""
    global _warned
    s = get_settings()
    if s.data_encryption_key:
        keys = [_decode_key(s.data_encryption_key)]
    else:  # development/test only; production refuses to start without a key (see config)
        if not _warned:
            log.warning("DATA_ENCRYPTION_KEY not set: deriving a development key from SECRET_KEY")
            _warned = True
        keys = [HKDF(algorithm=SHA256(), length=32, salt=b"ea-dev-kek", info=b"kek").derive(s.secret_key.encode())]
    keys += [_decode_key(k) for k in s.data_encryption_old_keys]
    return keys


def _key_id(key: bytes) -> bytes:
    return hashlib.sha256(b"ea-key-id" + key).digest()[:4]


def _seal(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(12)
    return MAGIC + _key_id(key) + nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def _open(keys: list[bytes], blob: bytes, aad: bytes) -> tuple[bytes, int]:
    if not blob.startswith(MAGIC):
        raise CryptoError("Not an encrypted blob")
    kid, nonce, ct = blob[6:10], blob[10:22], blob[22:]
    for i, key in enumerate(keys):
        if _key_id(key) == kid:
            try:
                return AESGCM(key).decrypt(nonce, ct, aad), i
            except Exception as exc:
                raise CryptoError("Decryption failed (wrong key or tampered data)") from exc
    raise CryptoError("No configured key can decrypt this data (was DATA_ENCRYPTION_KEY changed without "
                      "keeping the previous one in DATA_ENCRYPTION_OLD_KEYS?)")


# ----------------------------------------------------------------------- platform secrets (master key)

def encrypt_secret(value: str, purpose: str) -> str:
    return base64.b64encode(_seal(_keys()[0], value.encode(), purpose.encode())).decode()


def decrypt_secret(token: str, purpose: str) -> str:
    plaintext, _ = _open(_keys(), base64.b64decode(token), purpose.encode())
    return plaintext.decode()


# ----------------------------------------------------------------------- workspace data keys

def tenant_key(db, tenant) -> bytes:
    """The workspace's data key: created on first use, re-wrapped if it was wrapped with an old master key."""
    aad = f"tenant-key:{tenant.id}".encode()
    keys = _keys()
    if not tenant.data_key_enc and tenant in db and db.get_bind().dialect.name == "postgresql":
        # Two first uploads at once must not each create a key (one file would become unreadable).
        db.refresh(tenant, with_for_update=True)
    if not tenant.data_key_enc:
        dek = os.urandom(32)
        tenant.data_key_enc = base64.b64encode(_seal(keys[0], dek, aad)).decode()
        db.flush()
        return dek
    dek, used = _open(keys, base64.b64decode(tenant.data_key_enc), aad)
    if used != 0:
        tenant.data_key_enc = base64.b64encode(_seal(keys[0], dek, aad)).decode()
        db.flush()
    return dek


def encrypt_file_bytes(db, tenant, data: bytes, name: str) -> bytes:
    return _seal(tenant_key(db, tenant), data, f"file:{tenant.id}:{name}".encode())


def decrypt_file_bytes(db, tenant, blob: bytes, name: str) -> bytes:
    """Files stored before encryption existed are returned unchanged."""
    if not blob.startswith(MAGIC):
        return blob
    plaintext, _ = _open([tenant_key(db, tenant)], blob, f"file:{tenant.id}:{name}".encode())
    return plaintext


def generate_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()
