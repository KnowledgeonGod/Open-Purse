from django.contrib.auth import views as auth_views
from django.contrib.auth.views import LoginView
from django.urls import path
from django.utils.decorators import method_decorator
from django_ratelimit.decorators import ratelimit

from apps.core.auth_handoff import complete_pending_invite

from . import views


class InviteAwareLoginView(LoginView):
    def form_valid(self, form):
        response = super().form_valid(form)
        invite_response = complete_pending_invite(self.request, form.get_user())
        return invite_response or response

login_view = method_decorator(ratelimit(key="ip", rate="10/h", method="POST", block=True), name="dispatch")(InviteAwareLoginView)
urlpatterns = [path("accounts/signup/", views.signup, name="signup"), path("accounts/login/", login_view.as_view(template_name="accounts/login.html", next_page="fund_list"), name="login"), path("accounts/logout/", auth_views.LogoutView.as_view(next_page="fund_list"), name="logout")]
