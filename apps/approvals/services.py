from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.core.events import EventRecorder, record_fund_event
from apps.funds.models import Fund, Membership
from apps.funds.selectors import eligible_paid_member_count, eligible_paid_memberships
from apps.payments.models import Payout

from .models import Approval, SpendingRequest
from .notifications import schedule_request_notification


@transaction.atomic
def create_request(*, fund_id: int, requester, amount_kobo: int, event_recorder: EventRecorder, purpose: str, destination_bank_code: str = "", destination_bank_name: str = "", destination_account_name: str = "", destination_account_number: str = "", destination_account: str = "", attachment=None) -> SpendingRequest:
    fund = Fund.objects.select_for_update().get(pk=fund_id)
    if fund.is_deactivated:
        raise ValueError("This fund is deactivated after a successful withdrawal.")
    if fund.admin_id != requester.pk or not Membership.objects.filter(fund=fund, user=requester).exists():
        raise PermissionDenied("Only the fund organizer can request spending.")
    voters = eligible_paid_member_count(fund, requester=requester)
    if voters < 1:
        raise ValueError("At least one other member must pay their full share before a spending request can be filed.")
    if amount_kobo < 1 or amount_kobo > fund.balance_kobo:
        raise ValueError("Request exceeds the current available balance.")
    item = SpendingRequest.objects.create(
        fund=fund,
        requester=requester,
        amount_kobo=amount_kobo,
        purpose=purpose,
        destination_bank_code=destination_bank_code,
        destination_bank_name=destination_bank_name,
        destination_account_name=destination_account_name,
        destination_account_number=destination_account_number,
        destination_account=destination_account,
        attachment=attachment,
    )
    record_fund_event(event_recorder, fund_id=fund.pk, event_type="request_created", payload={"request_id": item.pk, "amount_kobo": amount_kobo, "requester_id": requester.pk})
    schedule_request_notification("request_filed", item.pk, actor_id=requester.pk)
    return item


@transaction.atomic
def cast_approval(*, request_id: int, approver, event_recorder: EventRecorder, approved: bool = True) -> SpendingRequest:
    item = SpendingRequest.objects.select_for_update().select_related("fund", "requester").get(pk=request_id)
    if item.status != SpendingRequest.Status.PENDING_APPROVAL:
        raise ValueError("This request is no longer pending approval.")
    if item.fund.is_deactivated:
        raise ValueError("This fund is deactivated after a successful withdrawal.")
    if item.requester_id == approver.pk:
        raise PermissionDenied("Requesters cannot approve their own request.")
    if not eligible_paid_memberships(item.fund).filter(user=approver).exists():
        raise PermissionDenied("Only members who have paid their full share can vote.")
    if Approval.objects.filter(request=item, approver=approver, is_active=True).exists():
        raise ValueError("You have already voted on this request.")
    vote = Approval.objects.create(request=item, requester=item.requester, approver=approver, approved=approved)
    record_fund_event(event_recorder, fund_id=item.fund_id, event_type="approval_cast", payload={"request_id": item.pk, "approval_id": vote.pk, "approved": approved})
    if not approved:
        item.status = SpendingRequest.Status.REJECTED
        schedule_request_notification("request_rejected", item.pk, actor_id=approver.pk)
    elif item.approvals.filter(is_active=True, approved=True).count() >= eligible_paid_member_count(item.fund, requester=item.requester):
        item.status = SpendingRequest.Status.APPROVED
        schedule_request_notification("request_approved", item.pk, actor_id=approver.pk)
    item.save(update_fields=["status"])
    schedule_request_notification("vote_cast", item.pk, actor_id=approver.pk, vote_id=vote.pk)
    if item.status == SpendingRequest.Status.APPROVED:
        execute_payout(request_id=item.pk, event_recorder=event_recorder, actor_id=approver.pk)
        item.refresh_from_db()
    return item


@transaction.atomic
def update_request(*, request_id: int, actor, amount_kobo: int, destination_bank_code: str = "", destination_bank_name: str = "", destination_account_name: str = "", destination_account_number: str = "", destination_account: str = "", purpose: str, event_recorder: EventRecorder) -> SpendingRequest:
    item = SpendingRequest.objects.select_for_update().select_related("fund").get(pk=request_id)
    if item.fund.is_deactivated:
        raise ValueError("This fund is deactivated after a successful withdrawal.")
    if actor.pk not in {item.requester_id, item.fund.admin_id}:
        raise PermissionDenied("Only the requester or fund admin can edit this request.")
    if item.status != SpendingRequest.Status.PENDING_APPROVAL:
        raise ValueError("Only pending requests can be edited.")
    if amount_kobo < 1 or amount_kobo > item.fund.balance_kobo:
        raise ValueError("Request exceeds the current available balance.")
    changed = (
        item.amount_kobo != amount_kobo
        or item.destination_bank_code != destination_bank_code
        or item.destination_bank_name != destination_bank_name
        or item.destination_account_name != destination_account_name
        or item.destination_account_number != destination_account_number
        or item.destination_account != destination_account
    )
    if changed:
        item.approvals.filter(is_active=True).update(is_active=False)
    item.amount_kobo = amount_kobo
    item.destination_bank_code = destination_bank_code
    item.destination_bank_name = destination_bank_name
    item.destination_account_name = destination_account_name
    item.destination_account_number = destination_account_number
    item.destination_account = destination_account
    item.purpose = purpose
    item.save(update_fields=["amount_kobo", "destination_bank_code", "destination_bank_name", "destination_account_name", "destination_account_number", "destination_account", "purpose"])
    record_fund_event(event_recorder, fund_id=item.fund_id, event_type="request_updated", payload={"request_id": item.pk, "amount_kobo": amount_kobo, "destination_changed": changed})
    return item


@transaction.atomic
def execute_payout(*, request_id: int, event_recorder: EventRecorder, account: dict[str, str] | None = None, actor_id: int | None = None) -> Payout:
    item = SpendingRequest.objects.select_for_update().select_related("fund").get(pk=request_id)
    if item.status != SpendingRequest.Status.APPROVED:
        raise ValueError("Only approved requests can be paid.")
    fund = Fund.objects.select_for_update().get(pk=item.fund_id)
    if fund.is_deactivated:
        raise ValueError("This fund is deactivated after a successful withdrawal.")
    if fund.balance_kobo < item.amount_kobo:
        raise ValueError("Fund balance is insufficient.")
    import secrets

    from django.conf import settings

    from apps.payments.models import Payout
    from apps.payments.providers.factory import get_provider
    reference = secrets.token_urlsafe(24)
    simulated = settings.PAYMENT_PROVIDER == "fake" or (settings.PAYMENT_PROVIDER == "novac" and settings.NOVAC_ENV == "test")
    if simulated and not settings.DEBUG:
        raise ValueError("Simulated payouts are available only in local development.")
    if settings.PAYMENT_PROVIDER == "novac" and settings.NOVAC_ENV != "test":
        raise ValueError("Novac payouts are disabled until test-mode support is confirmed.")
    if simulated:
        from apps.payments.providers.fake import FakeProvider
        provider = FakeProvider()
    else:
        provider = get_provider()
    try:
        result = provider.send_payout(
            reference=reference,
            amount_kobo=item.amount_kobo,
            account=account or {
                "bank_code": item.destination_bank_code,
                "bank_name": item.destination_bank_name,
                "account_name": item.destination_account_name,
                "account_number": item.destination_account_number,
            },
        )
    except Exception:
        result = {"status": "failed"}
    payout = Payout.objects.create(request=item, reference=reference, amount_kobo=item.amount_kobo, status=Payout.Status.PAID if result.get("status") == "success" else Payout.Status.FAILED, simulated=simulated)
    if payout.status == Payout.Status.PAID:
        fund.balance_kobo -= item.amount_kobo
        fund.invite_enabled = False
        fund.save(update_fields=["balance_kobo", "invite_enabled"])
        item.status = SpendingRequest.Status.PAID
        item.save(update_fields=["status"])
        record_fund_event(event_recorder, fund_id=fund.pk, event_type="payout_sent", payload={"request_id": item.pk, "payout_id": payout.pk, "amount_kobo": item.amount_kobo, "simulated": payout.simulated})
        schedule_request_notification("payout_released", item.pk, actor_id=actor_id, payout_id=payout.pk)
    else:
        item.status = SpendingRequest.Status.PAYOUT_FAILED
        item.save(update_fields=["status"])
        record_fund_event(event_recorder, fund_id=fund.pk, event_type="payout_failed", payload={"request_id": item.pk, "payout_id": payout.pk, "amount_kobo": item.amount_kobo})
        schedule_request_notification("payout_failed", item.pk, actor_id=actor_id, payout_id=payout.pk)
    return payout
