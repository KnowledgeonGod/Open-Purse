from django.urls import path

from . import views

urlpatterns = [path("funds/<int:pk>/ledger/", views.ledger_status, name="ledger_status"), path("funds/<int:pk>/statement.csv", views.fund_statement, name="fund_statement")]
