from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


class Command(BaseCommand):
    help = "Show the configured database vendor, host, and migration status without credentials."

    def handle(self, *args, **options):
        vendor = connection.vendor
        host = connection.settings_dict.get("HOST") or "(local)"
        self.stdout.write(f"Database vendor: {vendor}")
        self.stdout.write(f"Database host: {host}")
        try:
            executor = MigrationExecutor(connection)
            pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
        except Exception as exc:
            raise CommandError(
                f"Migration status unavailable for {vendor} at {host} ({type(exc).__name__}); connection details hidden."
            ) from None
        self.stdout.write(f"Migrations fully applied: {'yes' if not pending else 'no'}")
