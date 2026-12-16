from django.contrib import messages
from django.shortcuts import redirect

from .models import Fund
from .services import join_fund


def complete_pending_invite(request, user):
    code = request.session.pop("pending_fund_invite", None)
    if not code:
        return None
    try:
        fund = Fund.objects.get(invite_code=code)
        if not fund.invite_is_valid:
            raise ValueError("This invite link is invalid or has expired.")
        already_member = fund.memberships.filter(user=user).exists()
        join_fund(user=user, code=code)
    except (Fund.DoesNotExist, ValueError) as exc:
        messages.error(request, str(exc) or "This invite link is invalid or has expired.")
        return redirect("fund_join", code=code)
    if already_member:
        messages.info(request, "You are already a member of this fund.")
    else:
        messages.success(request, "You joined the fund.")
    return redirect(fund)
