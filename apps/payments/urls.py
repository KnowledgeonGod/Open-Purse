from django.urls import path

from . import views
from .webhooks import novac_webhook

urlpatterns = [path("initiate/<int:fund_id>/", views.payment_initiate, name="payment_initiate"), path("customer-details/", views.payment_customer_details, name="payment_customer_details"), path("callback/", views.payment_callback, name="payment_callback"), path("webhook/", novac_webhook, name="novac_webhook"), path("demo/<str:reference>/", views.demo_payment, name="demo_payment"), path("demo/<str:reference>/confirm/", views.demo_confirm, name="demo_confirm")]
