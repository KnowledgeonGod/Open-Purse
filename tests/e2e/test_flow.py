import pytest
from django.contrib.auth import get_user_model
from django.test import Client, override_settings

from apps.approvals.models import SpendingRequest
from apps.core.events import get_event_recorder
from apps.funds.models import Fund, Membership
from apps.funds.services import join_fund
from apps.ledger.services import verify_chain
from apps.payments.models import Payment
from apps.payments.services import confirm_payment, initiate_payment


@pytest.mark.django_db
@override_settings(DEBUG=True, PAYMENT_PROVIDER="fake")
def test_create_pay_approve_payout_and_verify_ledger():
    User = get_user_model()
    organizer = User.objects.create_user(username="organizer", password="pass12345")
    roommates = [User.objects.create_user(username=f"roommate{i}", password="pass12345") for i in range(2)]
    fund = Fund.objects.create(name="Class trip", category=Fund.Category.OTHER, target_kobo=100000, member_cap=3, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=fund.target_kobo)
    for roommate in roommates:
        join_fund(user=roommate, code=fund.invite_code)

    fund.refresh_from_db()
    client = Client()
    for roommate in roommates:
        membership = Membership.objects.get(fund=fund, user=roommate)
        payment = initiate_payment(fund_id=fund.pk, user=roommate, amount_kobo=membership.share_kobo)
        Payment.objects.filter(pk=payment.pk).update(status=Payment.Status.PENDING)
        confirm_payment(reference=payment.reference, amount_kobo=membership.share_kobo, event_recorder=get_event_recorder())

    client.force_login(organizer)
    response = client.post(f"/funds/{fund.pk}/requests/new/", {"amount_naira": "100.00", "purpose": "Shared supplies", "destination_account": "Demo account"})
    assert response.status_code == 302
    item = SpendingRequest.objects.get(fund=fund)
    assert item.amount_kobo == 10000
    assert client.post(f"/requests/{item.pk}/approve/", {"vote": "approve"}).status_code == 302

    for roommate in roommates:
        voter = Client()
        voter.force_login(roommate)
        assert voter.post(f"/requests/{item.pk}/approve/", {"vote": "approve"}).status_code == 302
    item.refresh_from_db()
    fund.refresh_from_db()
    assert item.status == SpendingRequest.Status.PAID
    assert item.payout.simulated
    assert fund.balance_kobo == 2 * (fund.target_kobo // 3) - 10000
    assert verify_chain(fund) == (True, None)
