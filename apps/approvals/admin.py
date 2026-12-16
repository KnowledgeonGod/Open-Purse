from django.contrib import admin

from .models import Approval, SpendingRequest


class ImmutableApprovalAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(Approval, ImmutableApprovalAdmin)
admin.site.register(SpendingRequest, ImmutableApprovalAdmin)
