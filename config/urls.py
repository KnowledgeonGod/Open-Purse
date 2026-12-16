from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path

urlpatterns = [path("admin/", admin.site.urls), path("", include("apps.funds.urls")), path("", include("apps.accounts.urls")), path("", include("apps.approvals.urls")), path("", include("apps.ledger.urls")), path("payments/", include("apps.payments.urls")), path("healthz", lambda request: JsonResponse({"status": "ok"}), name="healthz")]
