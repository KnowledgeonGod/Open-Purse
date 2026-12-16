from django import forms

from apps.core.forms import NairaAmountField


class SpendingRequestForm(forms.Form):
    amount_naira = NairaAmountField()
    purpose = forms.CharField(max_length=1000, widget=forms.Textarea)
    destination_bank_code = forms.ChoiceField(label="Bank", choices=(), help_text="Choose the recipient's bank, then verify the account number with Novac.")
    destination_account_number = forms.CharField(max_length=34, label="Account number", widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off"}))

    def __init__(self, *args, bank_choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["destination_bank_code"].choices = [("", "Choose a bank"), *bank_choices]
