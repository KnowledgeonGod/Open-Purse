"""Payment notification scheduling helpers."""

from urllib.parse import urljoin

from django.conf import settings
from django.db import transaction
from django.urls import reverse

from apps.core.email import send_notification
from apps.core.money import kobo_to_naira

from .models import Payment


def _send_payment_received(payment_id):
    try:
        payment = Payment.objects.select_related("fund", "user", "fund__admin").get(pk=payment_id)
        fund = payment.fund
        url = urljoin(f"{settings.SITE_BASE_URL.rstrip('/')}/", reverse("fund_detail", kwargs={"pk": fund.pk}).lstrip("/"))
        send_notification("payment_received", [fund.admin], {
            "event_id": payment.pk,
            "actor_id": payment.user_id,
            "fund_name": fund.name,
            "amount": f"₦{kobo_to_naira(payment.amount_kobo):,.2f}",
            "payment_member": payment.user.get_full_name() or payment.user.get_username(),
            "heading": "A fund payment was received",
            "action_text": f"{payment.user.get_full_name() or payment.user.get_username()} completed a payment.",
            "next_step": "The payment has been added to the fund balance.",
            "request_url": url,
            "button_label": "Open fund",
        })
    except Exception as exc:
        import logging

        logging.getLogger("open_purse.email").warning("email event=payment_received recipients=0 status=callback-error message=%s", type(exc).__name__)


def schedule_payment_received(payment_id):
    transaction.on_commit(lambda: _send_payment_received(payment_id), robust=True)
