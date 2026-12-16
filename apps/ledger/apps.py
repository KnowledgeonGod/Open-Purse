from django.apps import AppConfig


class LedgerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ledger"

    def ready(self):
        from apps.core.events import register_event_recorder

        from .events import LedgerEventRecorder
        from apps.core.ledger_status import register_ledger_verifier
        from .services import verify_chain

        register_event_recorder(LedgerEventRecorder())
        register_ledger_verifier(verify_chain)
