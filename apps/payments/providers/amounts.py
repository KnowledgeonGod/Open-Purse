from decimal import Decimal, InvalidOperation


def kobo_to_novac_amount(amount_kobo: int) -> Decimal:
    """Novac's tested NGN API unit is naira; app storage remains integer kobo."""
    if amount_kobo < 0:
        raise ValueError("Payment amount cannot be negative.")
    return (Decimal(amount_kobo) / Decimal(100)).quantize(Decimal("0.01"))


def novac_amount_to_kobo(amount) -> int:
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Novac returned an invalid amount.") from exc
    if not value.is_finite() or value < 0 or value.as_tuple().exponent < -2:
        raise ValueError("Novac returned an invalid amount.")
    return int(value * 100)
