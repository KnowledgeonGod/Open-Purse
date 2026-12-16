import logging
import uuid
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger("open_purse.requests")


def _form_action_sources():
    sources = ["'self'"]
    if settings.PAYMENT_PROVIDER != "novac":
        return sources
    for origin in settings.NOVAC_CHECKOUT_ORIGINS:
        parsed = urlsplit(origin)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            raise ImproperlyConfigured("NOVAC_CHECKOUT_ORIGINS must contain HTTPS origins only, without paths or credentials.")
        normalized_origin = f"https://{parsed.hostname}"
        if parsed.port:
            normalized_origin += f":{parsed.port}"
        if normalized_origin not in sources:
            sources.append(normalized_origin)
    return sources


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.request_id = uuid.uuid4().hex
        response = self.get_response(request)
        response["X-Request-ID"] = request.request_id
        form_action = " ".join(_form_action_sources())
        response["Content-Security-Policy"] = f"default-src 'self'; img-src 'self' data:; style-src 'self'; form-action {form_action}; frame-ancestors 'none'; base-uri 'self'"
        response["Referrer-Policy"] = "same-origin"
        logger.info(
            "request_complete",
            extra={"request_id": request.request_id, "method": request.method, "status": response.status_code},
        )
        return response
