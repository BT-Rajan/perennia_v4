"""Outbound calls for the booking Flow (Meta Cloud API)."""
from __future__ import annotations

import logging

import httpx
from sqlalchemy.orm import Session

from app.settings_service import get_setting

GRAPH = "https://graph.facebook.com/v23.0"
logger = logging.getLogger("perennia")


def send(db: Session, to: str, message: dict) -> bool:
    phone_number_id = get_setting(db, "whatsapp_booking.phone_number_id")
    token = get_setting(db, "whatsapp_booking.access_token")
    if not phone_number_id or not token:
        logger.warning("WhatsApp booking: phone number ID or access token not set")
        return False
    try:
        resp = httpx.post(
            f"{GRAPH}/{phone_number_id}/messages",
            headers={"Authorization": f"Bearer {token}"},
            json={"messaging_product": "whatsapp", "to": to, **message},
            timeout=15.0,
        )
        resp.raise_for_status()
        return True
    except httpx.HTTPError as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        logger.warning("WhatsApp booking: send failed (%s %s)", type(e).__name__, status)
        return False


def text_message(body: str) -> dict:
    return {"type": "text", "text": {"body": body}}


def flow_invite(*, flow_id: str, flow_token: str, body: str, cta: str, draft: bool) -> dict:
    parameters = {
        "flow_message_version": "3", "flow_id": flow_id, "flow_token": flow_token,
        "flow_cta": cta, "flow_action": "data_exchange",
    }
    if draft:
        parameters["mode"] = "draft"
    return {"type": "interactive", "interactive": {
        "type": "flow", "body": {"text": body}, "action": {"name": "flow", "parameters": parameters},
    }}
