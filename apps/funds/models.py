import secrets

from django.conf import settings
from django.db import models
from django.urls import reverse


def generate_invite_code():
    return secrets.token_urlsafe(8)


class Fund(models.Model):
    class Category(models.TextChoices):
        LIGHT = "light", "Light"
        GENERATOR_FUEL = "generator_fuel", "Generator fuel"
        WATER = "water", "Water"
        GAS = "gas", "Gas"
        CLEANING = "cleaning", "Cleaning"
        OTHER = "other", "Other"

    name = models.CharField(max_length=120)
    purpose = models.TextField(max_length=1000, blank=True, default="")
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER)
    target_kobo = models.PositiveBigIntegerField()
    balance_kobo = models.PositiveBigIntegerField(default=0)
    reversal_deficit_kobo = models.PositiveBigIntegerField(default=0)
    deadline = models.DateTimeField(null=True, blank=True)
    member_cap = models.PositiveSmallIntegerField(default=8)
    roster_locked_at = models.DateTimeField(null=True, blank=True)
    admin = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="admin_funds")
    invite_code = models.CharField(max_length=16, unique=True, default=generate_invite_code)
    invite_enabled = models.BooleanField(default=True)
    invite_expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["created_at"])]

    def get_absolute_url(self):
        return reverse("fund_detail", kwargs={"pk": self.pk})

    @property
    def invite_is_valid(self):
        from django.utils import timezone

        return self.invite_enabled and (self.invite_expires_at is None or self.invite_expires_at > timezone.now())

    @property
    def roster_locked(self):
        # The organizer is always on the roster, but their payment must not
        # prevent the invited roommates from joining.
        return self.payments.exclude(user_id=self.admin_id).filter(status__in=["success", "reversed"]).exists()

    @property
    def is_deactivated(self):
        return self.spending_requests.filter(status="paid").exists()


class Membership(models.Model):
    fund = models.ForeignKey(Fund, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="fund_memberships")
    share_kobo = models.PositiveBigIntegerField(default=0)
    share_is_custom = models.BooleanField(default=False)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["fund", "user"], name="unique_fund_member")]

    def __str__(self):
        return f"{self.user} · {self.fund}"

