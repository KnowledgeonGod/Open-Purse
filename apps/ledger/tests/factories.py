import factory

from apps.funds.tests.factories import FundFactory
from apps.ledger.models import LedgerEntry


class LedgerEntryFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = LedgerEntry

    fund = factory.SubFactory(FundFactory)
    sequence = factory.Sequence(lambda number: number + 1)
    event_type = "example"
    payload = factory.LazyFunction(dict)
    prev_hash = "0" * 64
    hash = factory.Sequence(lambda number: f"{number:064x}")
