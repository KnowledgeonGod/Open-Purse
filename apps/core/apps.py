import logging

from django.apps import AppConfig
from django.conf import settings
from django.db import connection


logger = logging.getLogger("open_purse.database")


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"

    def ready(self):
        vendor = connection.vendor
        host = connection.settings_dict.get("HOST") or "(local)"
        if settings.DATABASE_URL_TERMINAL_OVERRIDE_IGNORED:
            logger.warning(
                "Ignored process DATABASE_URL in favor of project .env; active database vendor=%s host=%s",
                vendor,
                host,
            )
        logger.info("Database configured vendor=%s host=%s", vendor, host)
