from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.events import get_event_recorder
from apps.payments.models import Payment
from apps.payments.providers.novac import NovacProviderError
from apps.payments.services import verify_and_confirm_payment


class Command(BaseCommand):
    help = "Ask Novac to verify every locally pending payment."

    def handle(self, *args, **options):
        if settings.PAYMENT_PROVIDER != "novac" or settings.NOVAC_ENV != "test":
            raise CommandError("This command is available only with PAYMENT_PROVIDER=novac and NOVAC_ENV=test.")
        totals = {"success": 0, "pending": 0, "failed": 0, "reversed": 0, "errors": 0}
        references = list(Payment.objects.filter(status=Payment.Status.PENDING).values_list("reference", flat=True))
        for reference in references:
            try:
                payment = verify_and_confirm_payment(reference=reference, event_recorder=get_event_recorder())
                bucket = payment.status if payment.status in totals else "errors"
                totals[bucket] += 1
            except NovacProviderError:
                totals["errors"] += 1
        self.stdout.write(
            "Checked %(count)d pending payments: %(success)d successful, %(pending)d still pending, "
            "%(failed)d failed, %(reversed)d reversed, %(errors)d needing attention." % {
                "count": len(references), **totals,
            }
        )
