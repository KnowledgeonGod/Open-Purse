from typing import Any

from .base import PaymentProvider, PaymentResult


class FakeProvider(PaymentProvider):
    """Offline provider for local development and tests only."""

    def create_payment(self, *, reference: str, amount_kobo: int, email: str, first_name: str = "", last_name: str = "", currency: str = "NGN", callback_url: str | None = None) -> PaymentResult:
        return PaymentResult(reference, f"/payments/demo/{reference}/", reference)

    def verify_payment(self, *, reference: str, amount_kobo: int, currency: str) -> dict[str, Any]:
        return {"reference": reference, "amount_kobo": amount_kobo, "currency": currency, "status": "success"}

    def send_payout(self, *, reference: str, amount_kobo: int, account: dict[str, str]) -> dict[str, Any]:
        return {"reference": reference, "status": "success", "simulated": True}

    def parse_webhook(self, *, body: bytes):
        return None
