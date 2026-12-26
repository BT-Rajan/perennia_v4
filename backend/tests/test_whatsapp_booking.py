"""WhatsApp booking Flow: what Meta sends is built here the way Meta builds it."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.db import session_scope
from app.models import Appointment
from app.settings_service import set_setting
from app.whatsapp import client as wa_client
from app.whatsapp.flow_json import build_flow_json
from app.whatsapp.tokens import make_token

WA_ID = "96550000001"
PHONE_ID = "111"
APP_SECRET = "test-app-secret"

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PEM = _KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption()).decode()


def _set(values: dict) -> None:
    with session_scope() as db:
        for key, value in values.items():
            set_setting(db, key, value, actor_id=None, actor_username="test")


@pytest.fixture(autouse=True)
def _configured():
    _set({
        "whatsapp_booking.enabled": True, "whatsapp_booking.app_secret": APP_SECRET,
        "whatsapp_booking.private_key": _PEM, "whatsapp_booking.phone_number_id": PHONE_ID,
        "whatsapp_booking.access_token": "test-token", "whatsapp_booking.verify_token": "verify-me",
        "whatsapp_booking.flow_id": "222", "features.booking_enabled": True,
        "booking.workdays": [0, 1, 2, 3, 4, 5, 6], "booking.min_notice_hours": 0,
    })
    yield
    _set({"whatsapp_booking.enabled": False})


@pytest.fixture
def sent(monkeypatch) -> list:
    out: list = []
    monkeypatch.setattr(wa_client, "send", lambda db, to, message: out.append((to, message)) or True)
    return out


def _sign(body: bytes) -> dict:
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()}


def _call(client, request: dict):
    aes_key, iv = os.urandom(16), os.urandom(16)
    envelope = {
        "encrypted_flow_data": base64.b64encode(AESGCM(aes_key).encrypt(iv, json.dumps(request).encode(), None)).decode(),
        "encrypted_aes_key": base64.b64encode(_KEY.public_key().encrypt(
            aes_key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))).decode(),
        "initial_vector": base64.b64encode(iv).decode(),
    }
    body = json.dumps(envelope).encode()
    resp = client.post("/api/whatsapp/flow", content=body, headers=_sign(body))
    if resp.status_code != 200:
        return resp
    plain = AESGCM(aes_key).decrypt(bytes(b ^ 0xFF for b in iv), base64.b64decode(resp.text), None)
    return json.loads(plain)


def _step(client, token: str, data: dict) -> dict:
    return _call(client, {"version": "3.0", "action": "data_exchange", "flow_token": token, "data": data})


def _check_declared(response: dict) -> None:
    """Every field a screen declares must be in the reply that opens it."""
    screen = next(s for s in build_flow_json()["screens"] if s["id"] == response["screen"])
    missing = set(screen["data"]) - set(response["data"])
    assert not missing, (response["screen"], missing)


def test_full_booking(client, sent):
    token = make_token(WA_ID, "en")
    r = _call(client, {"version": "3.0", "action": "INIT", "flow_token": token, "data": {}})
    _check_declared(r)
    service = r["data"]["options"][0]["id"]

    r = _step(client, token, {"step": "SERVICE", "service_id": service})
    _check_declared(r)
    date = r["data"]["options"][1]["id"]
    r = _step(client, token, {"step": "DATE", "service_id": service, "date": date})
    _check_declared(r)
    time = r["data"]["options"][0]["id"]
    r = _step(client, token, {"step": "TIME", "service_id": service, "date": date, "time": time})
    _check_declared(r)

    details = {"service_id": service, "date": date, "time": time, "name": "Test Person",
               "email": "test@example.com", "notes": "", "q1": "", "q2": "", "q3": ""}
    r = _step(client, token, {"step": "DETAILS", **details})
    _check_declared(r)
    r = _step(client, token, {"step": "CONFIRM", **details})
    assert r["screen"] == "SUCCESS"
    appt_id = r["data"]["extension_message_response"]["params"]["appointment_id"]
    with session_scope() as db:
        appt = db.get(Appointment, appt_id)
        assert (appt.date, appt.time, appt.phone) == (date, time, f"+{WA_ID}")
        assert appt.status in ("confirmed", "pending")  # depends on the chosen service

    # Meta retrying the same confirm must not fail or book twice.
    again = _step(client, token, {"step": "CONFIRM", **details})
    assert again["data"]["extension_message_response"]["params"]["appointment_id"] == appt_id

    # Someone else choosing the same slot is told it has gone.
    other = _step(client, make_token("96550000002", "en"),
                  {"step": "CONFIRM", **details, "email": "other@example.com"})
    assert other["screen"] == "CONFIRM" and "taken" in other["data"]["error_message"]


def test_ping_bad_signature_wrong_key_and_expired_token(client):
    assert _call(client, {"version": "3.0", "action": "ping"}) == {"data": {"status": "active"}}
    assert client.post("/api/whatsapp/flow", content=b"{}").status_code == 432
    body = json.dumps({"encrypted_flow_data": "AA==", "encrypted_aes_key": "AA==", "initial_vector": "AA=="}).encode()
    assert client.post("/api/whatsapp/flow", content=body, headers=_sign(body)).status_code == 421
    assert _call(client, {"version": "3.0", "action": "INIT", "flow_token": "forged"}).status_code == 427


def test_disabled_is_not_found(client):
    _set({"whatsapp_booking.enabled": False})
    assert client.post("/api/whatsapp/flow", content=b"{}").status_code == 404


def test_webhook_verification(client):
    url = "/api/whatsapp/webhook?hub.mode=subscribe&hub.challenge=abc&hub.verify_token="
    assert client.get(url + "verify-me").text == "abc"
    assert client.get(url + "wrong").status_code == 403


def _incoming(client, message: dict, phone_id: str = PHONE_ID):
    body = json.dumps({"entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": phone_id}, "messages": [message]}}]}]}).encode()
    return client.post("/api/whatsapp/webhook", content=body, headers=_sign(body))


def test_keyword_sends_the_flow(client, sent):
    for word in ("Book", "حجز", "hello"):
        assert _incoming(client, {"from": WA_ID, "type": "text", "text": {"body": word}}).status_code == 200
    _incoming(client, {"from": WA_ID, "type": "text", "text": {"body": "book"}}, phone_id="999")
    assert [to for to, _ in sent] == [WA_ID, WA_ID]
    params = sent[0][1]["interactive"]["action"]["parameters"]
    assert params["flow_id"] == "222" and params["mode"] == "draft"


def test_completion_reply_is_only_for_the_booker(client, sent):
    with session_scope() as db:
        db.add(Appointment(id="PRN-WATEST01", date="2030-01-01", time="10:00", name="T",
                           email="t@example.com", phone=f"+{WA_ID}", status="confirmed"))

    def reply(sender):
        response = json.dumps({"flow_token": make_token(sender, "en"), "appointment_id": "PRN-WATEST01"})
        _incoming(client, {"from": sender, "type": "interactive",
                           "interactive": {"type": "nfm_reply", "nfm_reply": {"response_json": response}}})

    reply("96550000009")
    assert sent == []
    reply(WA_ID)
    assert "PRN-WATEST01" in sent[0][1]["text"]["body"]


def test_flow_routes_and_bindings_are_consistent():
    flow = build_flow_json()
    ids = [s["id"] for s in flow["screens"]]
    assert set(flow["routing_model"]) == set(ids)
    for screen in flow["screens"]:
        used = set(re.findall(r"\$\{data\.(\w+)\}", json.dumps(screen["layout"])))
        assert used <= set(screen["data"]), (screen["id"], used - set(screen["data"]))
