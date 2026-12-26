"""
Turns a decrypted Flow request into the next screen. All availability and
booking rules come from booking_service, the same as the website.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import booking_service, services_service
from app.models import Appointment, Service
from app.settings_service import get_setting
from app.whatsapp.flow_json import MAX_QUESTIONS
from app.whatsapp.texts import texts
from app.whatsapp.tokens import read_token

GENERAL = "general"  # the SERVICE choice when no services are set up


class FlowExpired(Exception):
    """The flow_token is missing, forged or too old."""


def _screen(screen: str, data: dict, error: str | None = None) -> dict:
    if error:
        data = {**data, "error_message": error}
    return {"screen": screen, "data": data}


def _bookable_services(db: Session) -> list[Service]:
    """Services with more required questions than the Flow has fields
    can only be booked on the website."""
    return [s for s in services_service.list_services(db, active_only=True)
            if sum(1 for q in s.questions if q.required) <= MAX_QUESTIONS]


def _questions(db: Session, service_id: str) -> list:
    svc = db.get(Service, service_id) if service_id != GENERAL else None
    if svc is None:
        return []
    return sorted(svc.questions, key=lambda q: not q.required)[:MAX_QUESTIONS]


def _real_id(service_id: str) -> str | None:
    return None if service_id == GENERAL else service_id


def _service_screen(db: Session, t: dict, error: str | None = None) -> dict:
    options = [{"id": s.id, "title": s.name[:30]} for s in _bookable_services(db)]
    return _screen("SERVICE", {
        "heading": t["service_heading"], "label": t["service_label"], "next": t["next"],
        "options": options or [{"id": GENERAL, "title": t["general"]}],
    }, error)


def _open_dates(db: Session, service_id: str) -> list[dict]:
    """Days the business is open. Exact free times are checked on the next
    screen, so this doesn't call Google Calendar once per day."""
    cfg = booking_service._booking_config(db)
    today = booking_service._now(cfg).date()
    out = []
    for offset in range(cfg["max_days_ahead"] + 1):
        day = today + dt.timedelta(days=offset)
        if offset == 0 and not booking_service.available_slots(db, day.isoformat(), service_id=_real_id(service_id)):
            continue
        if booking_service._day_ranges(db, cfg, day, _real_id(service_id)):
            out.append({"id": day.isoformat(), "title": day.strftime("%a %d/%m/%Y")})
    return out[:200]


def _date_screen(db: Session, t: dict, service_id: str) -> dict:
    dates = _open_dates(db, service_id)
    if not dates:
        return _service_screen(db, t, t["no_dates"])
    return _screen("DATE", {
        "heading": t["date_heading"], "label": t["date_label"], "next": t["next"],
        "options": dates, "service_id": service_id,
    })


def _time_screen(db: Session, t: dict, service_id: str, date: str) -> dict:
    slots = booking_service.available_slots(db, date, service_id=_real_id(service_id))
    if not slots:
        retry = _date_screen(db, t, service_id)
        retry["data"]["error_message"] = t["no_slots"]
        return retry
    return _screen("TIME", {
        "heading": t["time_heading"], "label": t["time_label"], "next": t["next"],
        "options": [{"id": s, "title": s} for s in slots], "service_id": service_id, "date": date,
    })


def _details_screen(db: Session, t: dict, service_id: str, date: str, time: str) -> dict:
    data = {
        "heading": t["details_heading"], "name_label": t["name_label"], "email_label": t["email_label"],
        "notes_label": t["notes_label"], "next": t["next"],
        "service_id": service_id, "date": date, "time": time,
    }
    questions = _questions(db, service_id)
    for i in range(MAX_QUESTIONS):
        q = questions[i] if i < len(questions) else None
        data[f"q{i + 1}_label"] = q.label[:20] if q else "-"
        data[f"q{i + 1}_visible"] = q is not None
        data[f"q{i + 1}_required"] = bool(q and q.required)
    return _screen("DETAILS", data)


def _confirm_screen(db: Session, t: dict, p: dict) -> dict:
    svc = db.get(Service, p["service_id"]) if p["service_id"] != GENERAL else None
    lines = [svc.name if svc else t["general"], f"{p['date']}  {p['time']}", p["name"], p["email"]]
    lines += [f"{q.label}: {p[f'q{i + 1}']}" for i, q in enumerate(_questions(db, p["service_id"])) if p[f"q{i + 1}"]]
    if p["notes"]:
        lines.append(p["notes"])
    carried = ("service_id", "date", "time", "name", "email", "notes",
               *(f"q{i}" for i in range(1, MAX_QUESTIONS + 1)))
    return _screen("CONFIRM", {
        "heading": t["confirm_heading"], "confirm": t["confirm"], "summary": "\n".join(lines),
        **{k: p[k] for k in carried},
    })


def _book(db: Session, t: dict, lang: str, wa_id: str, token: str, p: dict) -> tuple[dict, dict | None]:
    """Returns (response, newly created appointment or None)."""
    phone = f"+{wa_id}"
    # Meta retries a slow request; don't report our own booking as "taken".
    existing = db.scalars(select(Appointment).where(
        Appointment.date == p["date"], Appointment.time == p["time"], Appointment.phone == phone,
        Appointment.email == p["email"].strip(), Appointment.status.in_(("confirmed", "pending")),
    )).first()
    if existing is not None:
        return _success(token, existing.id), None

    answers = [{"question_id": q.id, "answer": p[f"q{i + 1}"]}
               for i, q in enumerate(_questions(db, p["service_id"]))]
    svc = db.get(Service, p["service_id"]) if p["service_id"] != GENERAL else None
    db.rollback()  # the booking lock must be the transaction's first statement
    result = booking_service.create_appointment(
        db, date_str=p["date"], time_str=p["time"], name=p["name"][:120], email=p["email"][:254],
        phone=phone, service=(svc.name if svc else "")[:200], notes=p["notes"][:1000], lang=lang,
        service_id=_real_id(p["service_id"]), answers=answers,
    )
    if not result["ok"]:
        db.rollback()
        screen = _confirm_screen(db, t, p)
        screen["data"]["error_message"] = t.get(result["error"], t["failed"])
        return screen, None
    db.commit()
    return _success(token, result["id"]), result["appointment"]


def _success(token: str, appointment_id: str) -> dict:
    return {"screen": "SUCCESS", "data": {"extension_message_response": {"params": {
        "flow_token": token, "appointment_id": appointment_id,
    }}}}


def handle(db: Session, request: dict) -> tuple[dict, dict | None]:
    """Returns (response payload, newly created appointment or None)."""
    action = request.get("action")
    if action == "ping":
        return {"data": {"status": "active"}}, None
    data = request.get("data") or {}
    if "error" in data:
        return {"data": {"acknowledged": True}}, None

    token = request.get("flow_token") or ""
    who = read_token(token)
    if who is None or not get_setting(db, "features.booking_enabled"):
        raise FlowExpired()
    lang = who.get("lang", "en")
    t = texts(lang)

    step = data.get("step")
    if action == "INIT" or not step:
        return _service_screen(db, t), None

    p = {k: str(data.get(k) or "").strip() for k in
         ("service_id", "date", "time", "name", "email", "notes",
          *(f"q{i}" for i in range(1, MAX_QUESTIONS + 1)))}
    try:
        if step == "SERVICE":
            return _date_screen(db, t, p["service_id"]), None
        if step == "DATE":
            return _time_screen(db, t, p["service_id"], p["date"]), None
        if step == "TIME":
            return _details_screen(db, t, p["service_id"], p["date"], p["time"]), None
        if step == "DETAILS":
            return _confirm_screen(db, t, p), None
        if step == "CONFIRM":
            return _book(db, t, lang, who["wa"], token, p)
    except booking_service.InvalidServiceError:
        return _service_screen(db, t, t["failed"]), None
    except ValueError:  # malformed date
        return _service_screen(db, t, t["failed"]), None
    return _service_screen(db, t), None
