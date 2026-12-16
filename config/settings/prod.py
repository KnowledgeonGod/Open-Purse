from .base import *
from django.core.exceptions import ImproperlyConfigured

DEBUG = False
if not DATABASES.get("default") or DATABASES["default"].get("ENGINE") != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Production requires DATABASE_URL configured for PostgreSQL.")
if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY must be configured")
if not ALLOWED_HOSTS:
    raise RuntimeError("ALLOWED_HOSTS must be configured")
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
