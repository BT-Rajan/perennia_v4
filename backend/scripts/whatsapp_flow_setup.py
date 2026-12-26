"""
Connects the booking Flow to Meta. Run on the server, from backend/, after
saving the settings under Admin > Settings > WhatsApp booking:

    python scripts/whatsapp_flow_setup.py keys      # make a key pair and register the public key
    python scripts/whatsapp_flow_setup.py flow      # create the draft Flow and upload its screens
    python scripts/whatsapp_flow_setup.py webhook   # send this account's messages to this site
    python scripts/whatsapp_flow_setup.py publish   # publish the Flow (cannot be edited afterwards)

The access token is read from the settings and never printed. Restart the
app afterwards: settings are cached per process.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402

from app.db import session_scope  # noqa: E402
from app.settings_service import get_setting, set_setting  # noqa: E402
from app.whatsapp.client import GRAPH  # noqa: E402
from app.whatsapp.flow_json import build_flow_json  # noqa: E402


def _need(db, name: str) -> str:
    value = get_setting(db, f"whatsapp_booking.{name}")
    if not value:
        sys.exit(f"Set 'whatsapp_booking.{name}' in the admin settings first.")
    return value


def _save(db, name: str, value: str) -> None:
    set_setting(db, f"whatsapp_booking.{name}", value, actor_id=None, actor_username="server-console")


def _call(db, method: str, path: str, **kwargs) -> dict:
    token = _need(db, "access_token")
    resp = httpx.request(method, f"{GRAPH}/{path}", headers={"Authorization": f"Bearer {token}"},
                         timeout=30.0, **kwargs)
    if resp.status_code >= 400:
        sys.exit(f"Meta returned {resp.status_code}: {resp.text}")
    return resp.json()


def keys(db, args) -> None:
    phone_number_id = _need(db, "phone_number_id")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    _call(db, "POST", f"{phone_number_id}/whatsapp_business_encryption", data={"business_public_key": public})
    _save(db, "private_key", key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode())
    print("Public key registered; private key saved (encrypted).")


def flow(db, args) -> None:
    waba_id = _need(db, "waba_id")
    flow_id = get_setting(db, "whatsapp_booking.flow_id")
    endpoint = f"{args.base_url.rstrip('/')}/api/whatsapp/flow"
    if not flow_id:
        flow_id = _call(db, "POST", f"{waba_id}/flows", json={
            "name": "Appointment booking", "categories": ["APPOINTMENT_BOOKING"], "endpoint_uri": endpoint,
        })["id"]
        _save(db, "flow_id", flow_id)
    result = _call(db, "POST", f"{flow_id}/assets",
                   data={"name": "flow.json", "asset_type": "FLOW_JSON"},
                   files={"file": ("flow.json", json.dumps(build_flow_json()), "application/json")})
    print(f"Flow {flow_id} uploaded.")
    if result.get("validation_errors"):
        print(json.dumps(result["validation_errors"], indent=2))


def webhook(db, args) -> None:
    # A per-account override: the Meta app's own callback URL, shared by
    # every business the app serves, is left alone.
    _call(db, "POST", f"{_need(db, 'waba_id')}/subscribed_apps", json={
        "override_callback_uri": f"{args.base_url.rstrip('/')}/api/whatsapp/webhook",
        "verify_token": _need(db, "verify_token"),
    })
    print("Webhook set for this WhatsApp account.")


def publish(db, args) -> None:
    _call(db, "POST", f"{_need(db, 'flow_id')}/publish")
    _save(db, "draft_mode", False)
    print("Flow published; draft mode switched off.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["keys", "flow", "webhook", "publish"])
    parser.add_argument("--base-url", default="https://www.perennia.org", help="public address of this site")
    args = parser.parse_args()
    with session_scope() as db:
        {"keys": keys, "flow": flow, "webhook": webhook, "publish": publish}[args.command](db, args)


if __name__ == "__main__":
    main()
