from urllib.parse import quote
import secrets

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, OuterRef, Prefetch, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from apps.core.events import get_event_recorder
from apps.core.ledger_status import get_ledger_status
from apps.core.money import kobo_to_naira
from apps.approvals.models import Approval, SpendingRequest
from apps.payments.models import Payment
from apps.core.session_keys import PAYMENT_AMOUNT_AFTER_FAILURE
from apps.payments.services import remaining_contribution_kobo

from .forms import FundForm, MemberShareForm
from .models import Fund, Membership
from .selectors import eligible_paid_memberships, memberships_with_paid_totals
from .services import create_fund, delete_unused_fund, join_fund, set_member_share, unused_fund_delete_blocker


@login_required
def fund_list(request):
    spending_request_model = Fund._meta.get_field("spending_requests").related_model
    fund_queryset = Fund.objects.filter(memberships__user=request.user).select_related("admin").prefetch_related(
        Prefetch(
            "spending_requests",
            queryset=spending_request_model.objects.select_related("requester", "payout").order_by("-created_at"),
            to_attr="withdrawal_history",
        )
    ).distinct().order_by("-created_at")
    paginator = Paginator(fund_queryset, 20)
    funds = paginator.get_page(request.GET.get("page"))
    total_available_kobo = fund_queryset.aggregate(total=Sum("balance_kobo"))["total"] or 0

    fund_ids = [fund.pk for fund in funds]
    if fund_ids:
        successful_payment_total = Payment.objects.filter(
            fund_id=OuterRef("fund_id"),
            user_id=OuterRef("user_id"),
            status=Payment.Status.SUCCESS,
        ).order_by().values("fund_id", "user_id").annotate(
            total=Sum("amount_kobo"),
        ).values("total")[:1]
        member_progress = Membership.objects.filter(fund_id__in=fund_ids).annotate(
            paid_total_kobo=Coalesce(Subquery(successful_payment_total), Value(0)),
        ).values("fund_id").annotate(
            member_count=Count("pk"),
            paid_member_count=Count(
                "pk",
                filter=Q(share_kobo__gt=0, paid_total_kobo__gte=F("share_kobo")),
            ),
        )
        progress_by_fund = {row["fund_id"]: row for row in member_progress}
        for fund in funds:
            progress = progress_by_fund.get(fund.pk, {})
            fund.member_count = progress.get("member_count", 0)
            fund.paid_member_count = progress.get("paid_member_count", 0)

    pending_requests = SpendingRequest.objects.filter(
        fund__memberships__user=request.user,
        status=SpendingRequest.Status.PENDING_APPROVAL,
    ).select_related("fund", "requester").prefetch_related(
        Prefetch(
            "approvals",
            queryset=Approval.objects.filter(approver=request.user, is_active=True),
            to_attr="current_user_votes",
        )
    ).distinct().order_by("-created_at")

    eligibility_by_fund_and_requester = {}
    requests_waiting_for_my_vote = []
    for item in pending_requests:
        eligibility_key = (item.fund_id, item.requester_id)
        if eligibility_key not in eligibility_by_fund_and_requester:
            eligibility_by_fund_and_requester[eligibility_key] = eligible_paid_memberships(
                item.fund,
                requester=item.requester,
            ).filter(user=request.user).exists()
        if eligibility_by_fund_and_requester[eligibility_key] and not item.current_user_votes:
            requests_waiting_for_my_vote.append(item)

    return render(request, "funds/list.html", {
        "funds": funds,
        "fund_count": paginator.count,
        "total_available_kobo": total_available_kobo,
        "requests_waiting_for_my_vote": requests_waiting_for_my_vote,
        "waiting_for_my_vote_count": len(requests_waiting_for_my_vote),
    })


def fund_detail(request, pk):
    fund = get_object_or_404(Fund.objects.select_related("admin").prefetch_related("memberships__user", "ledger_entries").annotate(has_reversed_payments=Count("payments", filter=Q(payments__status="reversed"))), pk=pk)
    member = request.user.is_authenticated and fund.memberships.filter(user=request.user).exists()
    if not member:
        raise Http404
    payments = fund.payments.filter(status="success").select_related("user").order_by("-created_at")[:20]
    ledger_valid, bad_sequence = get_ledger_status(fund)
    memberships = memberships_with_paid_totals(fund)
    eligible_voter_count = eligible_paid_memberships(fund, requester=fund.admin).count()
    unpaid_member_count = memberships.exclude(user=fund.admin).filter(Q(paid_total_kobo__lt=F("share_kobo")) | Q(share_kobo=0)).count()
    roster_locked = fund.roster_locked
    withdrawal_requests = fund.spending_requests.select_related("requester", "payout").order_by("-created_at")
    pending_requests = withdrawal_requests.filter(status="pending_approval")
    remaining_kobo = remaining_contribution_kobo(fund)
    payment_amount = request.session.pop(PAYMENT_AMOUNT_AFTER_FAILURE, "")
    remaining_naira = kobo_to_naira(remaining_kobo)
    minimum_contribution_naira = min(kobo_to_naira(10000), remaining_naira)
    return render(request, "funds/detail.html", {"fund": fund, "member": member, "memberships": memberships, "payments": payments, "pending_requests": pending_requests, "withdrawal_requests": withdrawal_requests, "remaining_kobo": remaining_kobo, "remaining_naira": remaining_naira, "minimum_contribution_naira": minimum_contribution_naira, "deadline_closed": bool(fund.deadline and fund.deadline <= timezone.now()), "ledger_valid": ledger_valid, "ledger_bad_sequence": bad_sequence, "is_admin": request.user.pk == fund.admin_id, "has_reversed_payments": bool(fund.has_reversed_payments), "roster_locked": roster_locked, "eligible_voter_count": eligible_voter_count, "unpaid_member_count": unpaid_member_count, "spending_blocked": eligible_voter_count < 1, "payment_amount": payment_amount, "show_messages_in_payment_form": True})


@login_required
@require_http_methods(["GET", "POST"])
def fund_delete(request, pk):
    fund = get_object_or_404(Fund, pk=pk, admin=request.user)
    blocker = unused_fund_delete_blocker(fund)
    if request.method == "POST":
        try:
            delete_unused_fund(fund_id=fund.pk, actor=request.user)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("fund_detail", pk=pk)
        messages.success(request, "The unused fund was deleted.")
        return redirect("fund_list")
    return render(request, "funds/delete_confirm.html", {"fund": fund, "delete_blocker": blocker})


@login_required
def fund_create(request):
    form = FundForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cleaned = form.cleaned_data
        fund = create_fund(admin=request.user, name=cleaned["name"], category=cleaned["category"], member_cap=cleaned["member_cap"], deadline=cleaned["deadline"], target_kobo=cleaned["target_naira"], event_recorder=get_event_recorder())
        return redirect(fund)
    return render(request, "funds/form.html", {"form": form})


@login_required
@require_http_methods(["POST"])
def membership_share(request, pk, membership_id):
    fund = get_object_or_404(Fund, pk=pk)
    if request.user.pk != fund.admin_id:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    form = MemberShareForm(request.POST or None)
    try:
        if request.POST.get("equal") == "1":
            share_kobo = None
        elif form.is_valid():
            share_kobo = form.cleaned_data["share_naira"]
        else:
            messages.error(request, "Enter a valid member share.")
            return redirect("fund_detail", pk=pk)
        set_member_share(fund_id=pk, membership_id=membership_id, actor=request.user, share_kobo=share_kobo, event_recorder=get_event_recorder())
        messages.success(request, "Member share updated.")
    except (ValueError, Membership.DoesNotExist) as exc:
        messages.error(request, str(exc) or "Could not update member share.")
    return redirect("fund_detail", pk=pk)


@login_required
@require_http_methods(["POST"])
def invite_control(request, pk):
    fund = get_object_or_404(Fund, pk=pk)
    if request.user.pk != fund.admin_id:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    if fund.is_deactivated:
        messages.error(request, "This fund was deactivated after a successful withdrawal. Its invite cannot be changed.")
        return redirect("fund_detail", pk=pk)
    action = request.POST.get("action")
    if action == "disable":
        fund.invite_enabled = False
        fund.save(update_fields=["invite_enabled"])
        messages.success(request, "Invite link disabled.")
    elif action == "enable":
        fund.invite_enabled = True
        fund.save(update_fields=["invite_enabled"])
        messages.success(request, "Invite link enabled.")
    elif action == "regenerate":
        fund.invite_code = secrets.token_urlsafe(8)
        fund.invite_enabled = True
        fund.save(update_fields=["invite_code", "invite_enabled"])
        messages.success(request, "A new invite link is ready. The previous link no longer works.")
    else:
        raise Http404
    return redirect("fund_detail", pk=pk)


@require_http_methods(["GET", "POST"])
def fund_join(request, code):
    try:
        fund = Fund.objects.select_related("admin").get(invite_code=code)
    except Fund.DoesNotExist:
        return render(request, "funds/invite_error.html", status=404)
    if fund.is_deactivated:
        return render(request, "funds/invite_error.html", {"fund": fund, "error": "This fund is deactivated after a successful withdrawal."}, status=410)
    if not fund.invite_is_valid:
        return render(request, "funds/invite_error.html", {"fund": fund}, status=410)

    if request.method == "GET":
        if request.user.is_authenticated and fund.memberships.filter(user=request.user).exists():
            messages.info(request, "You are already a member of this fund.")
            return redirect(fund)
        if not request.user.is_authenticated:
            request.session["pending_fund_invite"] = fund.invite_code
        return render(request, "funds/invite.html", {"fund": fund, "member": request.user.is_authenticated and fund.memberships.filter(user=request.user).exists()})

    if not request.user.is_authenticated:
        request.session["pending_fund_invite"] = fund.invite_code
        return redirect(f"{reverse('login')}?next={quote(request.get_full_path())}")
    already_member = fund.memberships.filter(user=request.user).exists()
    try:
        join_fund(user=request.user, code=code)
    except (Fund.DoesNotExist, ValueError) as exc:
        return render(request, "funds/invite_error.html", {"fund": fund, "error": str(exc)}, status=410)
    if already_member:
        messages.info(request, "You are already a member of this fund.")
    else:
        messages.success(request, "You joined the fund.")
    return redirect(fund)
