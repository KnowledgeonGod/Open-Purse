from django.urls import path

from . import views

urlpatterns = [path("funds/<int:fund_id>/requests/new/", views.request_create, name="request_create"), path("requests/<int:pk>/", views.request_detail, name="request_detail"), path("requests/<int:pk>/edit/", views.request_edit, name="request_edit"), path("requests/<int:pk>/approve/", views.approve_request, name="approve_request"), path("requests/<int:pk>/payout/", views.payout_request, name="payout_request")]
