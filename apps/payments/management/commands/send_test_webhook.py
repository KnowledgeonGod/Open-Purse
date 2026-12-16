import secrets

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse


class Command(BaseCommand):
    help = "POST an unsigned Novac-shaped test notification to the local webhook; the route verifies it with Novac."

    def add_arguments(self, parser):
        parser.add_argument("reference")

    def handle(self, *args, **options):
        if settings.NOVAC_ENV != "test":
            raise CommandError("Refusing to send a test webhook unless NOVAC_ENV=test.")
        if settings.PAYMENT_PROVIDER != "novac":
            raise CommandError("Set PAYMENT_PROVIDER=novac before sending a Novac test notification.")
        body = {
            "notify": "transaction",
            "notifyType": "successful",
            "data": {"id": secrets.token_hex(8), "transactionReference": options["reference"]},
        }
        url = f"{settings.SITE_BASE_URL}{reverse('novac_webhook')}"
        try:
            response = requests.post(url, json=body, timeout=10)
        except requests.RequestException:
            raise CommandError("Could not reach the local webhook. Start the Django server and try again.") from None
        if response.status_code >= 500:
            raise CommandError("Webhook verification is temporarily unavailable; the notification can be retried.")
        if response.status_code >= 400:
            raise CommandError("The local webhook rejected the test notification.")
        self.stdout.write(self.style.SUCCESS("Unsigned test notification accepted; payment credit still depends on Novac verification."))
