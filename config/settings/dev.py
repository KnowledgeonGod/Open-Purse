from .base import *
from django.core.exceptions import ImproperlyConfigured

DEBUG = True
if not DATABASE_URL_FROM_DOTENV:
    raise ImproperlyConfigured("Local development requires DATABASE_URL in the project .env file.")
if DATABASES.get("default", {}).get("ENGINE") != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Local development requires DATABASE_URL in .env to use PostgreSQL.")
SECRET_KEY = SECRET_KEY or "dev-only-insecure-secret-key-replace-before-production"
ALLOWED_HOSTS = ALLOWED_HOSTS or ["localhost", "127.0.0.1"]
PAYMENT_PROVIDER = PAYMENT_PROVIDER or "fake"
NOVAC_ENV = NOVAC_ENV or "test"
