import secrets

from django.conf import settings
from django.db import transaction
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone

from apps.core.events import EventRecorder, record_fund_event
from apps.funds.models import Fund
from apps.payments.notifications import schedule_payment_received

from .models import Payment
from .providers.factory import get_provider
from .providers.novac import NovacNetworkError, NovacProviderError


def remaining_contribution_kobo(fund: Fund) -> int:
    if fund.is_deactivated:
        return 0
    totals = Payment.objects.filter(fund=fund).aggregate(
        successful=Sum("amount_kobo", filter=Q(status=Payment.Status.SUCCESS)),
        outstanding=Sum("amount_kobo", filter=Q(status__in=[Payment.Status.INITIATED, Payment.Status.PENDING])),
    )
    successful_kobo = totals["successful"] or 0
    outstanding_kobo = totals["outstanding"] or 0
    return max(0, fund.target_kobo - successful_kobo - outstanding_kobo)


def initiate_payment(*, fund_id: int, user, amount_kobo: int) -> Payment:
    if not 1 <= amount_kobo <= 100_000_000:
        raise ValueError("Payment amount must be between ₦0.01 and ₦1,000,000.00.")
    if settings.PAYMENT_PROVIDER == "novac" and (not user.first_name.strip() or not user.last_name.strip()):
        raise ValueError("Add your first and last name before starting a Novac payment.")
    with transaction.atomic():
        fund = Fund.objects.select_for_update().get(pk=fund_id)
        if fund.is_deactivated:
            raise ValueError("This fund is deactivated after a successful withdrawal.")
        if fund.deadline and fund.deadline <= timezone.now():
            raise ValueError("Contributions are closed for this fund.")
        remaining_kobo = remaining_contribution_kobo(fund)
        if remaining_kobo <= 0:
            raise ValueError("This fund has reached its target. Further contributions are closed.")
        if amount_kobo > remaining_kobo:
            raise ValueError("The contribution cannot exceed the remaining amount needed to reach this fund's target.")
        payment = Payment.objects.create(
            fund_id=fund_id,
            user=user,
            amount_kobo=amount_kobo,
            reference=secrets.token_urlsafe(24),
            status=Payment.Status.INITIATED,
        )
    callback_url = f"{settings.SITE_BASE_URL}{reverse('payment_callback')}"
    try:
        result = get_provider().create_payment(
            reference=payment.reference,
            amount_kobo=amount_kobo,
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
            currency=payment.currency,
            callback_url=callback_url,
        )
    except NovacNetworkError:
        # The request may have reached Novac before the connection failed. Preserve
        # the reference as pending so the operator can reconcile it server-side.
        Payment.objects.filter(pk=payment.pk, status=Payment.Status.INITIATED).update(
            status=Payment.Status.PENDING,
            failure_reason="Checkout setup could not be confirmed; payment status can be checked again.",
        )
        raise
    except NovacProviderError:
        Payment.objects.filter(pk=payment.pk, status=Payment.Status.INITIATED).update(
            status=Payment.Status.FAILED,
            failure_reason="Novac rejected checkout initialization.",
        )
        raise
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment.pk)
        if payment.status != Payment.Status.INITIATED:
            raise ValueError("Payment is no longer awaiting checkout initialization.")
        if result.reference != payment.reference or not result.checkout_url:
            payment.status = Payment.Status.PENDING
            payment.failure_reason = "Checkout response needs reconciliation."
            payment.save(update_fields=["status", "failure_reason", "updated_at"])
            raise NovacProviderError("Novac returned an invalid checkout response.")
        payment.checkout_url = result.checkout_url
        payment.provider_reference = result.provider_reference
        payment.status = Payment.Status.PENDING
        payment.save(update_fields=["checkout_url", "provider_reference", "status", "updated_at"])
    return payment


def verify_and_confirm_payment(*, reference: str, event_recorder: EventRecorder) -> Payment:
    """Verify with the selected provider, then apply only a matching server result."""
    payment = Payment.objects.select_related("fund", "user").get(reference=reference)
    if payment.status == Payment.Status.REVERSED:
        return payment
    verified = get_provider().verify_payment(
        reference=payment.reference,
        amount_kobo=payment.amount_kobo,
        currency=payment.currency,
    )
    expected_domain = "test" if settings.NOVAC_ENV == "test" else "live"
    domain_mismatch = settings.PAYMENT_PROVIDER == "novac" and verified.get("domain") != expected_domain
    if (
        verified.get("reference") != payment.reference
        or verified.get("amount_kobo") != payment.amount_kobo
        or verified.get("currency") != payment.currency
        or domain_mismatch
    ):
        raise NovacProviderError("The verified payment does not match this contribution.")

    status = verified.get("status")
    if status in {"pending", "verification_pending"}:
        return payment
    if status in {"failed", "abandoned"}:
        return fail_payment(
            reference=payment.reference,
            amount_kobo=payment.amount_kobo,
            currency=payment.currency,
            reason="Novac reports that this payment did not complete.",
        )
    if status == "reversed":
        return reverse_payment(
            reference=payment.reference,
            amount_kobo=payment.amount_kobo,
            currency=payment.currency,
            event_recorder=event_recorder,
        )
    if status not in {"success", "successful"}:
        raise NovacProviderError("Novac returned an unsupported payment status.")
    return confirm_payment(
        reference=payment.reference,
        amount_kobo=payment.amount_kobo,
        currency=payment.currency,
        event_recorder=event_recorder,
    )


@transaction.atomic
def confirm_payment(*, reference: str, amount_kobo: int, event_recorder: EventRecorder, currency: str = "NGN") -> Payment:
    payment = Payment.objects.select_for_update().select_related("fund", "user").get(reference=reference)
    if payment.amount_kobo != amount_kobo or payment.currency != currency:
        raise ValueError("Payment amount or currency does not match the expected payment.")
    if payment.status == Payment.Status.SUCCESS:
        return payment
    if payment.status == Payment.Status.REVERSED:
        return payment
    fund = Fund.objects.select_for_update().get(pk=payment.fund_id)
    fund_fields = []
    if payment.user_id != fund.admin_id and not fund.roster_locked:
        fund.roster_locked_at = timezone.now()
        fund_fields.append("roster_locked_at")
    deficit_repaid = min(fund.reversal_deficit_kobo, amount_kobo)
    fund.reversal_deficit_kobo -= deficit_repaid
    fund.balance_kobo += amount_kobo - deficit_repaid
    fund.save(update_fields=["balance_kobo", "reversal_deficit_kobo", *fund_fields])
    payment.status = Payment.Status.SUCCESS
    payment.failure_reason = ""
    payment.save(update_fields=["status", "failure_reason", "updated_at"])
    record_fund_event(
        event_recorder,
        fund_id=fund.pk,
        event_type="payment_received",
        payload={"reference": reference, "amount_kobo": amount_kobo, "currency": currency, "user_id": payment.user_id, "reversal_deficit_repaid_kobo": deficit_repaid},
    )
    schedule_payment_received(payment.pk)
    return payment


@transaction.atomic
def fail_payment(*, reference: str, amount_kobo: int, currency: str = "NGN", reason: str = "Payment failed verification.") -> Payment:
    payment = Payment.objects.select_for_update().get(reference=reference)
    if payment.amount_kobo != amount_kobo or payment.currency != currency:
        raise ValueError("Payment amount or currency does not match the expected payment.")
    if payment.status in {Payment.Status.SUCCESS, Payment.Status.REVERSED}:
        return payment
    payment.status = Payment.Status.FAILED
    payment.failure_reason = (reason or "Payment failed verification.")[:240]
    payment.save(update_fields=["status", "failure_reason", "updated_at"])
    return payment


@transaction.atomic
def reverse_payment(*, reference: str, amount_kobo: int, currency: str, event_recorder: EventRecorder) -> Payment:
    payment = Payment.objects.select_for_update().select_related("fund").get(reference=reference)
    if payment.amount_kobo != amount_kobo or payment.currency != currency:
        raise ValueError("Payment amount or currency does not match the expected payment.")
    if payment.status == Payment.Status.REVERSED:
        return payment
    fund = Fund.objects.select_for_update().get(pk=payment.fund_id)
    credited = payment.status == Payment.Status.SUCCESS
    balance_reversed = min(fund.balance_kobo, amount_kobo) if credited else 0
    deficit_added = amount_kobo - balance_reversed if credited else 0
    if credited:
        fund.balance_kobo -= balance_reversed
        fund.reversal_deficit_kobo += deficit_added
        fund.save(update_fields=["balance_kobo", "reversal_deficit_kobo"])
    payment.status = Payment.Status.REVERSED
    payment.failure_reason = "Novac reports that this payment was reversed."
    payment.save(update_fields=["status", "failure_reason", "updated_at"])
    record_fund_event(
        event_recorder,
        fund_id=fund.pk,
        event_type="payment_reversed",
        payload={"reference": reference, "amount_kobo": amount_kobo, "balance_reversed_kobo": balance_reversed, "deficit_added_kobo": deficit_added, "had_been_credited": credited},
    )
    return payment
