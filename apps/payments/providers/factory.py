from django.conf import settings

from .fake import FakeProvider
from .novac import NovacProvider


def get_provider():
    if settings.PAYMENT_PROVIDER == "fake":
        if not settings.DEBUG:
            raise RuntimeError("Fake payment provider is forbidden in production.")
        return FakeProvider()
    if settings.PAYMENT_PROVIDER == "novac":
        return NovacProvider()
    raise ValueError(f"Unsupported payment provider: {settings.PAYMENT_PROVIDER}")
