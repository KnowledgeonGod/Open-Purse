from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.cache import cache
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.events import get_event_recorder
from apps.core.money import kobo_to_naira
from apps.funds.models import Membership
from apps.funds.selectors import eligible_paid_member_count, eligible_paid_memberships
from apps.payments.providers.factory import get_provider
from apps.payments.providers.novac import NovacNetworkError, NovacProviderError

from .forms import SpendingRequestForm
from .models import SpendingRequest
from .services import cast_approval, create_request, execute_payout, update_request


def _novac_bank_choices():
    if settings.PAYMENT_PROVIDER != "novac":
        return []
    banks = cache.get("open_purse_novac_banks_NG")
    if banks is None:
        banks = get_provider().get_payout_banks(country_code="NG")
        cache.set("open_purse_novac_banks_NG", banks, 6 * 60 * 60)
    return [(bank["code"], bank["name"]) for bank in banks]


def _verified_account_name(bank_code, account_number):
    return get_provider().verify_bank_account(bank_code=bank_code, account_number=account_number, currency="NGN")


def _render_request_form(request, *, fund_id, form, bank_choices, item=None, verified_account_name=""):
    return render(request, "approvals/form.html", {
        "fund_id": fund_id,
        "form": form,
        "bank_verification_available": bool(bank_choices),
        "verified_account_name": verified_account_name,
        "item": item,
    })


@login_required
def request_create(request, fund_id):
    fund = get_object_or_404(Membership.objects.select_related("fund"), fund_id=fund_id, user=request.user).fund
    if fund.admin_id != request.user.pk:
        raise PermissionDenied
    try:
        bank_choices = _novac_bank_choices()
    except (NovacNetworkError, NovacProviderError):
        bank_choices = []
        messages.error(request, "Novac bank details are temporarily unavailable. Please try again later.")
    form = SpendingRequestForm(request.POST or None, bank_choices=bank_choices)
    if request.method == "POST":
        if not bank_choices:
            messages.error(request, "Bank account verification requires the Novac provider and its test API.")
        elif form.is_valid():
            cleaned = form.cleaned_data
            bank_name = dict(bank_choices)[cleaned["destination_bank_code"]]
            try:
                verified_name = _verified_account_name(cleaned["destination_bank_code"], cleaned["destination_account_number"].strip())
                if request.POST.get("action") == "verify_account":
                    return _render_request_form(request, fund_id=fund_id, form=form, bank_choices=bank_choices, verified_account_name=verified_name)
                if request.POST.get("action") != "submit_request" or request.POST.get("verified_account_name") != verified_name:
                    messages.error(request, "Verify the bank account and review the returned account name before submitting.")
                    return _render_request_form(request, fund_id=fund_id, form=form, bank_choices=bank_choices, verified_account_name=verified_name)
                item = create_request(
                    fund_id=fund_id,
                    requester=request.user,
                    amount_kobo=cleaned["amount_naira"],
                    purpose=cleaned["purpose"],
                    destination_bank_code=cleaned["destination_bank_code"],
                    destination_bank_name=bank_name,
                    destination_account_name=verified_name,
                    destination_account_number=cleaned["destination_account_number"].strip(),
                    event_recorder=get_event_recorder(),
                )
                return redirect("request_detail", pk=item.pk)
            except (NovacNetworkError, NovacProviderError):
                messages.error(request, "Novac could not verify that bank account. Check the bank and account number.")
    return _render_request_form(request, fund_id=fund_id, form=form, bank_choices=bank_choices)


@login_required
def request_detail(request, pk):
    item = get_object_or_404(SpendingRequest.objects.select_related("fund", "requester").prefetch_related("approvals"), pk=pk)
    if not item.fund.memberships.filter(user=request.user).exists():
        raise Http404
    is_requester = item.requester_id == request.user.pk
    is_eligible_voter = eligible_paid_memberships(item.fund, requester=item.requester).filter(user=request.user).exists()
    has_voted = item.approvals.filter(approver=request.user, is_active=True).exists()
    can_approve = item.status == SpendingRequest.Status.PENDING_APPROVAL and is_eligible_voter and not is_requester and not has_voted
    return render(request, "approvals/detail.html", {
        "item": item,
        "can_approve": can_approve,
        "is_requester": is_requester,
        "has_voted": has_voted,
        "votes": item.approvals.filter(is_active=True).select_related("approver"),
        "pending_voters": eligible_paid_memberships(item.fund, requester=item.requester).exclude(user__in=item.approvals.filter(is_active=True).values("approver_id")),
        "eligible_count": eligible_paid_member_count(item.fund, requester=item.requester),
        "can_edit": item.status == SpendingRequest.Status.PENDING_APPROVAL and request.user.pk == item.fund.admin_id,
        "payout": getattr(item, "payout", None),
    })


@login_required
def request_edit(request, pk):
    item = get_object_or_404(SpendingRequest.objects.select_related("fund"), pk=pk)
    if request.user.pk != item.fund.admin_id:
        raise PermissionDenied
    if item.status != SpendingRequest.Status.PENDING_APPROVAL:
        messages.error(request, "Only pending requests can be edited.")
        return redirect("request_detail", pk=pk)
    try:
        bank_choices = _novac_bank_choices()
    except (NovacNetworkError, NovacProviderError):
        bank_choices = []
        messages.error(request, "Novac bank details are temporarily unavailable. Please try again later.")
    form = SpendingRequestForm(request.POST or None, bank_choices=bank_choices, initial={"amount_naira": kobo_to_naira(item.amount_kobo), "purpose": item.purpose, "destination_bank_code": item.destination_bank_code, "destination_account_number": item.destination_account_number})
    if request.method == "POST" and form.is_valid() and bank_choices:
        cleaned = form.cleaned_data
        bank_name = dict(bank_choices)[cleaned["destination_bank_code"]]
        try:
            verified_name = _verified_account_name(cleaned["destination_bank_code"], cleaned["destination_account_number"].strip())
            if request.POST.get("action") == "verify_account":
                return _render_request_form(request, fund_id=item.fund_id, form=form, bank_choices=bank_choices, item=item, verified_account_name=verified_name)
            if request.POST.get("action") != "save_request" or request.POST.get("verified_account_name") != verified_name:
                messages.error(request, "Verify the bank account and review the returned account name before saving.")
                return _render_request_form(request, fund_id=item.fund_id, form=form, bank_choices=bank_choices, item=item, verified_account_name=verified_name)
            update_request(request_id=pk, actor=request.user, amount_kobo=cleaned["amount_naira"], purpose=cleaned["purpose"], destination_bank_code=cleaned["destination_bank_code"], destination_bank_name=bank_name, destination_account_name=verified_name, destination_account_number=cleaned["destination_account_number"].strip(), event_recorder=get_event_recorder())
            messages.success(request, "Request updated. Previous votes were reset if the amount or destination changed.")
            return redirect("request_detail", pk=pk)
        except (ValueError, NovacNetworkError, NovacProviderError) as exc:
            messages.error(request, str(exc) if isinstance(exc, ValueError) else "Novac could not verify that bank account. Check the bank and account number.")
    return _render_request_form(request, fund_id=item.fund_id, form=form, bank_choices=bank_choices, item=item)


@login_required
@require_POST
def approve_request(request, pk):
    item = get_object_or_404(SpendingRequest, pk=pk)
    try:
        cast_approval(request_id=pk, approver=request.user, event_recorder=get_event_recorder(), approved=request.POST.get("vote") != "reject")
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "Only members who have paid their full share can vote.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("request_detail", pk=item.pk)


@login_required
@require_POST
def payout_request(request, pk):
    item = get_object_or_404(SpendingRequest, pk=pk)
    if request.user.pk != item.fund.admin_id:
        raise PermissionDenied
    try:
        payout = execute_payout(request_id=pk, event_recorder=get_event_recorder(), actor_id=request.user.pk)
        messages.success(request, "Simulated payout recorded." if payout.simulated else "Payout sent.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("request_detail", pk=pk)


