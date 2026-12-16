from .base import *
from django.core.exceptions import ImproperlyConfigured

DEBUG = False
if not DATABASES.get("default") or DATABASES["default"].get("ENGINE") != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Production requires DATABASE_URL configured for PostgreSQL.")
if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY must be configured")
if not ALLOWED_HOSTS:
    raise RuntimeError("ALLOWED_HOSTS must be configured")
if PAYMENT_PROVIDER != "novac":
    raise ImproperlyConfigured("Production requires PAYMENT_PROVIDER=novac.")
if NOVAC_ENV != "test":
    raise ImproperlyConfigured("This deployment is locked to NOVAC_ENV=test to prevent real payments.")
if not NOVAC_PUBLIC_KEY:
    raise ImproperlyConfigured("NOVAC_PUBLIC_KEY must be configured with the Novac test public key.")
if not NOVAC_PUBLIC_KEY.startswith("nc_test"):
    raise ImproperlyConfigured("Production is locked to a Novac test public key; live keys are not accepted.")
if not SITE_BASE_URL.startswith("https://"):
    raise ImproperlyConfigured("SITE_BASE_URL must be the public HTTPS site URL in production.")
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
