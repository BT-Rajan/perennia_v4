"""
Meta calls these: the webhook (incoming messages) and the Flow's encrypted
data endpoint. Both require a valid X-Hub-Signature-256.
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app import calendar_sync_service, notification_service, webhook_service
from app.db import get_db, session_scope
from app.models import Appointment
from app.settings_service import get_setting
from app.whatsapp import client, crypto, flow_service
from app.whatsapp.texts import texts
from app.whatsapp.tokens import make_token, read_token

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])
logger = logging.getLogger("perennia")

KEYWORDS = {"book": "en", "booking": "en", "حجز": "ar", "احجز": "ar"}


async def _signed_body(request: Request, db: Session, bad_status: int) -> bytes:
    if not get_setting(db, "whatsapp_booking.enabled"):
        raise HTTPException(404, "Not found")
    body = await request.body()
    secret = get_setting(db, "whatsapp_booking.app_secret")
    if not crypto.valid_signature(secret, body, request.headers.get("x-hub-signature-256", "")):
        raise HTTPException(bad_status, "Bad signature")
    return body


@router.get("/webhook")
def verify_webhook(request: Request, db: Session = Depends(get_db)):
    q = request.query_params
    expected = get_setting(db, "whatsapp_booking.verify_token")
    if q.get("hub.mode") == "subscribe" and expected and q.get("hub.verify_token") == expected:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403, "Verification failed")


def _handle_message(db: Session, message: dict) -> None:
    wa_id = str(message.get("from") or "")
    if not wa_id.isdigit():
        return
    if message.get("type") == "text":
        lang = KEYWORDS.get((message.get("text") or {}).get("body", "").strip().lower())
        flow_id = get_setting(db, "whatsapp_booking.flow_id")
        if lang is None or not flow_id or not get_setting(db, "features.booking_enabled"):
            return
        t = texts(lang)
        client.send(db, wa_id, client.flow_invite(
            flow_id=flow_id, flow_token=make_token(wa_id, lang), body=t["invite_body"], cta=t["invite_cta"],
            draft=get_setting(db, "whatsapp_booking.draft_mode"),
        ))
        return

    reply = (message.get("interactive") or {}).get("nfm_reply")
    if not reply:
        return
    params = json.loads(reply.get("response_json") or "{}")
    who = read_token(params.get("flow_token", ""))
    appt = db.get(Appointment, str(params.get("appointment_id") or "")) if who else None
    if appt is None or who["wa"] != wa_id or appt.phone != f"+{wa_id}":
        return
    # With site WhatsApp notifications on, the booking already sent one.
    if get_setting(db, "notifications.whatsapp_enabled"):
        return
    key = "done_pending" if appt.status == "pending" else "done"
    client.send(db, wa_id, client.text_message(
        texts(who.get("lang", "en"))[key].format(date=appt.date, time=appt.time, id=appt.id)))


def _handle_events(payload: dict) -> None:
    with session_scope() as db:
        ours = get_setting(db, "whatsapp_booking.phone_number_id")
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value") or {}
                if (value.get("metadata") or {}).get("phone_number_id") != ours:
                    continue
                for message in value.get("messages", []):
                    try:
                        _handle_message(db, message)
                    except Exception:
                        logger.exception("WhatsApp booking: could not handle a message")


@router.post("/webhook")
async def receive_webhook(request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    body = await _signed_body(request, db, 401)
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    background.add_task(_handle_events, payload)  # answer Meta first
    return {"ok": True}


def _after_booking(appt: dict) -> None:
    """The same side effects as a website booking, run after the reply so
    slow email can't make the Flow time out."""
    with session_scope() as db:
        if appt["status"] == "pending":
            notification_service.notify_booking_requested(db, appt)
            webhook_service.dispatch_event(db, "booking.requested", appt)
        else:
            notification_service.notify_booking_confirmed(db, appt)
            webhook_service.dispatch_event(db, "booking.confirmed", appt)
            calendar_sync_service.create_event_for_appointment(db, appt["id"])


def _exchange(db: Session, envelope: dict, background: BackgroundTasks) -> Response:
    try:
        payload, aes_key, iv = crypto.decrypt_request(envelope, get_setting(db, "whatsapp_booking.private_key"))
    except crypto.DecryptionError as e:
        logger.warning("WhatsApp Flow: could not decrypt request (%s)", e)
        return Response(status_code=421)
    try:
        response, created = flow_service.handle(db, payload)
    except flow_service.FlowExpired:
        return Response(status_code=427, content=crypto.encrypt_response(
            {"error_msg": "This booking form has expired. Send BOOK to start again."}, aes_key, iv),
            media_type="text/plain")
    db.commit()  # calendar sync may have cached a refreshed Google token
    if created:
        background.add_task(_after_booking, created)
    return PlainTextResponse(crypto.encrypt_response(response, aes_key, iv))


@router.post("/flow")
async def flow_endpoint(request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    body = await _signed_body(request, db, 432)
    try:
        envelope = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    return await run_in_threadpool(_exchange, db, envelope, background)
