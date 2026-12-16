import factory
from django.contrib.auth import get_user_model

from apps.funds.models import Fund, Membership


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = get_user_model()

    username = factory.Sequence(lambda number: f"fund-user-{number}")


class FundFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Fund

    name = factory.Sequence(lambda number: f"Fund {number}")
    purpose = "Shared purpose"
    target_kobo = 100000
    admin = factory.SubFactory(UserFactory)


class MembershipFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Membership

    fund = factory.SubFactory(FundFactory)
    user = factory.SubFactory(UserFactory)
