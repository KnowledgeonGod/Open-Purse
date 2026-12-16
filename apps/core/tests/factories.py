from dataclasses import dataclass


@dataclass(frozen=True)
class FundEventFactory:
    fund_id: int = 1
    event_type: str = "payment_received"
    payload: dict | None = None

    def build(self):
        return {"fund_id": self.fund_id, "event_type": self.event_type, "payload": self.payload or {"amount_kobo": 10000}}
