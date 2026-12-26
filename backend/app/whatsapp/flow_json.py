"""
The booking Flow's screen definition, uploaded to Meta by
backend/scripts/whatsapp_flow_setup.py.

One Flow serves both languages: every label is a `${data.*}` binding that
the endpoint (flow_service.py) fills in. Only the screen titles are fixed.
"""
from __future__ import annotations

MAX_QUESTIONS = 3


def _schema(value) -> dict:
    if isinstance(value, bool):
        return {"type": "boolean", "__example__": value}
    if isinstance(value, list):
        return {
            "type": "array",
            "items": {"type": "object", "properties": {"id": {"type": "string"}, "title": {"type": "string"}}},
            "__example__": value,
        }
    return {"type": "string", "__example__": value}


def _data(*names: str, **examples) -> dict:
    out = {n: _schema("text") for n in names}
    out.update({k: _schema(v) for k, v in examples.items()})
    return out


def _footer(label: str, payload: dict) -> dict:
    return {"type": "Footer", "label": label, "on-click-action": {"name": "data_exchange", "payload": payload}}


def _screen(screen_id: str, title: str, data: dict, children: list, **extra) -> dict:
    return {
        "id": screen_id,
        "title": title,
        "data": data,
        "layout": {"type": "SingleColumnLayout", "children": [{"type": "Form", "name": "form", "children": children}]},
        **extra,
    }


def _choice_screen(screen_id: str, title: str, field: str, carried: tuple[str, ...]) -> dict:
    payload = {"step": screen_id, field: "${form.%s}" % field}
    payload.update({c: "${data.%s}" % c for c in carried})
    return _screen(
        screen_id, title,
        _data("heading", "label", "next", *carried, options=[{"id": "a", "title": "A"}]),
        [
            {"type": "TextSubheading", "text": "${data.heading}"},
            {"type": "Dropdown", "name": field, "label": "${data.label}", "required": True,
             "data-source": "${data.options}"},
            _footer("${data.next}", payload),
        ],
    )


def _details_screen() -> dict:
    carried = ("service_id", "date", "time")
    questions = [f"q{i}" for i in range(1, MAX_QUESTIONS + 1)]
    examples: dict = {}
    children: list = [
        {"type": "TextSubheading", "text": "${data.heading}"},
        {"type": "TextInput", "name": "name", "label": "${data.name_label}", "input-type": "text", "required": True},
        {"type": "TextInput", "name": "email", "label": "${data.email_label}", "input-type": "email",
         "required": True},
    ]
    for q in questions:
        examples.update({f"{q}_label": "Question", f"{q}_visible": False, f"{q}_required": False})
        children.append({
            "type": "TextInput", "name": q, "label": "${data.%s_label}" % q, "input-type": "text",
            "visible": "${data.%s_visible}" % q, "required": "${data.%s_required}" % q,
        })
    children.append({"type": "TextArea", "name": "notes", "label": "${data.notes_label}", "required": False})
    payload = {"step": "DETAILS", "name": "${form.name}", "email": "${form.email}", "notes": "${form.notes}"}
    payload.update({q: "${form.%s}" % q for q in questions})
    payload.update({c: "${data.%s}" % c for c in carried})
    children.append(_footer("${data.next}", payload))
    return _screen(
        "DETAILS", "Details | البيانات",
        _data("heading", "name_label", "email_label", "notes_label", "next", *carried, **examples),
        children,
    )


def _confirm_screen() -> dict:
    carried = ("service_id", "date", "time", "name", "email", "notes",
               *(f"q{i}" for i in range(1, MAX_QUESTIONS + 1)))
    payload = {"step": "CONFIRM"}
    payload.update({c: "${data.%s}" % c for c in carried})
    return _screen(
        "CONFIRM", "Confirm | التأكيد",
        _data("heading", "summary", "confirm", *carried),
        [
            {"type": "TextSubheading", "text": "${data.heading}"},
            {"type": "TextBody", "text": "${data.summary}"},
            _footer("${data.confirm}", payload),
        ],
        terminal=True,
        success=True,
    )


def build_flow_json() -> dict:
    return {
        "version": "7.0",
        "data_api_version": "3.0",
        "routing_model": {
            "SERVICE": ["DATE"], "DATE": ["TIME"], "TIME": ["DETAILS"], "DETAILS": ["CONFIRM"], "CONFIRM": [],
        },
        "screens": [
            _choice_screen("SERVICE", "Book | حجز", "service_id", ()),
            _choice_screen("DATE", "Date | التاريخ", "date", ("service_id",)),
            _choice_screen("TIME", "Time | الوقت", "time", ("service_id", "date")),
            _details_screen(),
            _confirm_screen(),
        ],
    }
