import ipaddress

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from apps.core.events import get_event_recorder

from .models import Payment, WebhookEvent
from .providers.factory import get_provider
from .providers.novac import NovacNetworkError, NovacProviderError
from .services import verify_and_confirm_payment


def _client_ip(request):
    remote = request.META.get("REMOTE_ADDR", "")
    hops = settings.NOVAC_TRUSTED_PROXY_HOPS
    if hops < 0:
        return None
    if not hops:
        return remote
    try:
        remote_address = ipaddress.ip_address(remote)
        trusted_proxies = [ipaddress.ip_network(value, strict=False) for value in settings.NOVAC_TRUSTED_PROXY_IPS]
    except (ValueError, TypeError):
        return None
    if not any(remote_address in network for network in trusted_proxies):
        return None
    forwarded = request.headers.get("X-Forwarded-For", "")
    chain = [part.strip() for part in forwarded.split(",") if part.strip()]
    if len(chain) < hops:
        return None
    candidate = chain[-hops]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def _ip_allowed(request):
    configured = settings.NOVAC_WEBHOOK_ALLOWED_IPS
    if not configured:
        return True
    address_text = _client_ip(request)
    try:
        address = ipaddress.ip_address(address_text)
        networks = [ipaddress.ip_network(value, strict=False) for value in configured]
    except (ValueError, TypeError):
        return False
    return any(address in network for network in networks)


@csrf_exempt
@require_POST
@ratelimit(key="ip", rate="120/h", method="POST", block=True)
def novac_webhook(request):
    if len(request.body) > 65_536:
        return HttpResponse(status=413)
    if not _ip_allowed(request):
        return JsonResponse({"error": "Webhook source is not allowed."}, status=403)
    notification = get_provider().parse_webhook(body=request.body)
    if notification is None:
        return JsonResponse({"error": "Invalid webhook notification."}, status=400)

    provider_name = "novac"
    try:
        with transaction.atomic():
            event, created = WebhookEvent.objects.get_or_create(
                provider=provider_name,
                event_id=notification.event_id,
                defaults={"reference": notification.reference, "payload": notification.safe_payload},
            )
    except IntegrityError:
        created = False
        event = WebhookEvent.objects.get(provider=provider_name, event_id=notification.event_id)
    if not created and event.processed:
        return JsonResponse({"status": "duplicate"})

    try:
        payment = Payment.objects.filter(reference=notification.reference).first()
        if payment is not None:
            verify_and_confirm_payment(reference=payment.reference, event_recorder=get_event_recorder())
    except NovacNetworkError:
        # Keep the notification unprocessed so Novac's retry or the local command can retry.
        return JsonResponse({"error": "Payment verification is temporarily unavailable."}, status=503)
    except (NovacProviderError, ValueError):
        # A webhook is only a hint. A mismatch is stored and acknowledged, never credited.
        pass
    except Payment.DoesNotExist:
        pass

    WebhookEvent.objects.filter(pk=event.pk).update(processed=True)
    return JsonResponse({"status": "accepted"})
