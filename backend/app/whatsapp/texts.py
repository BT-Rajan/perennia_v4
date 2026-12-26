"""On-screen and chat wording, English and Arabic."""
from __future__ import annotations

TEXTS = {
    "en": {
        "service_heading": "What would you like to book?", "service_label": "Service",
        "general": "General appointment",
        "date_heading": "Choose a day", "date_label": "Date",
        "time_heading": "Choose a time", "time_label": "Time",
        "details_heading": "Your details", "name_label": "Name", "email_label": "Email", "notes_label": "Notes",
        "confirm_heading": "Check your booking", "next": "Continue", "confirm": "Confirm booking",
        "no_dates": "No open days right now. Please try again later.",
        "no_slots": "No times left on that day. Go back and pick another date.",
        "slot_unavailable": "That time was just taken. Go back and pick another.",
        "invalid_email": "Please check your email address.",
        "missing_required_answer": "Please answer the required questions.",
        "failed": "We couldn't make this booking. Please try again.",
        "invite_body": "Book an appointment with us here.", "invite_cta": "Book appointment",
        "done": "Your appointment is booked for {date} at {time}. Code: {id}",
        "done_pending": "We received your request for {date} at {time}. We'll confirm it soon. Code: {id}",
    },
    "ar": {
        "service_heading": "ماذا تود أن تحجز؟", "service_label": "الخدمة",
        "general": "موعد عام",
        "date_heading": "اختر اليوم", "date_label": "التاريخ",
        "time_heading": "اختر الوقت", "time_label": "الوقت",
        "details_heading": "بياناتك", "name_label": "الاسم", "email_label": "البريد الإلكتروني",
        "notes_label": "ملاحظات",
        "confirm_heading": "راجع حجزك", "next": "متابعة", "confirm": "تأكيد الحجز",
        "no_dates": "لا توجد أيام متاحة حالياً. حاول لاحقاً.",
        "no_slots": "لا توجد أوقات في هذا اليوم. ارجع واختر تاريخاً آخر.",
        "slot_unavailable": "تم حجز هذا الوقت للتو. ارجع واختر وقتاً آخر.",
        "invalid_email": "يرجى التحقق من البريد الإلكتروني.",
        "missing_required_answer": "يرجى الإجابة على الأسئلة المطلوبة.",
        "failed": "تعذر إتمام الحجز. حاول مرة أخرى.",
        "invite_body": "احجز موعدك معنا من هنا.", "invite_cta": "احجز موعداً",
        "done": "تم حجز موعدك في {date} الساعة {time}. الرمز: {id}",
        "done_pending": "استلمنا طلبك ليوم {date} الساعة {time}. سنؤكده قريباً. الرمز: {id}",
    },
}


def texts(lang: str) -> dict:
    return TEXTS.get(lang, TEXTS["en"])
