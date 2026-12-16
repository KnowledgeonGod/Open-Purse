from io import StringIO
from unittest.mock import Mock

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.conf import settings
from django.db import connection

from apps.funds.models import Fund
from apps.core.context_processors import demo_mode
from apps.payments.models import Payment
from apps.payments.providers.base import PaymentResult
from apps.payments.services import initiate_payment


User = get_user_model()


@pytest.mark.parametrize("provider", ["fake", "novac"])
def test_test_mode_context_identifies_payment_provider(settings, provider):
    settings.NOVAC_ENV = "test"
    settings.PAYMENT_PROVIDER = provider
    context = demo_mode(None)
    assert context["novac_test_mode"] is True
    assert context["payment_provider"] == provider


@pytest.mark.parametrize(
    ("provider", "expected_banner"),
    [
        ("novac", "Novac test mode: test payments, simulated payouts"),
        ("fake", "TEST MODE: payments and payouts are simulated for local development."),
    ],
)
@pytest.mark.django_db
def test_test_mode_banner_matches_provider(settings, client, provider, expected_banner):
    settings.DEBUG = True
    settings.NOVAC_ENV = "test"
    settings.PAYMENT_PROVIDER = provider
    response = client.get("/accounts/login/")
    assert response.status_code == 200
    assert expected_banner.encode() in response.content


@pytest.mark.django_db
def test_fund_and_initiated_payment_use_model_defaults_with_mocked_provider(monkeypatch):
    user = User.objects.create_user(username="defaults-user")
    fund = Fund.objects.create(name="Defaults", purpose="Regression", target_kobo=100_000, admin=user)
    assert fund.balance_kobo == 0
    assert fund.reversal_deficit_kobo == 0

    provider = Mock()
    provider.create_payment.side_effect = lambda **kwargs: PaymentResult(
        reference=kwargs["reference"],
        checkout_url="https://checkout.novacpayment.com/test",
        provider_reference=kwargs["reference"],
    )
    monkeypatch.setattr("apps.payments.services.get_provider", lambda: provider)

    payment = initiate_payment(fund_id=fund.pk, user=user, amount_kobo=10_000)

    assert payment.status == Payment.Status.PENDING
    assert payment.failure_reason == ""
    assert payment.amount_kobo == 10_000
    provider.create_payment.assert_called_once()


@pytest.mark.django_db
def test_pytest_database_is_isolated_sqlite_and_makemigrations_is_clean():
    assert connection.vendor == "sqlite"
    configured_test_db = settings.DATABASES["default"]["NAME"]
    assert configured_test_db.startswith("file:memorydb")
    assert "mode=memory" in configured_test_db
    output = StringIO()
    call_command("makemigrations", "--check", "--dry-run", stdout=output, verbosity=1)
    assert "No changes detected" in output.getvalue()
