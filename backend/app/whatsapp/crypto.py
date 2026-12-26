"""
Meta's Flow data-endpoint encryption and X-Hub-Signature-256 checks.

Request: an AES key encrypted with our RSA public key (OAEP, SHA-256), and
the payload under AES-GCM with the 16-byte tag appended. Response: the
same AES key with every IV bit flipped, returned as base64 text.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class DecryptionError(Exception):
    """The request can't be decrypted with our key."""


def valid_signature(app_secret: str, body: bytes, header: str) -> bool:
    if not app_secret or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header[len("sha256="):].encode())


def decrypt_request(body: dict, private_key_pem: str) -> tuple[dict, bytes, bytes]:
    try:
        key = serialization.load_pem_private_key(private_key_pem.encode(), password=None)
        aes_key = key.decrypt(
            base64.b64decode(body["encrypted_aes_key"]),
            padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
        )
        iv = base64.b64decode(body["initial_vector"])
        plain = AESGCM(aes_key).decrypt(iv, base64.b64decode(body["encrypted_flow_data"]), None)
        return json.loads(plain), aes_key, iv
    except Exception as e:  # any failure means the same thing to Meta: refresh the public key
        raise DecryptionError(str(type(e).__name__)) from e


def encrypt_response(payload: dict, aes_key: bytes, iv: bytes) -> str:
    flipped = bytes(b ^ 0xFF for b in iv)
    return base64.b64encode(AESGCM(aes_key).encrypt(flipped, json.dumps(payload).encode(), None)).decode()
