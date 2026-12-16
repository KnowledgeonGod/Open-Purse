import csv

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render

from apps.core.money import kobo_to_naira
from apps.funds.models import Fund

from .services import verify_chain


def ledger_status(request, pk):
    fund = get_object_or_404(Fund, pk=pk)
    member = request.user.is_authenticated and fund.memberships.filter(user=request.user).exists()
    if not member:
        raise Http404
    valid, broken = verify_chain(fund)
    return render(request, "ledger/verify.html", {"fund": fund, "valid": valid, "broken": broken})


@login_required
def fund_statement(request, pk):
    fund = get_object_or_404(Fund, pk=pk)
    if not fund.memberships.filter(user=request.user).exists():
        raise Http404
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="fund-{fund.pk}-statement.csv"'
    writer = csv.writer(response)
    writer.writerow(["Date", "Event", "Amount (₦)", "Reference"])
    for entry in fund.ledger_entries.all():
        amount_kobo = entry.payload.get("amount_kobo")
        amount_naira = f"{kobo_to_naira(amount_kobo):,.2f}" if isinstance(amount_kobo, int) and amount_kobo >= 0 else ""
        writer.writerow([entry.created_at.isoformat(), entry.event_type, amount_naira, entry.payload.get("reference", "")])
    return response
