import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from apps.funds.models import Fund, Membership
from apps.ledger.models import LedgerEntry
from apps.ledger.services import append_entry, verify_chain


@pytest.mark.django_db
def test_verify_chain_detects_tampering():
    user = get_user_model().objects.create_user(username="owner")
    fund = Fund.objects.create(name="F", purpose="P", target_kobo=1000, admin=user)
    append_entry(fund=fund, event_type="example", payload={"amount": 10})
    assert verify_chain(fund) == (True, None)
    LedgerEntry.objects.filter(fund=fund).update(payload={"amount": 11})
    assert verify_chain(fund) == (False, 1)


@pytest.mark.django_db
def test_ledger_page_and_csv_permissions():
    owner = get_user_model().objects.create_user(username="owner")
    member = get_user_model().objects.create_user(username="member")
    stranger = get_user_model().objects.create_user(username="stranger")
    fund = Fund.objects.create(name="Purse", purpose="P", target_kobo=1000, admin=owner)
    private = fund
    Membership.objects.create(fund=private, user=member)
    client = Client()
    assert client.get(f"/funds/{fund.pk}/ledger/").status_code == 404
    client.force_login(owner)
    assert client.get(f"/funds/{fund.pk}/ledger/").status_code == 404
    client.force_login(member)
    assert client.get(f"/funds/{private.pk}/ledger/").status_code == 200
    assert client.get(f"/funds/{private.pk}/statement.csv").status_code == 200
    append_entry(fund=private, event_type="payment_received", payload={"amount_kobo": 1234567, "reference": "internal-ref"})
    statement = client.get(f"/funds/{private.pk}/statement.csv").content.decode()
    assert "Amount (₦)" in statement
    assert "12,345.67" in statement
    client.force_login(stranger)
    assert client.get(f"/funds/{private.pk}/statement.csv").status_code == 404
