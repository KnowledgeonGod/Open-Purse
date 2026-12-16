from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.conf import settings
from decimal import Decimal
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django_ratelimit.decorators import ratelimit

from apps.core.events import get_event_recorder
from apps.core.money import kobo_to_naira
from apps.core.session_keys import PAYMENT_AMOUNT_AFTER_FAILURE
from apps.funds.models import Membership

from .forms import ContributionForm, CustomerNameForm
from .models import Payment
from .providers.novac import NovacNetworkError, NovacProviderError
from .services import initiate_payment, remaining_contribution_kobo, verify_and_confirm_payment

PENDING_NOVAC_CHECKOUT_SESSION_KEY = "pending_novac_checkout"
def _remember_amount(request, amount):
    request.session[PAYMENT_AMOUNT_AFTER_FAILURE] = str(amount)


def _start_payment_or_redirect(request, *, fund_id, amount_kobo):
    try:
        payment = initiate_payment(fund_id=fund_id, user=request.user, amount_kobo=amount_kobo)
    except ValueError as exc:
        _remember_amount(request, f"{amount_kobo // 100}.{amount_kobo % 100:02d}")
        messages.error(request, str(exc))
        return redirect("fund_detail", pk=fund_id)
    except NovacNetworkError:
        _remember_amount(request, f"{amount_kobo // 100}.{amount_kobo % 100:02d}")
        messages.warning(request, "Checkout could not be confirmed. Your payment is saved as pending; please try checking its status shortly.")
        return redirect("fund_detail", pk=fund_id)
    except NovacProviderError:
        _remember_amount(request, f"{amount_kobo // 100}.{amount_kobo % 100:02d}")
        messages.error(request, "Novac could not start checkout. Please try again later.")
        return redirect("fund_detail", pk=fund_id)
    return redirect(payment.checkout_url)


@login_required
@require_POST
@ratelimit(key="user", rate="10/h", method="POST", block=True)
def payment_initiate(request, fund_id):
    membership = get_object_or_404(Membership.objects.select_related("fund"), fund_id=fund_id, user=request.user)
    remaining_kobo = remaining_contribution_kobo(membership.fund)
    remaining_naira = kobo_to_naira(remaining_kobo)
    minimum_naira = min(Decimal("100"), remaining_naira) if remaining_kobo else Decimal("0.01")
    form = ContributionForm(request.POST, min_value=minimum_naira, max_value=remaining_naira)
    if not form.is_valid():
        _remember_amount(request, request.POST.get("amount_naira", ""))
        messages.error(request, form.errors.get("amount_naira", ["Enter a valid amount."])[0])
        return redirect("fund_detail", pk=fund_id)
    amount_kobo = form.cleaned_data["amount_naira"]
    request.session.pop(PAYMENT_AMOUNT_AFTER_FAILURE, None)
    if settings.PAYMENT_PROVIDER == "novac" and (not request.user.first_name.strip() or not request.user.last_name.strip()):
        request.session[PENDING_NOVAC_CHECKOUT_SESSION_KEY] = {"fund_id": fund_id, "amount_kobo": amount_kobo}
        return redirect("payment_customer_details")
    request.session.pop(PENDING_NOVAC_CHECKOUT_SESSION_KEY, None)
    return _start_payment_or_redirect(request, fund_id=fund_id, amount_kobo=amount_kobo)


@login_required
@require_http_methods(["GET", "POST"])
@ratelimit(key="user", rate="10/h", method="POST", block=True)
def payment_customer_details(request):
    pending = request.session.get(PENDING_NOVAC_CHECKOUT_SESSION_KEY)
    if not isinstance(pending, dict):
        return redirect("fund_list")
    try:
        fund_id = int(pending["fund_id"])
        amount_kobo = int(pending["amount_kobo"])
    except (KeyError, TypeError, ValueError):
        request.session.pop(PENDING_NOVAC_CHECKOUT_SESSION_KEY, None)
        return redirect("fund_list")
    if not 100 <= amount_kobo <= 100_000_000:
        request.session.pop(PENDING_NOVAC_CHECKOUT_SESSION_KEY, None)
        return redirect("fund_list")
    if not Membership.objects.filter(fund_id=fund_id, user=request.user).exists():
        request.session.pop(PENDING_NOVAC_CHECKOUT_SESSION_KEY, None)
        raise Http404

    form = CustomerNameForm(request.POST or None, initial={
        "first_name": request.user.first_name,
        "last_name": request.user.last_name,
    })
    if request.method == "POST" and form.is_valid():
        request.user.first_name = form.cleaned_data["first_name"]
        request.user.last_name = form.cleaned_data["last_name"]
        request.user.save(update_fields=["first_name", "last_name"])
        request.session.pop(PENDING_NOVAC_CHECKOUT_SESSION_KEY, None)
        return _start_payment_or_redirect(request, fund_id=fund_id, amount_kobo=amount_kobo)
    return render(request, "payments/customer_details.html", {"form": form, "fund_id": fund_id})


@require_GET
def payment_callback(request):
    reference = request.GET.get("reference", "")
    if not reference or len(reference) > 100:
        raise Http404
    payment = Payment.objects.filter(reference=reference).first()
    if payment is None:
        raise Http404
    try:
        payment = verify_and_confirm_payment(reference=reference, event_recorder=get_event_recorder())
    except NovacNetworkError:
        return render(request, "payments/callback.html", {"payment": payment, "verification_unavailable": True}, status=503)
    except NovacProviderError:
        return render(request, "payments/callback.html", {"payment": payment, "verification_mismatch": True}, status=200)
    return render(request, "payments/callback.html", {"payment": payment})


@login_required
def demo_payment(request, reference):
    payment = get_object_or_404(Payment, reference=reference, user=request.user)
    return render(request, "payments/demo.html", {"payment": payment})


@login_required
@require_POST
def demo_confirm(request, reference):
    payment = get_object_or_404(Payment, reference=reference, user=request.user)
    if payment.status == Payment.Status.PENDING:
        try:
            verify_and_confirm_payment(reference=payment.reference, event_recorder=get_event_recorder())
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("demo_payment", reference=reference)
    messages.success(request, "Payment verified by the offline demo provider.")
    return redirect("fund_detail", pk=payment.fund_id)
