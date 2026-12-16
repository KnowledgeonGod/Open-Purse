from apps.core.events import FundEvent
from apps.funds.models import Fund

from .services import append_entry


class LedgerEventRecorder:
    """Adapter that persists core fund events as hash-chained ledger rows."""

    def record(self, event: FundEvent):
        fund = Fund.objects.get(pk=event.fund_id)
        return append_entry(fund=fund, event_type=event.event_type, payload=dict(event.payload))
