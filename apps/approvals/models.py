from django.conf import settings
from django.db import models


class SpendingRequest(models.Model):
    class Status(models.TextChoices):
        PENDING_APPROVAL = "pending_approval", "Pending approval"
        APPROVED = "approved", "Approved"
        PAID = "paid", "Paid"
        PAYOUT_FAILED = "payout_failed", "Payout failed"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    fund = models.ForeignKey("funds.Fund", on_delete=models.PROTECT, related_name="spending_requests")
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="spending_requests")
    amount_kobo = models.PositiveBigIntegerField()
    purpose = models.TextField(max_length=1000)
    destination_bank_code = models.CharField(max_length=20, blank=True, default="")
    destination_bank_name = models.CharField(max_length=120, blank=True, default="")
    destination_account_name = models.CharField(max_length=150, blank=True, default="")
    destination_account_number = models.CharField(max_length=34, blank=True, default="")
    destination_account = models.CharField(max_length=200, blank=True)
    attachment = models.FileField(upload_to="spending/%Y/%m/", blank=True)
    receipt = models.FileField(upload_to="receipts/%Y/%m/", blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_APPROVAL, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def masked_destination_account_number(self):
        if not self.destination_account_number:
            return "Not provided"
        return f"••••{self.destination_account_number[-4:]}"


class Approval(models.Model):
    request = models.ForeignKey(SpendingRequest, on_delete=models.CASCADE, related_name="approvals")
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="requested_approval_rows")
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    approved = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request", "approver"], condition=models.Q(is_active=True), name="unique_active_request_approval"),
            models.CheckConstraint(condition=~models.Q(requester=models.F("approver")), name="approval_requester_not_approver"),
        ]
