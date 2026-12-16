from django.db.models import F, Q, Sum, Value
from django.db.models.functions import Coalesce

from .models import Membership


def memberships_with_paid_totals(fund):
    return Membership.objects.filter(fund=fund).select_related("user").annotate(
        paid_total_kobo=Coalesce(
            Sum("user__payments__amount_kobo", filter=Q(user__payments__fund_id=fund.pk, user__payments__status="success")),
            Value(0),
        )
    )


def eligible_paid_memberships(fund, requester=None):
    memberships = memberships_with_paid_totals(fund).filter(paid_total_kobo__gte=F("share_kobo"), share_kobo__gt=0)
    if requester is not None:
        memberships = memberships.exclude(user=requester)
    return memberships


def eligible_paid_member_count(fund, requester=None):
    return eligible_paid_memberships(fund, requester=requester).count()
