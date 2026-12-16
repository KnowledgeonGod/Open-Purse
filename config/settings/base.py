from pathlib import Path
import os

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[2]
env = environ.Env(DEBUG=(bool, False))
# Prefer the project .env DATABASE_URL over a stale terminal override. Other
# settings keep the usual process-environment-over-dotenv precedence.
process_database_url = os.environ.pop("DATABASE_URL", None)
environ.Env.read_env(BASE_DIR / ".env")
dotenv_database_url = os.environ.get("DATABASE_URL", "")
DATABASE_URL_FROM_DOTENV = bool(dotenv_database_url)
DATABASE_URL_TERMINAL_OVERRIDE_IGNORED = bool(process_database_url and dotenv_database_url)
database_url = dotenv_database_url or process_database_url or ""
if database_url:
    os.environ["DATABASE_URL"] = database_url
else:
    os.environ.pop("DATABASE_URL", None)

SECRET_KEY = env("DJANGO_SECRET_KEY", default="")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[])
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "apps.accounts", "apps.funds", "apps.payments", "apps.approvals", "apps.ledger", "apps.core",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "apps.core.middleware.SecurityHeadersMiddleware", "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [BASE_DIR / "templates"], "APP_DIRS": True, "OPTIONS": {"context_processors": ["django.template.context_processors.request", "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages", "apps.core.context_processors.demo_mode"]}}]
WSGI_APPLICATION = "config.wsgi.application"
_IS_TEST_SETTINGS = os.environ.get("DJANGO_SETTINGS_MODULE", "").endswith(".test")
if _IS_TEST_SETTINGS:
    # Tests are always isolated from any DATABASE_URL, including a real Neon URL.
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
elif database_url:
    try:
        DATABASES = {"default": env.db_url()}
    except Exception:
        raise ImproperlyConfigured("DATABASE_URL must be a valid PostgreSQL database URL.") from None
else:
    DATABASES = {}
if DATABASES.get("default", {}).get("ENGINE") == "django.db.backends.postgresql":
    database_settings = DATABASES["default"]
    database_host = database_settings.get("HOST", "")
    uses_transaction_pooler = "pooler" in database_host.lower()
    # PgBouncer/Neon transaction pooling requires short-lived Django connections.
    database_settings["CONN_MAX_AGE"] = 0 if uses_transaction_pooler else 60
    database_settings["DISABLE_SERVER_SIDE_CURSORS"] = uses_transaction_pooler
del database_url, dotenv_database_url, process_database_url
AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [{"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"}, {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"}, {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"}, {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"}]
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "media/"
MEDIA_ROOT = env("MEDIA_ROOT", default="") or str(BASE_DIR / "media")
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
if DEBUG:
    # Development uses unhashed static paths so a fresh checkout needs no
    # collectstatic step. Production retains WhiteNoise's hashed manifest.
    STORAGES["staticfiles"] = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "login"
PAYMENT_PROVIDER = env("PAYMENT_PROVIDER", default="fake")
NOVAC_ENV = env("NOVAC_ENV", default="test")
NOVAC_PUBLIC_KEY = env("NOVAC_PUBLIC_KEY", default="")
NOVAC_SECRET_KEY = env("NOVAC_SECRET_KEY", default="")
NOVAC_CHECKOUT_ORIGINS = env.list("NOVAC_CHECKOUT_ORIGINS", default=["https://checkout.novacpayment.com"])
SITE_BASE_URL = env("SITE_BASE_URL", default="http://127.0.0.1:8000").rstrip("/")
BREVO_API_KEY = env("BREVO_API_KEY", default="")
MAIL_FROM = env("MAIL_FROM", default="")
MAIL_FROM_NAME = env("MAIL_FROM_NAME", default="Open Purse")
NOVAC_WEBHOOK_ALLOWED_IPS = env.list("NOVAC_WEBHOOK_ALLOWED_IPS", default=[])
# Only trust X-Forwarded-For from an explicitly configured proxy address.
NOVAC_TRUSTED_PROXY_IPS = env.list("NOVAC_TRUSTED_PROXY_IPS", default=[])
NOVAC_TRUSTED_PROXY_HOPS = env.int("NOVAC_TRUSTED_PROXY_HOPS", default=0)
DATA_UPLOAD_MAX_MEMORY_SIZE = 1_048_576
FILE_UPLOAD_MAX_MEMORY_SIZE = 2_097_152
RATELIMIT_ENABLE = True
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "apps.core.logging.JsonFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
    "loggers": {
        "open_purse.requests": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "open_purse.database": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "open_purse.novac": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
