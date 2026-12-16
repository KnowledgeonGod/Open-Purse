from django.urls import path

from . import views

urlpatterns = [path("", views.fund_list, name="fund_list"), path("funds/new/", views.fund_create, name="fund_create"), path("funds/<int:pk>/", views.fund_detail, name="fund_detail"), path("funds/<int:pk>/delete/", views.fund_delete, name="fund_delete"), path("funds/<int:pk>/members/<int:membership_id>/share/", views.membership_share, name="membership_share"), path("funds/<int:pk>/invite/", views.invite_control, name="invite_control"), path("join/<str:code>/", views.fund_join, name="fund_join")]
