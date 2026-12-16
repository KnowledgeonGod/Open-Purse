from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from apps.core.forms import NairaAmountField
from apps.core.money import kobo_to_naira, naira_to_kobo


@pytest.mark.parametrize(
    ("value", "expected"),
    [("100", 10000), ("100.5", 10050), ("100.55", 10055)],
)
def test_naira_to_kobo_decimal_inputs(value, expected):
    assert naira_to_kobo(value) == expected


@pytest.mark.parametrize("value", ["0", "0.001", "abc", "-5", "100000000000000000000000000000000000"])
def test_naira_to_kobo_rejects_invalid_and_out_of_range_values(value):
    with pytest.raises(ValueError):
        naira_to_kobo(value)


def test_decimal_money_field_converts_to_kobo_and_sets_browser_constraints():
    field = NairaAmountField()
    assert field.clean("100.55") == 10055
    assert field.widget.attrs["step"] == "0.01"
    assert str(field.widget.attrs["min"]) == "100"
    assert str(field.widget.attrs["max"]) == "1000000"
    with pytest.raises(ValidationError):
        field.clean("0.001")


def test_kobo_to_naira_uses_decimal():
    assert kobo_to_naira(1234567) == Decimal("12345.67")
