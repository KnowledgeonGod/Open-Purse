import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, override_settings
from django.test.utils import CaptureQueriesContext

from apps.core.events import get_event_recorder
from apps.funds.models import Fund, Membership
from apps.funds.services import create_fund, join_fund, set_member_share
from apps.ledger.models import LedgerEntry
from apps.payments.models import Payment
from apps.payments.services import confirm_payment
from apps.payments.services import initiate_payment


User = get_user_model()


@pytest.mark.django_db
def test_fund_list_shows_members_who_have_paid_their_share():
    owner = User.objects.create_user(username="dashboard-owner")
    roommate = User.objects.create_user(username="dashboard-roommate")
    fund = Fund.objects.create(name="Dashboard purse", target_kobo=20000, admin=owner)
    Membership.objects.create(fund=fund, user=owner, share_kobo=10000)
    Membership.objects.create(fund=fund, user=roommate, share_kobo=10000)
    Payment.objects.create(fund=fund, user=owner, amount_kobo=10000, reference="dashboard-paid", status=Payment.Status.SUCCESS)
    Payment.objects.create(fund=fund, user=roommate, amount_kobo=4000, reference="dashboard-partial", status=Payment.Status.SUCCESS)

    client = Client()
    client.force_login(owner)
    response = client.get("/")

    assert response.status_code == 200
    fund_on_page = response.context["funds"][0]
    assert (fund_on_page.paid_member_count, fund_on_page.member_count) == (1, 2)
    assert b"1 of 2 members paid" in response.content


@pytest.mark.django_db
def test_member_fund_page_query_count_does_not_grow_with_contributors():
    owner = User.objects.create_user(username="owner")
    fund = Fund.objects.create(name="Fund", target_kobo=100000, admin=owner)
    Membership.objects.create(fund=fund, user=owner, share_kobo=100000)
    for index in range(20):
        user = User.objects.create_user(username=f"contributor-{index}", first_name=f"Member{index}")
        Membership.objects.create(fund=fund, user=user, share_kobo=1000)
        Payment.objects.create(fund=fund, user=user, amount_kobo=100, reference=f"ref-{index}", status=Payment.Status.SUCCESS)
    client = Client()
    client.force_login(owner)
    with CaptureQueriesContext(connection) as queries:
        response = client.get(f"/funds/{fund.pk}/")
    assert response.status_code == 200
    assert len(queries) <= 12


@pytest.mark.django_db
def test_new_fund_is_private_and_organizer_is_a_member():
    owner = User.objects.create_user(username="private-owner")
    fund = create_fund(admin=owner, name="Private purse", category=Fund.Category.WATER, target_kobo=100001, member_cap=8, event_recorder=get_event_recorder())
    organizer_membership = Membership.objects.get(fund=fund, user=owner)
    assert organizer_membership.share_kobo == fund.target_kobo
    assert Fund.objects.filter(pk=fund.pk).exists()

    anonymous = Client()
    assert anonymous.get("/").status_code == 302
    assert anonymous.get(f"/funds/{fund.pk}/").status_code == 404
    client = Client()
    client.force_login(owner)
    assert client.get("/").status_code == 200
    assert client.get(f"/funds/{fund.pk}/").status_code == 200


@pytest.mark.django_db
def test_custom_share_rebalances_other_members_and_records_ledger_event():
    owner = User.objects.create_user(username="share-owner")
    member1 = User.objects.create_user(username="share-member1")
    member2 = User.objects.create_user(username="share-member2")
    fund = Fund.objects.create(name="Shares", target_kobo=100001, admin=owner)
    owner_membership = Membership.objects.create(fund=fund, user=owner, share_kobo=100001)
    first = Membership.objects.create(fund=fund, user=member1)
    second = Membership.objects.create(fund=fund, user=member2)

    custom = set_member_share(fund_id=fund.pk, membership_id=first.pk, actor=owner, share_kobo=40000, event_recorder=get_event_recorder())
    owner_membership.refresh_from_db()
    second.refresh_from_db()
    assert custom.share_kobo == 40000 and custom.share_is_custom
    assert owner_membership.share_kobo + custom.share_kobo + second.share_kobo == fund.target_kobo
    set_member_share(fund_id=fund.pk, membership_id=first.pk, actor=owner, share_kobo=None, event_recorder=get_event_recorder())
    shares = list(fund.memberships.order_by("joined_at", "pk").values_list("share_kobo", flat=True))
    assert shares == [33334, 33334, 33333]
    assert list(fund.ledger_entries.values_list("event_type", flat=True)) == ["member_share_changed", "member_share_changed"]


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_first_successful_payment_locks_roster_and_invite_cannot_add_members():
    owner = User.objects.create_user(username="lock-owner")
    payer = User.objects.create_user(username="lock-payer")
    late_joiner = User.objects.create_user(username="late-joiner", password="pass12345")
    fund = Fund.objects.create(name="Locked", target_kobo=20000, member_cap=4, admin=owner)
    Membership.objects.create(fund=fund, user=owner, share_kobo=10000)
    Membership.objects.create(fund=fund, user=payer, share_kobo=10000)
    payment = Payment.objects.create(fund=fund, user=payer, amount_kobo=10000, reference="roster-lock-payment", status=Payment.Status.PENDING)
    confirm_payment(reference=payment.reference, amount_kobo=payment.amount_kobo, event_recorder=get_event_recorder())

    fund.refresh_from_db()
    assert fund.roster_locked_at is not None
    client = Client()
    client.force_login(late_joiner)
    response = client.post(f"/join/{fund.invite_code}/")
    assert response.status_code == 410
    assert b"roster is locked" in response.content
    assert not Membership.objects.filter(fund=fund, user=late_joiner).exists()


@pytest.mark.django_db
@override_settings(DEBUG=True, PAYMENT_PROVIDER="fake")
def test_organizer_payment_does_not_lock_roster_and_cap_counts_only_roommates():
    owner = User.objects.create_user(username="paid-owner")
    first = User.objects.create_user(username="roommate-first", password="pass12345")
    second = User.objects.create_user(username="roommate-second", password="pass12345")
    third = User.objects.create_user(username="roommate-third", password="pass12345")
    fund = Fund.objects.create(name="Organizer paid", target_kobo=30000, member_cap=2, admin=owner)
    Membership.objects.create(fund=fund, user=owner, share_kobo=30000)

    payment = initiate_payment(fund_id=fund.pk, user=owner, amount_kobo=10000)
    confirm_payment(reference=payment.reference, amount_kobo=payment.amount_kobo, event_recorder=get_event_recorder())
    fund.refresh_from_db()
    assert fund.roster_locked_at is None
    assert not fund.roster_locked

    client = Client()
    client.force_login(first)
    assert client.post(f"/join/{fund.invite_code}/").status_code == 302
    client.force_login(second)
    assert client.post(f"/join/{fund.invite_code}/").status_code == 302
    client.force_login(third)
    response = client.post(f"/join/{fund.invite_code}/")
    assert response.status_code == 410
    assert b"reached its member limit" in response.content
    assert Membership.objects.filter(fund=fund).count() == 3  # organizer plus two roommates


@pytest.mark.django_db
def test_member_cap_rejects_additional_join():
    owner = User.objects.create_user(username="cap-owner")
    first = User.objects.create_user(username="cap-first", password="pass12345")
    second = User.objects.create_user(username="cap-second", password="pass12345")
    third = User.objects.create_user(username="cap-third", password="pass12345")
    fund = Fund.objects.create(name="Capped", target_kobo=100000, member_cap=2, admin=owner)
    Membership.objects.create(fund=fund, user=owner, share_kobo=50000)
    client = Client()
    client.force_login(first)
    assert client.post(f"/join/{fund.invite_code}/").status_code == 302
    client.force_login(second)
    assert client.post(f"/join/{fund.invite_code}/").status_code == 302
    client.force_login(third)
    response = client.post(f"/join/{fund.invite_code}/")
    assert response.status_code == 410
    assert b"reached its member limit" in response.content
    assert not Membership.objects.filter(fund=fund, user=third).exists()


@pytest.mark.django_db
def test_organizer_can_disable_and_regenerate_invite(client):
    owner = User.objects.create_user(username="invite-admin", password="pass12345")
    fund = Fund.objects.create(name="Invite", target_kobo=10000, admin=owner)
    Membership.objects.create(fund=fund, user=owner, share_kobo=10000)
    client.force_login(owner)

    old_code = fund.invite_code
    assert client.post(f"/funds/{fund.pk}/invite/", {"action": "disable"}).status_code == 302
    fund.refresh_from_db()
    assert not fund.invite_enabled
    assert client.get(f"/join/{old_code}/").status_code == 410

    assert client.post(f"/funds/{fund.pk}/invite/", {"action": "regenerate"}).status_code == 302
    fund.refresh_from_db()
    assert fund.invite_enabled
    assert fund.invite_code != old_code
    assert client.get(f"/join/{old_code}/").status_code == 404
