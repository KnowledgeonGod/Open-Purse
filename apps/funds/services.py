from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.approvals.models import SpendingRequest
from apps.core.events import EventRecorder, record_fund_event
from apps.ledger.models import LedgerEntry
from apps.payments.models import Payment

from .models import Fund, Membership


def _rebalance_default_shares(fund: Fund) -> None:
    memberships = list(fund.memberships.order_by("joined_at", "pk"))
    custom_total = sum(item.share_kobo for item in memberships if item.share_is_custom)
    defaults = [item for item in memberships if not item.share_is_custom]
    remainder = fund.target_kobo - custom_total
    if remainder < 0 or (not defaults and remainder != 0):
        raise ValueError("Custom member shares must add up to the fund target.")
    if not defaults:
        return
    equal, leftover = divmod(remainder, len(defaults))
    for index, item in enumerate(defaults):
        item.share_kobo = equal + (1 if index < leftover else 0)
    Membership.objects.bulk_update(defaults, ["share_kobo"])


@transaction.atomic
def create_fund(*, admin, name: str, target_kobo: int, category: str = Fund.Category.OTHER, member_cap: int = 8, deadline=None, event_recorder: EventRecorder | None = None) -> Fund:
    if target_kobo <= 0:
        raise ValueError("Target must be a positive amount in kobo.")
    if member_cap < 1 or member_cap > 100:
        raise ValueError("Roommate limit must be from 1 to 100.")
    fund = Fund.objects.create(admin=admin, name=name, category=category, member_cap=member_cap, target_kobo=target_kobo, deadline=deadline)
    Membership.objects.create(fund=fund, user=admin, share_kobo=target_kobo)
    if event_recorder:
        record_fund_event(event_recorder, fund_id=fund.pk, event_type="fund_created", payload={"creator_id": admin.pk, "category": category, "target_kobo": target_kobo, "member_cap": member_cap})
    return fund


@transaction.atomic
def join_fund(*, user, code: str) -> Fund:
    fund = Fund.objects.select_for_update().get(invite_code=code)
    if fund.is_deactivated:
        raise ValueError("This fund is deactivated after a successful withdrawal.")
    if not fund.invite_is_valid:
        raise ValueError("This invite link is invalid or has expired.")
    if fund.memberships.filter(user=user).exists():
        return fund
    if fund.roster_locked:
        raise ValueError("This fund's roster is locked because a member has already paid.")
    other_member_count = fund.memberships.exclude(user_id=fund.admin_id).count()
    if other_member_count >= fund.member_cap:
        raise ValueError("This fund has reached its member limit.")
    membership, created = Membership.objects.get_or_create(fund=fund, user=user)
    if created:
        _rebalance_default_shares(fund)
        from apps.core.events import get_event_recorder
        record_fund_event(get_event_recorder(), fund_id=fund.pk, event_type="member_joined", payload={"user_id": user.pk})
    return fund


@transaction.atomic
def set_member_share(*, fund_id: int, membership_id: int, actor, share_kobo: int | None, event_recorder: EventRecorder) -> Membership:
    fund = Fund.objects.select_for_update().get(pk=fund_id)
    if fund.admin_id != actor.pk:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Only the organizer can change member shares.")
    if fund.roster_locked:
        raise ValueError("Member shares are locked after the first successful payment.")
    membership = Membership.objects.select_for_update().get(pk=membership_id, fund=fund)
    if share_kobo is None:
        membership.share_is_custom = False
    else:
        if share_kobo <= 0:
            raise ValueError("A member share must be greater than zero.")
        membership.share_kobo = share_kobo
        membership.share_is_custom = True
    membership.save(update_fields=["share_kobo", "share_is_custom"])
    _rebalance_default_shares(fund)
    record_fund_event(event_recorder, fund_id=fund.pk, event_type="member_share_changed", payload={"membership_id": membership.pk, "share_kobo": membership.share_kobo, "is_custom": membership.share_is_custom})
    membership.refresh_from_db()
    return membership


def unused_fund_delete_blocker(fund: Fund) -> str:
    """Explain why a fund with any real activity cannot be deleted."""
    if fund.balance_kobo or fund.reversal_deficit_kobo:
        return "This fund has a balance or contribution adjustment, so it cannot be deleted."
    if Payment.objects.filter(fund=fund).exists():
        return "A payment has been started for this fund, so it cannot be deleted."
    if SpendingRequest.objects.filter(fund=fund).exists():
        return "This fund has a spending request, so it cannot be deleted."
    if fund.memberships.exclude(user_id=fund.admin_id).exists():
        return "Someone has joined this fund, so it cannot be deleted."
    entries = LedgerEntry.objects.filter(fund=fund)
    if entries.count() > 1 or entries.exclude(sequence=1, event_type="fund_created").exists():
        return "This fund has recorded activity, so it cannot be deleted."
    return ""


@transaction.atomic
def delete_unused_fund(*, fund_id: int, actor) -> Fund:
    fund = Fund.objects.select_for_update().get(pk=fund_id)
    if fund.admin_id != actor.pk:
        raise PermissionDenied("Only the fund organizer can delete it.")
    blocker = unused_fund_delete_blocker(fund)
    if blocker:
        raise ValueError(blocker)

    # The only permitted audit deletion is the initial creation row on a fund
    # that has no payments, requests, other members, or balance.
    LedgerEntry.objects.filter(fund=fund, sequence=1, event_type="fund_created").delete()
    fund.delete()
    return fund
