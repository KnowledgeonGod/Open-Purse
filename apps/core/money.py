from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MAX_NAIRA = Decimal(1000000)


def naira_to_kobo(amount: Decimal | str | int) -> int:
    try:
        value = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Enter a valid amount in naira.") from exc
    if not value.is_finite() or value <= 0 or value.as_tuple().exponent < -2:
        raise ValueError("Amount must be positive with at most two decimal places.")
    if value > MAX_NAIRA:
        raise ValueError(f"Amount cannot exceed ₦{MAX_NAIRA:,.2f}.")
    return int(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * 100)


def kobo_to_naira(amount_kobo: int) -> Decimal:
    if amount_kobo < 0:
        raise ValueError("Amount in kobo cannot be negative.")
    return Decimal(amount_kobo) / Decimal(100)
