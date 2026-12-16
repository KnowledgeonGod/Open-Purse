from types import SimpleNamespace
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.email import send_notification


class Command(BaseCommand):
    help = "Send one clearly labelled Open Purse test email."

    def add_arguments(self, parser):
        parser.add_argument("addresses", nargs="+")

    def handle(self, *args, **options):
        addresses = options["addresses"]
        if len(addresses) != 1:
            raise CommandError("Provide exactly one recipient email address.")
        recipient = SimpleNamespace(email=addresses[0], username="", pk=addresses[0])
        ok = send_notification("test", [recipient], {
            "event_id": str(uuid.uuid4()),
            "fund_name": "Open Purse test",
            "heading": "TEST EMAIL — Open Purse",
            "action_text": "This is a test email requested from the command line.",
            "next_step": "If you received this message, Brevo delivery is working.",
            "request_url": settings.SITE_BASE_URL.rstrip("/") + "/",
            "button_label": "Open Open Purse",
        })
        self.stdout.write("Email sent." if ok else "Email failed or was skipped.")
