from django.contrib import admin

from .models import Fund, Membership


@admin.register(Fund)
class FundAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "admin", "balance_kobo", "target_kobo", "member_cap", "invite_enabled", "invite_expires_at", "created_at")
    search_fields = ("name", "purpose")
    readonly_fields = ("balance_kobo",)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("fund", "user", "share_kobo", "share_is_custom", "joined_at")
    list_filter = ("share_is_custom",)

    def has_delete_permission(self, request, obj=None):
        return False
