from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PaymentResult:
    reference: str
    checkout_url: str
    provider_reference: str = ""


class PaymentProvider(ABC):
    @abstractmethod
    def create_payment(self, *, reference: str, amount_kobo: int, email: str, first_name: str = "", last_name: str = "", currency: str = "NGN", callback_url: str | None = None) -> PaymentResult: ...

    @abstractmethod
    def verify_payment(self, *, reference: str, amount_kobo: int, currency: str) -> dict[str, Any]: ...

    @abstractmethod
    def send_payout(self, *, reference: str, amount_kobo: int, account: dict[str, str]) -> dict[str, Any]: ...

    @abstractmethod
    def parse_webhook(self, *, body: bytes): ...
