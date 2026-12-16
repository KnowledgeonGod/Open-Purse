from django.db import models


class LedgerEntry(models.Model):
    fund = models.ForeignKey("funds.Fund", on_delete=models.PROTECT, related_name="ledger_entries")
    sequence = models.PositiveIntegerField()
    event_type = models.CharField(max_length=40)
    payload = models.JSONField()
    prev_hash = models.CharField(max_length=64, blank=True)
    hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sequence"]
        constraints = [models.UniqueConstraint(fields=["fund", "sequence"], name="unique_fund_ledger_sequence")]
