import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from apps.approvals.models import Approval, SpendingRequest
from apps.approvals.services import cast_approval, create_request, execute_payout
from apps.core.email import send_notification
from apps.core.events import get_event_recorder
from apps.funds.models import Fund, Membership
from apps.payments.models import Payment

User = get_user_model()


def mark_paid(fund, user, amount_kobo):
    Payment.objects.create(
        fund=fund,
        user=user,
        amount_kobo=amount_kobo,
        reference=f"paid-{fund.pk}-{user.pk}-{amount_kobo}",
        status=Payment.Status.SUCCESS,
    )


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_every_fully_paid_member_must_approve_and_organizer_cannot_vote():
    organizer = User.objects.create_user(username="organizer")
    voter1 = User.objects.create_user(username="voter1")
    voter2 = User.objects.create_user(username="voter2")
    unpaid = User.objects.create_user(username="unpaid")
    fund = Fund.objects.create(name="Fund", target_kobo=10000, balance_kobo=5000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=5000)
    Membership.objects.create(fund=fund, user=voter1, share_kobo=1000)
    Membership.objects.create(fund=fund, user=voter2, share_kobo=1000)
    Membership.objects.create(fund=fund, user=unpaid, share_kobo=1000)
    mark_paid(fund, voter1, 1000)
    mark_paid(fund, voter2, 1000)
    mark_paid(fund, unpaid, 999)

    item = create_request(fund_id=fund.pk, requester=organizer, amount_kobo=1000, purpose="Supplies", event_recorder=get_event_recorder())
    with pytest.raises(PermissionDenied):
        cast_approval(request_id=item.pk, approver=organizer, event_recorder=get_event_recorder())
    with pytest.raises(PermissionDenied, match="full share"):
        cast_approval(request_id=item.pk, approver=unpaid, event_recorder=get_event_recorder())
    assert cast_approval(request_id=item.pk, approver=voter1, event_recorder=get_event_recorder()).status == SpendingRequest.Status.PENDING_APPROVAL
    with pytest.raises(ValueError):
        cast_approval(request_id=item.pk, approver=voter1, event_recorder=get_event_recorder())
    assert cast_approval(request_id=item.pk, approver=voter2, event_recorder=get_event_recorder()).status == SpendingRequest.Status.PAID
    assert item.payout.simulated
    with pytest.raises(ValueError):
        execute_payout(request_id=item.pk, event_recorder=get_event_recorder())
    fund.refresh_from_db()
    assert fund.balance_kobo == 4000
    assert list(fund.ledger_entries.values_list("event_type", flat=True)) == [
        "request_created", "approval_cast", "approval_cast", "payout_sent",
    ]


@pytest.mark.django_db
def test_organizer_is_the_only_requester_and_other_member_must_be_paid():
    organizer = User.objects.create_user(username="organizer")
    member = User.objects.create_user(username="member")
    fund = Fund.objects.create(name="F", target_kobo=10000, balance_kobo=5000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=5000)
    Membership.objects.create(fund=fund, user=member, share_kobo=1000)
    with pytest.raises(ValueError, match="At least one other member"):
        create_request(fund_id=fund.pk, requester=organizer, amount_kobo=100, purpose="No", event_recorder=get_event_recorder())
    mark_paid(fund, member, 1000)
    with pytest.raises(PermissionDenied, match="organizer"):
        create_request(fund_id=fund.pk, requester=member, amount_kobo=100, purpose="No", event_recorder=get_event_recorder())


@pytest.mark.django_db
def test_unpaid_member_direct_post_cannot_vote(client):
    organizer = User.objects.create_user(username="post-organizer", password="pass12345")
    voter = User.objects.create_user(username="post-voter", password="pass12345")
    fund = Fund.objects.create(name="F", target_kobo=10000, balance_kobo=5000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=5000)
    Membership.objects.create(fund=fund, user=voter, share_kobo=1000)
    item = SpendingRequest.objects.create(fund=fund, requester=organizer, amount_kobo=100, purpose="Purpose")
    client.force_login(voter)
    response = client.post(f"/requests/{item.pk}/approve/", {"vote": "approve"})
    assert response.status_code == 302
    assert not Approval.objects.filter(request=item).exists()
    detail = client.get(f"/requests/{item.pk}/")
    assert b"paid your full share" in detail.content


@pytest.mark.django_db
def test_organizer_direct_post_cannot_vote(client):
    organizer = User.objects.create_user(username="post-self", password="pass12345")
    fund = Fund.objects.create(name="Self", target_kobo=10000, balance_kobo=5000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=5000)
    item = SpendingRequest.objects.create(fund=fund, requester=organizer, amount_kobo=100, purpose="Purpose")
    client.force_login(organizer)
    response = client.post(f"/requests/{item.pk}/approve/", {"vote": "approve"})
    assert response.status_code == 302
    assert not Approval.objects.filter(request=item).exists()


@pytest.mark.django_db
def test_insufficient_fund_stops_payout():
    user = User.objects.create_user(username="owner")
    fund = Fund.objects.create(name="F", target_kobo=10000, admin=user)
    item = SpendingRequest.objects.create(fund=fund, requester=user, amount_kobo=1000, purpose="P", status=SpendingRequest.Status.APPROVED)
    with pytest.raises(ValueError):
        execute_payout(request_id=item.pk, event_recorder=get_event_recorder())


@pytest.mark.django_db
def test_one_rejection_rejects_request():
    organizer = User.objects.create_user(username="reject-organizer")
    voter = User.objects.create_user(username="reject-voter")
    fund = Fund.objects.create(name="F", target_kobo=5000, balance_kobo=1000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=3000)
    Membership.objects.create(fund=fund, user=voter, share_kobo=1000)
    mark_paid(fund, voter, 1000)
    item = create_request(fund_id=fund.pk, requester=organizer, amount_kobo=500, purpose="Approved reason", event_recorder=get_event_recorder())
    assert cast_approval(request_id=item.pk, approver=voter, approved=False, event_recorder=get_event_recorder()).status == SpendingRequest.Status.REJECTED
    with pytest.raises(ValueError):
        execute_payout(request_id=item.pk, event_recorder=get_event_recorder())


@pytest.mark.django_db
def test_request_pages_receipt_upload_and_file_access():
    organizer = User.objects.create_user(username="organizer", password="pass12345")
    member = User.objects.create_user(username="member", password="pass12345")
    stranger = User.objects.create_user(username="stranger", password="pass12345")
    fund = Fund.objects.create(name="F", target_kobo=5000, balance_kobo=1000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=3000)
    Membership.objects.create(fund=fund, user=member, share_kobo=1000)
    item = SpendingRequest.objects.create(fund=fund, requester=organizer, amount_kobo=300, purpose="Paid", status=SpendingRequest.Status.PAID)
    item.attachment.save("quote.pdf", SimpleUploadedFile("quote.pdf", b"%PDF-test"))
    item.receipt.save("receipt.pdf", SimpleUploadedFile("receipt.pdf", b"%PDF-receipt"))
    client = Client()
    client.force_login(member)
    assert client.get(f"/requests/{item.pk}/").status_code == 200
    assert client.get(f"/requests/{item.pk}/file/quote/").status_code == 200
    assert client.get(f"/requests/{item.pk}/file/receipt/").status_code == 200
    client.force_login(stranger)
    assert client.get(f"/requests/{item.pk}/").status_code == 404
    client.force_login(organizer)
    response = client.post(f"/requests/{item.pk}/receipt/", {"receipt": SimpleUploadedFile("new.pdf", b"%PDF-new")})
    assert response.status_code == 302
    assert client.get(f"/requests/{item.pk}/file/receipt/").status_code == 200
    assert client.get(f"/funds/{fund.pk}/requests/new/").status_code == 200


@pytest.mark.django_db
def test_database_rejects_requester_approval():
    from django.db import IntegrityError, transaction
    requester = User.objects.create_user(username="db-requester")
    fund = Fund.objects.create(name="DB", target_kobo=1000, admin=requester)
    item = SpendingRequest.objects.create(fund=fund, requester=requester, amount_kobo=100, purpose="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        Approval.objects.create(request=item, requester=requester, approver=requester, approved=True)


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_request_edit_resets_votes_when_destination_changes():
    from apps.approvals.services import update_request
    organizer = User.objects.create_user(username="edit-organizer")
    voter = User.objects.create_user(username="edit-voter")
    second_voter = User.objects.create_user(username="edit-second-voter")
    fund = Fund.objects.create(name="Edit", target_kobo=1000, balance_kobo=1000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=500)
    Membership.objects.create(fund=fund, user=voter, share_kobo=500)
    Membership.objects.create(fund=fund, user=second_voter, share_kobo=500)
    mark_paid(fund, voter, 500)
    mark_paid(fund, second_voter, 500)
    item = create_request(fund_id=fund.pk, requester=organizer, amount_kobo=100, purpose="x", destination_account="old", event_recorder=get_event_recorder())
    cast_approval(request_id=item.pk, approver=voter, event_recorder=get_event_recorder())
    update_request(request_id=item.pk, actor=organizer, amount_kobo=100, purpose="x", destination_account="new", event_recorder=get_event_recorder())
    assert item.approvals.filter(is_active=True).count() == 0
    assert item.approvals.filter(is_active=False).count() == 1



@pytest.mark.django_db(transaction=True)
@override_settings(BREVO_API_KEY="test-key", MAIL_FROM="open-purse@example.test", MAIL_FROM_NAME="Open Purse", SITE_BASE_URL="https://purse.example.test")
def test_request_filed_uses_html_and_text_and_only_eligible_voters(requests_mock, monkeypatch):
    from apps.approvals import views
    cache.clear()
    requests_mock.post("https://api.brevo.com/v3/smtp/email", status_code=201, json={"messageId": "sent"})
    organizer = User.objects.create_user(username="email-organizer", email="organizer@example.test")
    voter = User.objects.create_user(username="email-voter", email="voter@example.test")
    partial = User.objects.create_user(username="email-partial", email="partial@example.test")
    fund = Fund.objects.create(name="Room supplies", target_kobo=10000, balance_kobo=10000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=3000)
    Membership.objects.create(fund=fund, user=voter, share_kobo=1000)
    Membership.objects.create(fund=fund, user=partial, share_kobo=1000)
    mark_paid(fund, voter, 1000)
    mark_paid(fund, partial, 999)
    monkeypatch.setattr(views, "_novac_bank_choices", lambda: [("bank-code", "Example Bank")])
    monkeypatch.setattr(views, "_verified_account_name", lambda bank_code, account_number: "Verified Member")
    client = Client()
    client.force_login(organizer)
    with transaction.atomic():
        response = client.post(f"/funds/{fund.pk}/requests/new/", {"amount_naira": "100.00", "purpose": "Room supplies <and> water", "destination_bank_code": "bank-code", "destination_account_number": "1234567890", "action": "submit_request", "verified_account_name": "Verified Member"})
        assert response.status_code == 302
        assert requests_mock.call_count == 0
    payload = requests_mock.last_request.json()
    item = SpendingRequest.objects.get(fund=fund)
    assert requests_mock.last_request.url == "https://api.brevo.com/v3/smtp/email"
    assert requests_mock.last_request.headers["api-key"] == "test-key"
    assert payload["sender"] == {"email": "open-purse@example.test", "name": "Open Purse"}
    assert payload["to"] == [{"email": "voter@example.test"}]
    assert "htmlContent" in payload and "textContent" in payload
    assert "₦100.00" in payload["textContent"]
    assert "Room supplies <and> water" in payload["textContent"]
    assert "Room supplies &lt;and&gt; water" in payload["htmlContent"]
    assert "1234567890" not in payload["htmlContent"] + payload["textContent"]
    assert f"https://purse.example.test/requests/{item.pk}/" in payload["textContent"]


@pytest.mark.django_db(transaction=True)
@override_settings(BREVO_API_KEY="test-key-secret", MAIL_FROM="open-purse@example.test", SITE_BASE_URL="https://purse.example.test")
def test_brevo_failure_does_not_break_request_or_log_secret(requests_mock, monkeypatch, caplog):
    from apps.approvals import views
    cache.clear()
    requests_mock.post("https://api.brevo.com/v3/smtp/email", status_code=401, json={"message": "invalid API key test-key-secret"})
    organizer = User.objects.create_user(username="failure-organizer")
    voter = User.objects.create_user(username="failure-voter", email="voter@example.test")
    fund = Fund.objects.create(name="Failure fund", target_kobo=10000, balance_kobo=10000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=3000)
    Membership.objects.create(fund=fund, user=voter, share_kobo=1000)
    mark_paid(fund, voter, 1000)
    monkeypatch.setattr(views, "_novac_bank_choices", lambda: [("bank-code", "Example Bank")])
    monkeypatch.setattr(views, "_verified_account_name", lambda bank_code, account_number: "Verified")
    client = Client()
    client.force_login(organizer)
    response = client.post(f"/funds/{fund.pk}/requests/new/", {"amount_naira": "100", "purpose": "A confidential reason", "destination_bank_code": "bank-code", "destination_account_number": "1234567890", "action": "submit_request", "verified_account_name": "Verified"})
    assert response.status_code == 302
    assert SpendingRequest.objects.filter(fund=fund).exists()
    assert "status=401" in caplog.text
    assert "test-key-secret" not in caplog.text
    assert "A confidential reason" not in caplog.text


@pytest.mark.django_db(transaction=True)
@override_settings(BREVO_API_KEY="", MAIL_FROM="")
def test_missing_key_prints_email_and_skips_http(capsys, requests_mock):
    user = User.objects.create_user(username="console-user", email="console@example.test")
    assert send_notification("test", [user], {"event_id": "console-test", "fund_name": "Test fund", "heading": "Test notice"})
    assert requests_mock.call_count == 0
    assert "console@example.test" in capsys.readouterr().out


@pytest.mark.django_db(transaction=True)
@override_settings(BREVO_API_KEY="test-key", MAIL_FROM="open-purse@example.test", SITE_BASE_URL="https://purse.example.test", DEBUG=True, PAYMENT_PROVIDER="fake")
def test_rejection_vote_and_simulated_payout_notifications_exclude_actor(requests_mock):
    cache.clear()
    requests_mock.post("https://api.brevo.com/v3/smtp/email", status_code=201, json={"messageId": "sent"})
    organizer = User.objects.create_user(username="event-organizer", email="organizer@example.test")
    voter = User.objects.create_user(username="event-voter", email="voter@example.test")
    other = User.objects.create_user(username="event-other", email="other@example.test")
    fund = Fund.objects.create(name="Event fund", target_kobo=5000, balance_kobo=3000, admin=organizer)
    for user in (organizer, voter, other):
        Membership.objects.create(fund=fund, user=user, share_kobo=1000)
    mark_paid(fund, voter, 1000)
    mark_paid(fund, other, 1000)
    rejected = create_request(fund_id=fund.pk, requester=organizer, amount_kobo=300, purpose="Equipment", event_recorder=get_event_recorder())
    requests_mock.reset_mock()
    cast_approval(request_id=rejected.pk, approver=voter, approved=False, event_recorder=get_event_recorder())
    rejected_recipients = [req.json()["to"][0]["email"] for req in requests_mock.request_history]
    assert "organizer@example.test" in rejected_recipients and "other@example.test" in rejected_recipients
    assert "voter@example.test" not in rejected_recipients
    assert any("vote" in req.json()["subject"].lower() for req in requests_mock.request_history)
    cache.clear()
    requests_mock.reset_mock()
    approved = create_request(fund_id=fund.pk, requester=organizer, amount_kobo=300, purpose="Equipment", event_recorder=get_event_recorder())
    requests_mock.reset_mock()
    cast_approval(request_id=approved.pk, approver=other, event_recorder=get_event_recorder())
    requests_mock.reset_mock()
    cast_approval(request_id=approved.pk, approver=voter, event_recorder=get_event_recorder())
    notices = [req.json() for req in requests_mock.request_history]
    assert len(notices) == 5
    assert all(req["to"][0]["email"] in {"organizer@example.test", "other@example.test"} for req in notices)
    assert all(req["to"] != [{"email": "voter@example.test"}] for req in notices)
    assert any("approved" in req["subject"].lower() for req in notices)
    payout_notice = next(req for req in notices if "Payout" in req["subject"])
    assert "SIMULATED" in payout_notice["htmlContent"]
    assert "simulated" in payout_notice["textContent"].lower()


@pytest.mark.django_db(transaction=True)
@override_settings(BREVO_API_KEY="test-key", MAIL_FROM="open-purse@example.test", SITE_BASE_URL="https://purse.example.test")
def test_payment_received_emails_organizer_but_not_payer(requests_mock):
    cache.clear()
    requests_mock.post("https://api.brevo.com/v3/smtp/email", status_code=201, json={"messageId": "sent"})
    organizer = User.objects.create_user(username="payment-organizer", email="organizer@example.test")
    payer = User.objects.create_user(username="payment-payer", email="payer@example.test")
    fund = Fund.objects.create(name="Payment fund", target_kobo=100000, balance_kobo=0, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=50000)
    Membership.objects.create(fund=fund, user=payer, share_kobo=50000)
    payment = Payment.objects.create(fund=fund, user=payer, amount_kobo=12500, reference="payment-notice", status=Payment.Status.PENDING)
    from apps.payments.services import confirm_payment
    confirm_payment(reference=payment.reference, amount_kobo=payment.amount_kobo, event_recorder=get_event_recorder())
    assert requests_mock.call_count == 1
    assert requests_mock.last_request.json()["to"] == [{"email": "organizer@example.test"}]
    requests_mock.reset_mock()
    payment2 = Payment.objects.create(fund=fund, user=organizer, amount_kobo=500, reference="organizer-payment", status=Payment.Status.PENDING)
    confirm_payment(reference=payment2.reference, amount_kobo=payment2.amount_kobo, event_recorder=get_event_recorder())
    assert requests_mock.call_count == 0


@pytest.mark.django_db(transaction=True)
@override_settings(BREVO_API_KEY="test-key", MAIL_FROM="open-purse@example.test")
def test_duplicate_event_is_deduplicated_and_only_masked_account_is_sent(requests_mock):
    cache.clear()
    requests_mock.post("https://api.brevo.com/v3/smtp/email", status_code=201, json={"messageId": "sent"})
    user = User.objects.create_user(username="dedup-user", email="dedup@example.test")
    context = {"event_id": "stable-event", "fund_name": "Mask test", "destination": "Bank · ••••7890", "reason": "A reason"}
    assert send_notification("request_filed", [user], context)
    assert send_notification("request_filed", [user], context)
    assert requests_mock.call_count == 1
    assert "1234567890" not in requests_mock.last_request.text


@pytest.mark.django_db(transaction=True)
@override_settings(BREVO_API_KEY="test-key", MAIL_FROM="open-purse@example.test")
def test_rollback_does_not_send_request_email(requests_mock):
    cache.clear()
    requests_mock.post("https://api.brevo.com/v3/smtp/email", status_code=201)
    organizer = User.objects.create_user(username="rollback-owner")
    voter = User.objects.create_user(username="rollback-voter", email="rollback@example.test")
    fund = Fund.objects.create(name="Rollback", target_kobo=1000, balance_kobo=1000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=500)
    Membership.objects.create(fund=fund, user=voter, share_kobo=500)
    mark_paid(fund, voter, 500)
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            create_request(fund_id=fund.pk, requester=organizer, amount_kobo=100, purpose="Rollback request", event_recorder=get_event_recorder())
            raise RuntimeError("rollback")
    assert requests_mock.call_count == 0

@pytest.mark.django_db(transaction=True)
@override_settings(BREVO_API_KEY="test-key", MAIL_FROM="open-purse@example.test", DEBUG=True, PAYMENT_PROVIDER="fake")
def test_payout_failure_notifies_organizer_only(requests_mock, monkeypatch):
    from apps.payments.providers.fake import FakeProvider
    cache.clear()
    requests_mock.post("https://api.brevo.com/v3/smtp/email", status_code=201, json={"messageId": "sent"})
    organizer = User.objects.create_user(username="failed-payout-owner", email="owner@example.test")
    voter = User.objects.create_user(username="failed-payout-voter", email="actor@example.test")
    fund = Fund.objects.create(name="Failed payout", target_kobo=1000, balance_kobo=1000, admin=organizer)
    Membership.objects.create(fund=fund, user=organizer, share_kobo=500)
    Membership.objects.create(fund=fund, user=voter, share_kobo=500)
    item = SpendingRequest.objects.create(fund=fund, requester=organizer, amount_kobo=100, purpose="A purpose", status=SpendingRequest.Status.APPROVED)
    monkeypatch.setattr(FakeProvider, "send_payout", lambda *args, **kwargs: {"status": "failed"})
    execute_payout(request_id=item.pk, event_recorder=get_event_recorder(), actor_id=voter.pk)
    assert requests_mock.call_count == 1
    payload = requests_mock.last_request.json()
    assert payload["to"] == [{"email": "owner@example.test"}]
    assert "failed" in payload["subject"].lower()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("failure", ["bad-request", "timeout"])
@override_settings(BREVO_API_KEY="test-api-secret", MAIL_FROM="open-purse@example.test")
def test_brevo_400_and_timeout_are_best_effort_and_redacted(requests_mock, caplog, failure):
    import requests
    cache.clear()
    user = User.objects.create_user(username=f"error-{failure}", email=f"{failure}@example.test")
    if failure == "bad-request":
        requests_mock.post("https://api.brevo.com/v3/smtp/email", status_code=400, text="Bad request test-api-secret")
    else:
        requests_mock.post("https://api.brevo.com/v3/smtp/email", exc=requests.Timeout("test-api-secret"))
    assert not send_notification("test", [user], {"event_id": f"error-{failure}", "fund_name": "Safe", "heading": "Test"})
    assert "test-api-secret" not in caplog.text
    assert "A test email" not in caplog.text
    assert "status=400" in caplog.text if failure == "bad-request" else "status=timeout" in caplog.text
