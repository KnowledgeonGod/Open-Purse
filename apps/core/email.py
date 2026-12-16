"""Best-effort transactional email notifications through Brevo."""

import logging
import re
import sys
import uuid

import requests
from django.conf import settings
from django.core.cache import cache
from django.core.validators import validate_email
from django.template.loader import render_to_string


logger = logging.getLogger("open_purse.email")
BREVO_ENDPOINT = "https://api.brevo.com/v3/smtp/email"
DEDUPLICATION_SECONDS = 7 * 24 * 60 * 60


def _safe_message(response, api_key):
    """Extract a short diagnostic without assuming Brevo's error schema."""
    message = ""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            candidate = payload.get("message")
            if isinstance(candidate, str):
                message = candidate
    except Exception:
        pass
    if not message:
        try:
            message = response.text
        except Exception:
            message = ""
    message = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email]", message)
    if api_key:
        message = message.replace(api_key, "[redacted]")
    return " ".join(message.split())[:240]


def _subject(event, context):
    fund_name = context.get("fund_name", "Open Purse")
    amount = context.get("amount", "")
    subjects = {
        "request_filed": f"{fund_name} needs your vote: {amount} withdrawal",
        "vote_cast": f"A member voted on a request for {fund_name}",
        "request_approved": f"A request for {fund_name} was approved",
        "payout_released": f"Payout update for {fund_name}",
        "payout_failed": f"Payout failed for {fund_name}",
        "request_rejected": f"A request for {fund_name} was rejected",
        "payment_received": f"A payment was received for {fund_name}",
        "test": "Open Purse test email",
    }
    return subjects.get(event, f"Open Purse update: {fund_name}")


def _render(event, context):
    context = dict(context)
    context["event"] = event
    context["fund_name"] = str(context.get("fund_name", "Open Purse"))
    context["amount"] = str(context.get("amount", ""))
    context["reason"] = str(context.get("reason", ""))
    context["next_step"] = str(context.get("next_step", ""))
    context["request_url"] = str(context.get("request_url", settings.SITE_BASE_URL.rstrip("/") + "/"))
    context["button_label"] = str(context.get("button_label", "Open Open Purse"))
    context["sender_name"] = settings.MAIL_FROM_NAME
    subject = _subject(event, context)
    return subject, render_to_string("emails/notification.email", context), render_to_string("emails/notification.txt", context)


def _is_demo_account(user):
    username = (getattr(user, "username", "") or "").lower()
    email = (getattr(user, "email", "") or "").lower()
    return username == "demo-organizer" or username.startswith("demo-member-") or email.endswith("@example.invalid")


def send_notification(event, recipients, context):
    """Send one deduplicated notification per recipient; never raises to callers."""
    try:
        recipient_list = list(recipients)
        actor_id = context.get("actor_id")
        # Event IDs distinguish repeated events on a request while remaining stable
        # across retries of the same committed action.
        event_id = str(context.get("event_id") or uuid.uuid4())
        sender = (settings.MAIL_FROM or "").strip()
        api_key = (settings.BREVO_API_KEY or "").strip()
        subject, html_body, text_body = _render(event, context)
        sent = True
        sent_count = 0
        for user in recipient_list:
            email = (getattr(user, "email", "") or "").strip()
            user_id = getattr(user, "pk", email.lower())
            if not email or _is_demo_account(user) or (actor_id is not None and str(user_id) == str(actor_id)):
                continue
            try:
                validate_email(email)
            except Exception:
                continue
            cache_key = f"open-purse:email:{event}:{event_id}:{user_id}"
            try:
                reserved = cache.add(cache_key, "sending", timeout=DEDUPLICATION_SECONDS)
            except Exception:
                logger.warning("email event=%s recipients=%s status=deduplication-unavailable message=not-sent", event, len(recipient_list))
                return False
            if not reserved:
                continue
            if not api_key:
                print(
                    f"\n[Open Purse console email]\nTo: {email}\nSubject: {subject}\n\n{text_body}\n",
                    file=sys.stdout,
                )
                sent_count += 1
                continue
            if not sender:
                logger.warning("email event=%s recipients=%s status=configuration-error message=MAIL_FROM-missing", event, len(recipient_list))
                sent = False
                continue
            try:
                validate_email(sender)
                response = requests.post(
                    BREVO_ENDPOINT,
                    headers={"accept": "application/json", "api-key": api_key, "content-type": "application/json"},
                    json={
                        "sender": {"email": sender, "name": settings.MAIL_FROM_NAME},
                        "to": [{"email": email}],
                        "subject": subject,
                        "htmlContent": html_body,
                        "textContent": text_body,
                    },
                    timeout=5,
                )
                if not 200 <= response.status_code < 300:
                    logger.warning("email event=%s recipients=%s status=%s message=%s", event, len(recipient_list), response.status_code, _safe_message(response, api_key))
                    sent = False
                    continue
                sent_count += 1
            except Exception as exc:
                logger.warning("email event=%s recipients=%s status=%s message=%s", event, len(recipient_list), "timeout" if isinstance(exc, requests.Timeout) else "delivery-error", type(exc).__name__)
                sent = False
        logger.info("email event=%s recipients=%s status=%s message=%s", event, len(recipient_list), "sent" if sent else "partial-or-failed", f"delivered={sent_count}")
        return sent
    except Exception as exc:
        try:
            logger.warning("email event=%s recipients=%s status=render-error message=%s", event, len(recipients) if recipients is not None else 0, type(exc).__name__)
        except Exception:
            pass
        return False

