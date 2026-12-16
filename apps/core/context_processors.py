from django.conf import settings


def demo_mode(request):
    return {
        "novac_test_mode": settings.NOVAC_ENV == "test",
        "payment_provider": settings.PAYMENT_PROVIDER,
    }
