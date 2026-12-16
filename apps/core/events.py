from dataclasses import dataclass
from typing import Any, Mapping, Protocol


@dataclass(frozen=True)
class FundEvent:
    """A domain event that belongs in a fund's audit history."""

    fund_id: int
    event_type: str
    payload: Mapping[str, Any]


class EventRecorder(Protocol):
    """Port implemented by the ledger app."""

    def record(self, event: FundEvent) -> Any: ...


class EventRecorderNotConfigured(RuntimeError):
    """Raised when a view requests a recorder before app wiring is ready."""


_event_recorder: EventRecorder | None = None


def register_event_recorder(recorder: EventRecorder) -> None:
    """Register the ledger adapter during Django app startup."""
    global _event_recorder
    _event_recorder = recorder


def get_event_recorder() -> EventRecorder:
    """Return the configured event recorder at the HTTP boundary."""
    if _event_recorder is None:
        raise EventRecorderNotConfigured("No fund event recorder is configured.")
    return _event_recorder


def record_fund_event(
    recorder: EventRecorder,
    *,
    fund_id: int,
    event_type: str,
    payload: Mapping[str, Any],
) -> Any:
    """Publish a fund event through the injected recorder."""
    return recorder.record(FundEvent(fund_id=fund_id, event_type=event_type, payload=payload))
