from django import forms
from decimal import Decimal
from django.utils import timezone

from apps.core.forms import NairaAmountField

from .models import Fund


class FundForm(forms.ModelForm):
    target_naira = NairaAmountField(label="Target (₦)")
    member_cap = forms.IntegerField(min_value=1, max_value=100, initial=8, label="Roommate limit", help_text="Maximum invited members; the organizer does not count toward this limit.")
    deadline = forms.DateTimeField(
        required=False,
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        help_text="When should contributions close?",
    )

    def clean_deadline(self):
        deadline = self.cleaned_data["deadline"]
        if deadline and deadline <= timezone.now():
            raise forms.ValidationError("The deadline must be in the future.")
        return deadline

    class Meta:
        model = Fund
        fields = ("name", "category", "member_cap", "deadline", "target_naira")


class MemberShareForm(forms.Form):
    share_naira = NairaAmountField(min_value=Decimal("0.01"), label="Share (₦)")

