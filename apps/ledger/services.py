import hashlib
import json

from django.db import transaction

from .models import LedgerEntry


def canonical_json(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@transaction.atomic
def append_entry(*, fund, event_type: str, payload: dict) -> LedgerEntry:
    from apps.funds.models import Fund
    Fund.objects.select_for_update().get(pk=fund.pk)
    previous = LedgerEntry.objects.select_for_update().filter(fund=fund).order_by("-sequence").first()
    prev_hash = previous.hash if previous else "0" * 64
    sequence = previous.sequence + 1 if previous else 1
    body = {"fund_id": fund.pk, "sequence": sequence, "event_type": event_type, "payload": payload}
    digest = hashlib.sha256((prev_hash + canonical_json(body)).encode("utf-8")).hexdigest()
    return LedgerEntry.objects.create(fund=fund, sequence=sequence, event_type=event_type, payload=payload, prev_hash=prev_hash, hash=digest)


def verify_chain(fund) -> tuple[bool, int | None]:
    prev_hash = "0" * 64
    expected_sequence = 1
    for entry in fund.ledger_entries.all():
        body = {"fund_id": fund.pk, "sequence": entry.sequence, "event_type": entry.event_type, "payload": entry.payload}
        expected = hashlib.sha256((prev_hash + canonical_json(body)).encode("utf-8")).hexdigest()
        if entry.sequence != expected_sequence or entry.prev_hash != prev_hash or entry.hash != expected:
            return False, entry.sequence
        prev_hash = entry.hash
        expected_sequence += 1
    return True, None
