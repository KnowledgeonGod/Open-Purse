import json
import re
import time
import logging
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.urls import reverse

from .amounts import kobo_to_novac_amount, novac_amount_to_kobo
from .base import PaymentResult

API_BASE_URL = "https://api.novacpayment.com"
logger = logging.getLogger("open_purse.novac")


class NovacProviderError(RuntimeError):
    """Safe provider error; never includes Novac's raw response body."""


class NovacNetworkError(NovacProviderError):
    pass


@dataclass(frozen=True)
class WebhookNotification:
    event_id: str
    reference: str
    notify: str
    notify_type: str
    safe_payload: dict


def _authorization_header(api_key: str) -> str:
    # Novac's endpoint reference describes a Bearer token; its examples omit the word.
    return f"Bearer {api_key}"


def _safe_validation_errors(payload: dict, *, redact_messages: bool = False) -> str:
    errors = payload.get("errors")
    if not isinstance(errors, dict):
        return "{}"
    safe_errors = {}
    for field, messages in errors.items():
        field = str(field)
        if re.search(r"key|token|secret|authorization|password|credential", field, re.I):
            field = "[REDACTED_FIELD]"
        if not isinstance(messages, list):
            messages = [messages]
        safe_messages = []
        for message in messages:
            message = str(message)
            if redact_messages:
                safe_messages.append("[REDACTED]")
                continue
            message = re.sub(r"(?i)nc_(?:test|live)(?:pk|sk)_[A-Za-z0-9_-]+", "[REDACTED_KEY]", message)
            message = re.sub(r"(?i)Bearer\s+\S+", "Bearer [REDACTED]", message)
            message = re.sub(r"\b[^\s@]+@[^\s@]+\b", "[REDACTED_EMAIL]", message)
            message = re.sub(r"\b[A-Za-z0-9_-]{40,}\b", "[REDACTED_TOKEN]", message)
            safe_messages.append(message[:300])
        safe_errors[field[:100]] = safe_messages
    return json.dumps(safe_errors, sort_keys=True)


def _log_provider_failure(method: str, status_code, payload, *, sensitive: bool = False) -> None:
    logger.warning(
        "Novac rejected request method=%s status_code=%s validation_errors=%s",
        method,
        status_code,
        _safe_validation_errors(payload, redact_messages=sensitive) if isinstance(payload, dict) else "{}",
    )


def _request(method: str, path: str, *, key: str, sensitive: bool = False, **kwargs):
    headers = dict(kwargs.pop("headers", {}))
    headers["Authorization"] = _authorization_header(key)
    headers.setdefault("Content-Type", "application/json")
    last_error = None
    for attempt in range(3):
        try:
            response = requests.request(method, API_BASE_URL + path, headers=headers, timeout=10, **kwargs)
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(0.2 * (attempt + 1))
                continue
            raise NovacNetworkError("Novac is temporarily unreachable. Please try again shortly.") from None
        try:
            payload = response.json()
        except (ValueError, requests.exceptions.JSONDecodeError):
            _log_provider_failure(method, response.status_code, {}, sensitive=sensitive)
            raise NovacProviderError("Novac returned an unreadable response.") from None
        accepted = isinstance(payload, dict) and (payload.get("status") is True or payload.get("success") is True)
        if response.status_code >= 400 or not accepted:
            _log_provider_failure(method, response.status_code, payload, sensitive=sensitive)
            raise NovacProviderError("Novac did not accept the request. Check the payment details and try again.")
        payload["_open_purse_http_status"] = response.status_code
        return payload
    raise NovacNetworkError("Novac is temporarily unreachable. Please try again shortly.") from last_error


class NovacProvider:
    """Novac hosted checkout, using test credentials only in this local integration."""

    def __init__(self):
        if not settings.DEBUG or settings.NOVAC_ENV != "test":
            raise RuntimeError("Novac integration is restricted to local test mode.")

    def create_payment(self, *, reference: str, amount_kobo: int, email: str, first_name: str = "", last_name: str = "", currency: str = "NGN", callback_url: str | None = None) -> PaymentResult:
        if currency != "NGN":
            raise NovacProviderError("Only NGN contributions are supported by this Novac integration.")
        if not 16 <= len(reference) <= 50:
            raise NovacProviderError("Payment reference is outside Novac's documented length range.")
        if not email or "@" not in email:
            raise NovacProviderError("Add a valid email address to your account before paying.")
        first_name = (first_name or "").strip()
        last_name = (last_name or "").strip()
        if not first_name or not last_name:
            raise NovacProviderError("First and last name are required to start a Novac checkout.")
        amount = kobo_to_novac_amount(amount_kobo)
        amount_token = "__OPEN_PURSE_NOVAC_AMOUNT__"
        payload = {
            "transactionReference": reference,
            "amount": amount_token,
            "currency": currency,
            "metaData": json.dumps({"source": "open-purse"}, separators=(",", ":")),
            "redirectUrl": callback_url or f"{settings.SITE_BASE_URL}{reverse('payment_callback')}",
            "allowedPaymentOptions": "CARD,PWBT,USSD,OPAY,PALMPAY",
            "checkoutCustomerData": {"email": email, "firstName": first_name, "lastName": last_name},
        }
        body = json.dumps(payload, separators=(",", ":"))
        body = body.replace(json.dumps(amount_token), format(amount, "f"), 1)
        response = _request("POST", "/api/v1/initiate", key=settings.NOVAC_PUBLIC_KEY, data=body)
        data = response.get("data")
        if not isinstance(data, dict) or data.get("transactionReference") != reference:
            _log_provider_failure("POST", response.get("_open_purse_http_status"), response)
            raise NovacProviderError("Novac returned an invalid checkout response.")
        checkout_url = data.get("paymentRedirectUrl")
        host = urlparse(checkout_url or "").hostname or ""
        if not checkout_url or not (host == "novacpayment.com" or host.endswith(".novacpayment.com")):
            _log_provider_failure("POST", response.get("_open_purse_http_status"), response)
            raise NovacProviderError("Novac returned an invalid checkout URL.")
        return PaymentResult(reference=reference, checkout_url=checkout_url, provider_reference=reference)

    def verify_payment(self, *, reference: str, amount_kobo: int, currency: str) -> dict:
        response = _request(
            "GET",
            f"/api/v1/checkout/{reference}/verify",
            key=settings.NOVAC_PUBLIC_KEY,
        )
        data = response.get("data")
        if not isinstance(data, dict):
            _log_provider_failure("GET", response.get("_open_purse_http_status"), response)
            raise NovacProviderError("Novac returned an invalid verification response.")
        try:
            transaction_reference = data.get("transactionReference")
            amount_returned_kobo = novac_amount_to_kobo(data.get("amount"))
            currency_returned = data.get("currency")
            domain = data.get("domain")
            status = data.get("status")
        except (ValueError, TypeError):
            _log_provider_failure("GET", response.get("_open_purse_http_status"), response)
            raise NovacProviderError("Novac returned incomplete verification details.") from None
        return {
            "reference": transaction_reference,
            "amount_kobo": amount_returned_kobo,
            "currency": currency_returned,
            "status": status,
            "domain": domain,
            "reason": data.get("gatewayResponseMessage", ""),
        }

    def get_payout_banks(self, *, country_code: str = "NG") -> list[dict[str, str]]:
        response = _request("GET", f"/api/v1/banks/{country_code}", key=settings.NOVAC_PUBLIC_KEY)
        data = response.get("data")
        if not isinstance(data, list):
            _log_provider_failure("GET", response.get("_open_purse_http_status"), response)
            raise NovacProviderError("Novac returned an invalid bank list.")
        banks = []
        for item in data:
            if not isinstance(item, dict):
                continue
            code = item.get("bank_code")
            name = item.get("bank_name")
            if isinstance(code, str) and code.strip() and isinstance(name, str) and name.strip():
                banks.append({"code": code.strip(), "name": name.strip()})
        if not banks:
            raise NovacProviderError("Novac returned no available banks.")
        return banks

    def verify_bank_account(self, *, bank_code: str, account_number: str, currency: str = "NGN") -> str:
        response = _request(
            "POST",
            "/api/v1/banks/account/verify",
            key=settings.NOVAC_PUBLIC_KEY,
            sensitive=True,
            json={"bank_code": bank_code, "account_number": account_number, "currency": currency},
        )
        account_name = response.get("data")
        if not isinstance(account_name, str) or not account_name.strip():
            _log_provider_failure("POST", response.get("_open_purse_http_status"), response, sensitive=True)
            raise NovacProviderError("Novac could not verify this bank account.")
        return account_name.strip()

    def parse_webhook(self, *, body: bytes) -> WebhookNotification | None:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, TypeError):
            return None
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
            return None
        data = payload["data"]
        reference = data.get("transactionReference") or data.get("reference")
        notify = payload.get("notify")
        notify_type = payload.get("notifyType")
        if not isinstance(reference, str) or not reference or not isinstance(notify, str) or not isinstance(notify_type, str):
            return None
        if notify not in {"transaction", "wallet_funding", "banktransfer", "payout"}:
            return None
        if notify_type not in {"successful", "failed", "reversed", "abandoned"}:
            return None
        provider_event_id = data.get("id")
        if provider_event_id in (None, ""):
            provider_event_id = sha256(body).hexdigest()
        event_material = f"{provider_event_id}:{reference}:{notify}:{notify_type}"
        event_id = re.sub(r"[^A-Za-z0-9:_-]", "", event_material)[:150]
        safe_data = {
            key: data.get(key)
            for key in ("id", "transactionReference", "reference", "status", "amount", "currency", "domain")
            if key in data
        }
        return WebhookNotification(event_id, reference, notify, notify_type, {"notify": notify, "notifyType": notify_type, "data": safe_data})

    def send_payout(self, *, reference: str, amount_kobo: int, account: dict[str, str]) -> dict:
        raise NovacProviderError("Novac payouts remain simulated until test-mode payout support is confirmed.")
