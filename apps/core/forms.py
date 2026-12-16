from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from .money import MAX_NAIRA, naira_to_kobo


class NairaAmountField(forms.DecimalField):
    def __init__(self, *, min_value=Decimal(100), label="Amount (₦)", **kwargs):
        super().__init__(
            max_digits=10,
            decimal_places=2,
            min_value=min_value,
            max_value=MAX_NAIRA,
            label=label,
            widget=forms.NumberInput(attrs={"step": "0.01", "min": str(min_value), "max": str(MAX_NAIRA)}),
            **kwargs,
        )

    def clean(self, value):
        amount = super().clean(value)
        try:
            return naira_to_kobo(amount)
        except ValueError as exc:
            raise ValidationError(str(exc), code="invalid") from exc
