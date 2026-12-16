from django.contrib import admin

from .models import LedgerEntry


@admin.register(LedgerEntry)
class LedgerEntryAdmin(admin.ModelAdmin):
    list_display = ("fund", "sequence", "event_type", "created_at")
    readonly_fields = ("fund", "sequence", "event_type", "payload", "prev_hash", "hash", "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
