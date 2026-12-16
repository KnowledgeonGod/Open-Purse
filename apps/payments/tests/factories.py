import factory

from apps.funds.tests.factories import FundFactory, UserFactory
from apps.payments.models import Payment


class PaymentFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Payment

    fund = factory.SubFactory(FundFactory)
    user = factory.SubFactory(UserFactory)
    amount_kobo = 10000
    reference = factory.Sequence(lambda number: f"payment-{number}")
