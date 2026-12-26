"""
The flow_token: signed, so the data endpoint (which is never told who is
using the Flow) can trust the phone number and language it carries.
"""
from __future__ import annotations

from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.config import settings

MAX_AGE_SECONDS = 24 * 3600


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt="whatsapp-booking-flow")


def make_token(wa_id: str, lang: str) -> str:
    return _serializer().dumps({"wa": wa_id, "lang": lang})


def read_token(token: str) -> dict | None:
    try:
        data = _serializer().loads(token or "", max_age=MAX_AGE_SECONDS)
    except BadSignature:  # includes SignatureExpired
        return None
    return data if isinstance(data, dict) and "wa" in data else None
