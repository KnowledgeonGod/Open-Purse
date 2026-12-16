from django import forms
from decimal import Decimal

from apps.core.forms import NairaAmountField
from apps.core.money import MAX_NAIRA


class ContributionForm(forms.Form):
    amount_naira = NairaAmountField()

    def __init__(self, *args, min_value=Decimal("100"), max_value=MAX_NAIRA, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["amount_naira"]
        field.min_value = min_value
        field.max_value = max_value
        field.widget.attrs.update({"min": str(min_value), "max": str(max_value)})


class CustomerNameForm(forms.Form):
    first_name = forms.CharField(max_length=150, label="First name")
    last_name = forms.CharField(max_length=150, label="Last name")
