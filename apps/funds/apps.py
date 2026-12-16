from django.apps import AppConfig


class FundsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.funds"

    def ready(self):
        from apps.core.auth_handoff import register_invite_completion_handler

        from .auth import complete_pending_invite

        register_invite_completion_handler(complete_pending_invite)
