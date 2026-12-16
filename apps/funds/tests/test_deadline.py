from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.utils import timezone

from apps.funds.forms import FundForm
from apps.funds.models import Fund, Membership
from apps.payments.models import Payment
from apps.payments.services import confirm_payment, initiate_payment, verify_and_confirm_payment

User = get_user_model()


def fund_form_data(deadline=""):
    return {
        "name": "Deadline fund",
        "category": Fund.Category.OTHER,
        "target_naira": "1000.00",
        "member_cap": "8",
        "deadline": deadline,
    }


@pytest.mark.django_db
def test_deadline_datetime_local_form_accepts_future_lagos_time():
    local_future = timezone.localtime(timezone.now() + timedelta(days=1)).replace(second=0, microsecond=0)
    form = FundForm(data=fund_form_data(local_future.strftime("%Y-%m-%dT%H:%M")))
    assert form.is_valid(), form.errors
    assert timezone.is_aware(form.cleaned_data["deadline"])
    assert form.fields["deadline"].widget.input_type == "datetime-local"
    assert form.fields["deadline"].help_text == "When should contributions close?"
    assert timezone.localtime(form.cleaned_data["deadline"]).utcoffset() == timedelta(hours=1)


@pytest.mark.django_db
def test_deadline_must_be_future_and_is_optional():
    local_past = timezone.localtime(timezone.now() - timedelta(days=1)).replace(second=0, microsecond=0)
    past_form = FundForm(data=fund_form_data(local_past.strftime("%Y-%m-%dT%H:%M")))
    assert not past_form.is_valid()
    assert "future" in str(past_form.errors["deadline"]).lower()

    empty_form = FundForm(data=fund_form_data())
    assert empty_form.is_valid(), empty_form.errors
    assert empty_form.cleaned_data["deadline"] is None


@pytest.mark.django_db
def test_fund_detail_formats_deadline_and_marks_closed(client):
    owner = User.objects.create_user(username="deadline-owner")
    deadline = datetime(2020, 12, 18, 17, 0, tzinfo=ZoneInfo("Africa/Lagos"))
    fund = Fund.objects.create(name="Closed fund", purpose="Past deadline", target_kobo=100000, admin=owner, deadline=deadline)
    Membership.objects.create(fund=fund, user=owner, share_kobo=100000)
    client = Client()
    client.force_login(owner)
    response = client.get(f"/funds/{fund.pk}/")
    assert response.status_code == 200
    assert b"Closed" in response.content
    assert b"Fri 18 Dec 2020, 5:00 PM" in response.content


@pytest.mark.django_db
@override_settings(DEBUG=True, PAYMENT_PROVIDER="fake")
def test_deadline_blocks_new_payments_but_allows_started_payment_to_settle(settings):
    settings.DEBUG = True
    user = User.objects.create_user(username="deadline-payer")
    fund = Fund.objects.create(
        name="Timed fund", purpose="Purpose", target_kobo=100000, admin=user,
        deadline=timezone.now() + timedelta(hours=1),
    )
    Membership.objects.create(fund=fund, user=user, share_kobo=100000)
    payment = initiate_payment(fund_id=fund.pk, user=user, amount_kobo=10000)

    fund.deadline = timezone.now() - timedelta(seconds=1)
    fund.save(update_fields=["deadline"])
    with pytest.raises(ValueError, match="closed"):
        initiate_payment(fund_id=fund.pk, user=user, amount_kobo=10000)
    assert Payment.objects.filter(fund=fund).count() == 1

    verify_and_confirm_payment(reference=payment.reference, event_recorder=__import__("apps.core.events", fromlist=["get_event_recorder"]).get_event_recorder())
    fund.refresh_from_db()
    assert fund.balance_kobo == 10000

