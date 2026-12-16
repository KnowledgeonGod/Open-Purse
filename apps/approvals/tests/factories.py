import factory

from apps.approvals.models import Approval, SpendingRequest
from apps.funds.tests.factories import FundFactory, UserFactory


class SpendingRequestFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = SpendingRequest

    fund = factory.SubFactory(FundFactory)
    requester = factory.SubFactory(UserFactory)
    amount_kobo = 10000
    purpose = "Shared expense"


class ApprovalFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Approval

    request = factory.SubFactory(SpendingRequestFactory)
    approver = factory.SubFactory(UserFactory)
    approved = True
