import json
import logging
from decimal import Decimal

import pytest
import requests
from django.contrib.auth import get_user_model
from django.test import Client, override_settings

from apps.core.events import get_event_recorder
from apps.approvals.models import SpendingRequest
from apps.approvals.services import execute_payout
from apps.funds.models import Fund, Membership
from apps.ledger.models import LedgerEntry
from apps.payments.models import Payment, WebhookEvent
from apps.payments.providers.amounts import kobo_to_novac_amount, novac_amount_to_kobo
from apps.payments.providers.novac import NovacNetworkError, NovacProvider, NovacProviderError
from apps.payments.services import confirm_payment, initiate_payment, verify_and_confirm_payment

User = get_user_model()
API = "https://api.novacpayment.com"


def novac_mode(settings):
    settings.DEBUG = True
    settings.PAYMENT_PROVIDER = "novac"
    settings.NOVAC_ENV = "test"
    settings.NOVAC_PUBLIC_KEY = ""
    settings.SITE_BASE_URL = "http://127.0.0.1:8000"
    settings.NOVAC_WEBHOOK_ALLOWED_IPS = []
    settings.NOVAC_TRUSTED_PROXY_IPS = []
    settings.NOVAC_TRUSTED_PROXY_HOPS = 0


def verified_payload(reference, *, amount=100, currency="NGN", status="successful", domain="test"):
    return {"status": True, "data": {"transactionReference": reference, "amount": amount, "currency": currency, "status": status, "domain": domain}}


@pytest.mark.parametrize(("naira", "kobo"), [("100", 10000), ("100.5", 10050), ("100.55", 10055)])
def test_novac_amount_conversions_are_decimal(naira, kobo):
    assert kobo_to_novac_amount(kobo) == Decimal(naira).quantize(Decimal("0.01"))
    assert novac_amount_to_kobo(naira) == kobo


@pytest.mark.parametrize("amount", ["not-a-number", "1.001", "-1", "NaN"])
def test_novac_amount_parser_rejects_invalid_values(amount):
    with pytest.raises(ValueError):
        novac_amount_to_kobo(amount)


@pytest.mark.django_db
@override_settings(DEBUG=True, PAYMENT_PROVIDER="fake")
def test_fake_payment_credit_is_idempotent_and_checks_amount():
    user = User.objects.create_user(username="member", password="secret123")
    fund = Fund.objects.create(name="Trip", purpose="Bus", target_kobo=100000, admin=user)
    Membership.objects.create(fund=fund, user=user)
    payment = initiate_payment(fund_id=fund.pk, user=user, amount_kobo=2500)
    with pytest.raises(ValueError):
        confirm_payment(reference=payment.reference, amount_kobo=2400, event_recorder=get_event_recorder())
    confirm_payment(reference=payment.reference, amount_kobo=2500, event_recorder=get_event_recorder())
    confirm_payment(reference=payment.reference, amount_kobo=2500, event_recorder=get_event_recorder())
    fund.refresh_from_db()
    assert fund.balance_kobo == 2500
    assert LedgerEntry.objects.filter(fund=fund, event_type="payment_received", payload__reference=payment.reference).count() == 1


@pytest.mark.django_db
def test_novac_checkout_initialization_uses_documented_fields_and_local_callback(settings, requests_mock):
    novac_mode(settings)
    user = User.objects.create_user(username="payer", first_name="Pay", last_name="Er", email="payer@example.test")
    fund = Fund.objects.create(name="F", purpose="P", target_kobo=100000, admin=user)
    Membership.objects.create(fund=fund, user=user)
    reference = "op-mock-reference-0001"
    checkout_url = f"https://checkout.novacpayment.com/payments?reference={reference}"
    requests_mock.post(API + "/api/v1/initiate", json={"status": True, "data": {"transactionReference": reference, "paymentRedirectUrl": checkout_url}})

    payment = Payment.objects.create(fund=fund, user=user, amount_kobo=10000, reference=reference, status=Payment.Status.INITIATED)
    result = NovacProvider().create_payment(
        reference=payment.reference,
        amount_kobo=payment.amount_kobo,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        callback_url="http://127.0.0.1:8000/payments/callback/",
    )
    request = requests_mock.last_request
    payload = request.json()
    assert request.method == "POST"
    assert payload["transactionReference"] == payment.reference
    assert Decimal(str(payload["amount"])) == Decimal("100.00")
    assert payload["currency"] == "NGN"
    assert json.loads(payload["metaData"]) == {"source": "open-purse"}
    assert payload["redirectUrl"] == "http://127.0.0.1:8000/payments/callback/"
    assert payload["checkoutCustomerData"]["email"] == user.email
    assert payload["checkoutCustomerData"]["firstName"] == "Pay"
    assert payload["checkoutCustomerData"]["lastName"] == "Er"
    assert result.checkout_url == checkout_url


@pytest.mark.django_db
def test_missing_names_are_collected_saved_and_then_checkout_continues(settings, requests_mock, client):
    novac_mode(settings)
    user = User.objects.create_user(username="name-payer", email="name@example.test")
    fund = Fund.objects.create(name="Names", purpose="P", target_kobo=100000, admin=user)
    Membership.objects.create(fund=fund, user=user)
    checkout_url = "https://checkout.novacpayment.com/pay/name-test"
    requests_mock.post(
        API + "/api/v1/initiate",
        text=lambda request, context: json.dumps({
            "status": True,
            "data": {"transactionReference": request.json()["transactionReference"], "paymentRedirectUrl": checkout_url},
        }),
    )
    client.force_login(user)

    response = client.post(f"/payments/initiate/{fund.pk}/", {"amount_naira": "100"})
    assert response.status_code == 302
    assert response["Location"] == "/payments/customer-details/"
    assert requests_mock.call_count == 0
    form_page = client.get(response["Location"])
    assert form_page.status_code == 200
    assert b"First name" in form_page.content
    assert b"Last name" in form_page.content

    response = client.post(response["Location"], {"first_name": "First", "last_name": "Last"})
    assert response.status_code == 302
    assert response["Location"] == checkout_url
    request_body = requests_mock.last_request.json()
    assert request_body["checkoutCustomerData"]["firstName"] == "First"
    assert request_body["checkoutCustomerData"]["lastName"] == "Last"
    user.refresh_from_db()
    assert user.first_name == "First"
    assert user.last_name == "Last"


@pytest.mark.django_db
def test_checkout_validation_error_is_generic_to_user_and_specific_in_logs(settings, requests_mock, client, caplog):
    novac_mode(settings)
    user = User.objects.create_user(username="error-payer", first_name="Pay", last_name="Er", email="error@example.test")
    fund = Fund.objects.create(name="Error", purpose="P", target_kobo=100000, admin=user)
    Membership.objects.create(fund=fund, user=user)
    requests_mock.post(API + "/api/v1/initiate", status_code=400, json={"status": False, "errors": {"CheckoutCustomerData.LastName": ["Lastname is required"]}})
    client.force_login(user)

    with caplog.at_level(logging.WARNING, logger="open_purse.novac"):
        response = client.post(f"/payments/initiate/{fund.pk}/", {"amount_naira": "100"}, follow=True)

    assert response.status_code == 200
    assert b"Novac could not start checkout. Please try again later." in response.content
    assert b'class="message-banner error"' in response.content
    assert b'name="amount_naira"' in response.content
    assert b'value="100.00"' in response.content
    assert "CheckoutCustomerData.LastName" in caplog.text
    assert "Lastname is required" in caplog.text
    assert "status_code=400" in caplog.text
    assert Payment.objects.get(fund=fund).failure_reason == "Novac rejected checkout initialization."


@pytest.mark.django_db
def test_successful_pay_now_redirects_to_novac_checkout(settings, requests_mock, client):
    novac_mode(settings)
    user = User.objects.create_user(username="success-payer", first_name="First", last_name="Last", email="success@example.test")
    fund = Fund.objects.create(name="Success", purpose="P", target_kobo=100000, admin=user)
    Membership.objects.create(fund=fund, user=user)
    checkout_url = "https://checkout.novacpayment.com/pay/success-test"
    requests_mock.post(
        API + "/api/v1/initiate",
        text=lambda request, context: json.dumps({
            "status": True,
            "data": {"transactionReference": request.json()["transactionReference"], "paymentRedirectUrl": checkout_url},
        }),
    )
    client.force_login(user)

    response = client.post(f"/payments/initiate/{fund.pk}/", {"amount_naira": "100"})

    assert response.status_code == 302
    assert response["Location"] == checkout_url
    payload = requests_mock.last_request.json()
    assert payload["checkoutCustomerData"]["firstName"] == "First"
    assert payload["checkoutCustomerData"]["lastName"] == "Last"


@pytest.mark.django_db
def test_novac_test_checkout_and_verification_are_available_with_debug_off(settings, requests_mock, client):
    novac_mode(settings)
    settings.DEBUG = False
    settings.NOVAC_PUBLIC_KEY = "test-public-key-for-test"
    user = User.objects.create_user(username="test-mode-payer", first_name="Test", last_name="Payer", email="test-mode@example.test")
    fund = Fund.objects.create(name="Test mode", purpose="P", target_kobo=100000, admin=user)
    Membership.objects.create(fund=fund, user=user)
    checkout_url = "https://checkout.novacpayment.com/pay/test-mode"
    requests_mock.post(
        API + "/api/v1/initiate",
        text=lambda request, context: json.dumps({"status": True, "data": {"transactionReference": request.json()["transactionReference"], "paymentRedirectUrl": checkout_url}}),
    )
    client.force_login(user)
    response = client.post(f"/payments/initiate/{fund.pk}/", {"amount_naira": "100"})
    assert response.status_code == 302
    assert response["Location"] == checkout_url
    assert requests_mock.last_request.headers["Authorization"] == "Bearer test-public-key-for-test"
    payment = Payment.objects.get(fund=fund)
    assert payment.status == Payment.Status.PENDING

    requests_mock.get(API + f"/api/v1/checkout/{payment.reference}/verify", json={
        "status": True,
        "data": {"transactionReference": payment.reference, "amount": 100, "currency": "NGN", "status": "successful", "domain": "test"},
    })
    confirmed = verify_and_confirm_payment(reference=payment.reference, event_recorder=get_event_recorder())
    assert confirmed.status == Payment.Status.SUCCESS
    fund.refresh_from_db()
    assert fund.balance_kobo == 10000


@pytest.mark.django_db
def test_invalid_payment_amount_message_is_banner_and_amount_is_retained(settings, client):
    novac_mode(settings)
    user = User.objects.create_user(username="invalid-payer", first_name="First", last_name="Last", email="invalid@example.test")
    fund = Fund.objects.create(name="Invalid", purpose="P", target_kobo=100000, admin=user)
    Membership.objects.create(fund=fund, user=user)
    client.force_login(user)

    response = client.post(f"/payments/initiate/{fund.pk}/", {"amount_naira": "abc"}, follow=True)

    assert response.status_code == 200
    assert b'class="message-banner error"' in response.content
    assert b'name="amount_naira"' in response.content
    assert b'value="abc"' in response.content


@pytest.mark.django_db
def test_novac_initialization_rejects_provider_error_and_malformed_response(settings, requests_mock, caplog):
    novac_mode(settings)
    provider = NovacProvider()
    requests_mock.post(API + "/api/v1/initiate", status_code=400, json={"status": False, "errors": {"CheckoutCustomerData.FirstName": ["Firstname is required"]}, "message": "private provider detail"})
    with caplog.at_level(logging.WARNING, logger="open_purse.novac"):
        with pytest.raises(NovacProviderError, match="did not accept"):
            provider.create_payment(reference="OPreference123456", amount_kobo=10000, email="payer@example.test", first_name="Pay", last_name="Er")
    assert "status_code=400" in caplog.text
    assert "CheckoutCustomerData.FirstName" in caplog.text
    assert "Firstname is required" in caplog.text
    assert "private provider detail" not in caplog.text
    requests_mock.reset()
    requests_mock.post(API + "/api/v1/initiate", text="not-json", status_code=200, headers={"Content-Type": "application/json"})
    with pytest.raises(NovacProviderError, match="unreadable"):
        provider.create_payment(reference="OPreference123456", amount_kobo=10000, email="payer@example.test", first_name="Pay", last_name="Er")


@pytest.mark.django_db
def test_novac_timeout_retries_network_only_and_leaves_payment_reconcilable(settings, requests_mock):
    novac_mode(settings)
    user = User.objects.create_user(username="timeout-payer", first_name="Time", last_name="Out", email="timeout@example.test")
    fund = Fund.objects.create(name="Timeout", purpose="P", target_kobo=100000, admin=user)
    Membership.objects.create(fund=fund, user=user)
    requests_mock.post(API + "/api/v1/initiate", exc=requests.Timeout)
    with pytest.raises(NovacNetworkError):
        initiate_payment(fund_id=fund.pk, user=user, amount_kobo=10000)
    payment = Payment.objects.get(fund=fund)
    assert payment.status == Payment.Status.PENDING
    assert payment.failure_reason
    assert requests_mock.call_count == 3


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("status", "expected"),
    [("pending", Payment.Status.PENDING), ("verification_pending", Payment.Status.PENDING), ("failed", Payment.Status.FAILED), ("abandoned", Payment.Status.FAILED)],
)
def test_verification_pending_and_failed_statuses(settings, requests_mock, status, expected):
    novac_mode(settings)
    user = User.objects.create_user(username=f"verify-{status}")
    fund = Fund.objects.create(name="Verify", purpose="P", target_kobo=100000, admin=user)
    payment = Payment.objects.create(fund=fund, user=user, amount_kobo=10000, reference=f"reference-{status}", status=Payment.Status.PENDING)
    requests_mock.get(API + f"/api/v1/checkout/{payment.reference}/verify", json=verified_payload(payment.reference, status=status))
    result = verify_and_confirm_payment(reference=payment.reference, event_recorder=get_event_recorder())
    assert result.status == expected
    fund.refresh_from_db()
    assert fund.balance_kobo == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    "verified",
    [
        {"transactionReference": "wrong", "amount": 100, "currency": "NGN", "status": "successful", "domain": "test"},
        {"transactionReference": "MATCH", "amount": 99, "currency": "NGN", "status": "successful", "domain": "test"},
        {"transactionReference": "MATCH", "amount": 100, "currency": "USD", "status": "successful", "domain": "test"},
        {"transactionReference": "MATCH", "amount": 100, "currency": "NGN", "status": "successful", "domain": "live"},
    ],
)
def test_verification_mismatches_never_credit(settings, requests_mock, verified):
    novac_mode(settings)
    user = User.objects.create_user(username="mismatch")
    fund = Fund.objects.create(name="Mismatch", purpose="P", target_kobo=100000, admin=user)
    payment = Payment.objects.create(fund=fund, user=user, amount_kobo=10000, reference="MATCH", status=Payment.Status.PENDING)
    requests_mock.get(API + f"/api/v1/checkout/{payment.reference}/verify", json={"status": True, "data": verified})
    with pytest.raises(NovacProviderError):
        verify_and_confirm_payment(reference=payment.reference, event_recorder=get_event_recorder())
    payment.refresh_from_db()
    fund.refresh_from_db()
    assert payment.status == Payment.Status.PENDING
    assert fund.balance_kobo == 0


@pytest.mark.django_db
def test_unknown_verification_reference_does_not_call_novac(settings, requests_mock):
    novac_mode(settings)
    with pytest.raises(Payment.DoesNotExist):
        verify_and_confirm_payment(reference="missing-reference", event_recorder=get_event_recorder())
    assert requests_mock.call_count == 0


@pytest.mark.django_db
def test_callback_ignores_return_status_and_does_not_credit_without_verified_success(settings, requests_mock, client):
    novac_mode(settings)
    user = User.objects.create_user(username="callback-user")
    fund = Fund.objects.create(name="Callback", purpose="P", target_kobo=100000, admin=user)
    payment = Payment.objects.create(fund=fund, user=user, amount_kobo=10000, reference="callback-ref", status=Payment.Status.PENDING)
    requests_mock.get(API + f"/api/v1/checkout/{payment.reference}/verify", json=verified_payload(payment.reference, status="pending"))
    response = client.get(f"/payments/callback/?reference={payment.reference}&status=successful")
    assert response.status_code == 200
    assert b"still being confirmed" in response.content
    payment.refresh_from_db()
    fund.refresh_from_db()
    assert payment.status == Payment.Status.PENDING
    assert fund.balance_kobo == 0


@pytest.mark.django_db
def test_webhook_is_untrusted_and_reverifies_before_credit(settings, requests_mock):
    novac_mode(settings)
    user = User.objects.create_user(username="webhook-user")
    fund = Fund.objects.create(name="Webhook", purpose="P", target_kobo=100000, admin=user)
    payment = Payment.objects.create(fund=fund, user=user, amount_kobo=2500, reference="webhook-ref", status=Payment.Status.PENDING)
    requests_mock.get(API + f"/api/v1/checkout/{payment.reference}/verify", json=verified_payload(payment.reference, amount=25))
    body = {"notify": "transaction", "notifyType": "successful", "data": {"id": 99, "transactionReference": payment.reference, "amount": 25, "currency": "NGN"}}
    response = Client().post("/payments/webhook/", json.dumps(body), content_type="application/json")
    assert response.status_code == 200
    payment.refresh_from_db()
    fund.refresh_from_db()
    assert payment.status == Payment.Status.SUCCESS
    assert fund.balance_kobo == 2500
    assert requests_mock.call_count == 1
    assert WebhookEvent.objects.count() == 1


@pytest.mark.django_db
def test_duplicate_webhook_is_ignored(settings, requests_mock):
    novac_mode(settings)
    user = User.objects.create_user(username="duplicate-webhook")
    fund = Fund.objects.create(name="Duplicates", purpose="P", target_kobo=100000, admin=user)
    payment = Payment.objects.create(fund=fund, user=user, amount_kobo=10000, reference="duplicate-ref", status=Payment.Status.PENDING)
    requests_mock.get(API + f"/api/v1/checkout/{payment.reference}/verify", json=verified_payload(payment.reference))
    body = {"notify": "transaction", "notifyType": "successful", "data": {"id": 100, "transactionReference": payment.reference}}
    client = Client()
    assert client.post("/payments/webhook/", json.dumps(body), content_type="application/json").status_code == 200
    duplicate = client.post("/payments/webhook/", json.dumps(body), content_type="application/json")
    assert duplicate.status_code == 200
    assert duplicate.json()["status"] == "duplicate"
    assert requests_mock.call_count == 1
    assert LedgerEntry.objects.filter(fund=fund, event_type="payment_received").count() == 1


@pytest.mark.django_db
def test_forged_webhook_for_unknown_payment_is_stored_but_never_verified_or_credited(settings, requests_mock):
    novac_mode(settings)
    body = {"notify": "transaction", "notifyType": "successful", "data": {"id": 101, "reference": "not-in-open-purse"}}
    response = Client().post("/payments/webhook/", json.dumps(body), content_type="application/json")
    assert response.status_code == 200
    assert WebhookEvent.objects.count() == 1
    assert WebhookEvent.objects.get().processed
    assert requests_mock.call_count == 0


@pytest.mark.django_db
def test_callback_and_webhook_race_credit_once(settings, requests_mock, client):
    novac_mode(settings)
    user = User.objects.create_user(username="race-user")
    fund = Fund.objects.create(name="Race", purpose="P", target_kobo=100000, admin=user)
    payment = Payment.objects.create(fund=fund, user=user, amount_kobo=10000, reference="race-ref", status=Payment.Status.PENDING)
    requests_mock.get(API + f"/api/v1/checkout/{payment.reference}/verify", json=verified_payload(payment.reference))
    assert client.get(f"/payments/callback/?reference={payment.reference}").status_code == 200
    body = {"notify": "transaction", "notifyType": "successful", "data": {"id": 102, "reference": payment.reference}}
    assert Client().post("/payments/webhook/", json.dumps(body), content_type="application/json").status_code == 200
    fund.refresh_from_db()
    assert fund.balance_kobo == 10000
    assert LedgerEntry.objects.filter(fund=fund, event_type="payment_received").count() == 1


@pytest.mark.django_db
def test_reversal_compensates_ledger_and_holds_new_contributions_until_deficit_paid(settings, requests_mock):
    novac_mode(settings)
    user = User.objects.create_user(username="reversal-user")
    fund = Fund.objects.create(name="Reversal", purpose="P", target_kobo=100000, balance_kobo=0, admin=user)
    payment = Payment.objects.create(fund=fund, user=user, amount_kobo=10000, reference="reverse-ref", status=Payment.Status.SUCCESS)
    requests_mock.get(API + f"/api/v1/checkout/{payment.reference}/verify", json=verified_payload(payment.reference, status="reversed"))
    result = verify_and_confirm_payment(reference=payment.reference, event_recorder=get_event_recorder())
    fund.refresh_from_db()
    assert result.status == Payment.Status.REVERSED
    assert fund.balance_kobo == 0
    assert fund.reversal_deficit_kobo == 10000
    assert LedgerEntry.objects.filter(fund=fund, event_type="payment_reversed").count() == 1
    next_payment = Payment.objects.create(fund=fund, user=user, amount_kobo=5000, reference="new-ref", status=Payment.Status.PENDING)
    confirm_payment(reference=next_payment.reference, amount_kobo=5000, event_recorder=get_event_recorder())
    fund.refresh_from_db()
    assert fund.reversal_deficit_kobo == 5000
    assert fund.balance_kobo == 0
    final_payment = Payment.objects.create(fund=fund, user=user, amount_kobo=5000, reference="final-ref", status=Payment.Status.PENDING)
    confirm_payment(reference=final_payment.reference, amount_kobo=5000, event_recorder=get_event_recorder())
    fund.refresh_from_db()
    assert fund.reversal_deficit_kobo == 0
    assert fund.balance_kobo == 0
    blocked_request = SpendingRequest.objects.create(fund=fund, requester=user, amount_kobo=1, purpose="Blocked by reversal deficit", status=SpendingRequest.Status.APPROVED)
    with pytest.raises(ValueError, match="insufficient"):
        execute_payout(request_id=blocked_request.pk, event_recorder=get_event_recorder())


@pytest.mark.django_db
def test_webhook_ip_allowlist_disabled_by_default_and_enforced_when_configured(settings):
    novac_mode(settings)
    body = json.dumps({"notify": "transaction", "notifyType": "failed", "data": {"id": 103, "reference": "unknown"}})
    client = Client()
    assert client.post("/payments/webhook/", body, content_type="application/json", REMOTE_ADDR="127.0.0.1").status_code == 200
    settings.NOVAC_WEBHOOK_ALLOWED_IPS = ["18.233.137.110/32"]
    spoofed_forwarded = client.post("/payments/webhook/", body, content_type="application/json", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="18.233.137.110")
    assert spoofed_forwarded.status_code == 403
    settings.NOVAC_TRUSTED_PROXY_HOPS = 1
    settings.NOVAC_TRUSTED_PROXY_IPS = ["10.0.0.1/32"]
    trusted_proxy = client.post("/payments/webhook/", body, content_type="application/json", REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="18.233.137.110")
    assert trusted_proxy.status_code == 200
    direct_spoof = client.post("/payments/webhook/", body, content_type="application/json", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="18.233.137.110")
    assert direct_spoof.status_code == 403


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_contribution_form_takes_naira_and_stores_kobo(client):
    user = User.objects.create_user(username="naira-contributor", password="pass12345")
    fund = Fund.objects.create(name="F", purpose="P", target_kobo=100000, admin=user)
    Membership.objects.create(fund=fund, user=user)
    client.force_login(user)
    response = client.post(f"/payments/initiate/{fund.pk}/", {"amount_naira": "100.55"})
    assert response.status_code == 302
    assert Payment.objects.get(fund=fund).amount_kobo == 10055
    response = client.post(f"/payments/initiate/{fund.pk}/", {"amount_naira": "100.001"})
    assert response.status_code == 302
    assert Payment.objects.filter(fund=fund).count() == 1
