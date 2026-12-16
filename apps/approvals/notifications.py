"""Schedule approval-related emails after the surrounding transaction commits."""

from urllib.parse import urljoin

from django.conf import settings
from django.db import transaction
from django.urls import reverse

from apps.core.email import send_notification
from apps.core.money import kobo_to_naira
from apps.funds.models import Membership
from apps.funds.selectors import eligible_paid_member_count, eligible_paid_memberships

from .models import SpendingRequest


def _money(amount_kobo):
    return f"{chr(8358)}{kobo_to_naira(amount_kobo):,.2f}"


def _url(route, **kwargs):
    return urljoin(f"{settings.SITE_BASE_URL.rstrip('/')}/", reverse(route, kwargs=kwargs).lstrip("/"))


def _users_for_fund(fund):
    return [membership.user for membership in Membership.objects.filter(fund=fund).select_related("user")]


def _deliver_request(event, request_id, *, actor_id=None, vote_id=None, payout_id=None):
    try:
        item = SpendingRequest.objects.select_related("fund", "requester").get(pk=request_id)
        members = _users_for_fund(item.fund)
        masked_account = f"****{item.destination_account_number[-4:]}" if item.destination_account_number else "Not provided"
        base = {
            "event_id": payout_id if event in {"payout_released", "payout_failed"} else (vote_id if event == "vote_cast" else item.pk),
            "actor_id": actor_id,
            "fund_name": item.fund.name,
            "amount": _money(item.amount_kobo),
            "reason": item.purpose,
            "destination": f"{item.destination_bank_name} · {masked_account}" if item.destination_bank_name else masked_account,
            "request_url": _url("request_detail", pk=item.pk),
            "button_label": "Review spending request",
        }
        if event == "request_filed":
            recipients = [membership.user for membership in eligible_paid_memberships(item.fund, requester=item.requester).select_related("user")]
            base.update(heading="A spending request needs your vote", action_text=f"{item.requester.get_full_name() or item.requester.get_username()} filed a spending request.", next_step="Review the request and cast your vote.")
        elif event == "vote_cast":
            recipients = [item.requester]
            approval = item.approvals.filter(pk=vote_id).select_related("approver").first()
            if approval is None:
                return
            remaining = max(0, eligible_paid_member_count(item.fund, requester=item.requester) - item.approvals.filter(is_active=True, approved=True).count())
            base.update(heading="A member voted on a spending request", action_text="A vote has been recorded.", voter_name=approval.approver.get_full_name() or approval.approver.get_username(), vote_word="approved" if approval.approved else "rejected", votes_remaining=remaining, next_step="The request is rejected." if not approval.approved else ("The request is approved and payout processing has started." if remaining == 0 else "More eligible members need to vote."))
        elif event == "request_approved":
            recipients = members
            base.update(heading="Spending request approved", action_text="All eligible voters approved this spending request.", next_step="Payout processing has started.")
        elif event == "request_rejected":
            recipients = members
            base.update(heading="Spending request rejected", action_text="An eligible member rejected this spending request.", next_step="No payout will be made for this request.")
        elif event in {"payout_released", "payout_failed"}:
            payout = item.payout
            if event == "payout_failed":
                recipients = [item.fund.admin]
                base.update(heading="Payout failed", action_text="The payout could not be completed.", next_step="Please review the request and payout status.")
            else:
                recipients = members
                base.update(heading="Payout released", action_text="The approved request payout was released.", simulated=payout.simulated, next_step="This payout was simulated in the current test setup." if payout.simulated else "The payout was marked as released.")
        else:
            return
        send_notification(event, recipients, base)
    except Exception as exc:
        # The callback is a backup guard; never make a committed action fail.
        import logging

        logging.getLogger("open_purse.email").warning("email event=%s recipients=0 status=callback-error message=%s", event, type(exc).__name__)


def schedule_request_notification(event, request_id, *, actor_id=None, vote_id=None, payout_id=None):
    transaction.on_commit(
        lambda: _deliver_request(event, request_id, actor_id=actor_id, vote_id=vote_id, payout_id=payout_id),
        robust=True,
    )

