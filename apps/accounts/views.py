from django.contrib.auth import login
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from apps.core.auth_handoff import complete_pending_invite

from .forms import SignUpForm


@require_http_methods(["GET", "POST"])
def signup(request):
    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        invite_response = complete_pending_invite(request, user)
        if invite_response:
            return invite_response
        next_url = request.POST.get("next", "")
        if url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            return redirect(next_url)
        return redirect(reverse("fund_list"))
    next_url = request.POST.get("next", request.GET.get("next", ""))
    return render(request, "accounts/signup.html", {"form": form, "next": next_url})
