from django.contrib import admin

from .models import TeamsSignup, TeamsWorkspace


@admin.register(TeamsWorkspace)
class TeamsWorkspaceAdmin(admin.ModelAdmin):
    list_display = ("team_name", "tenant_id", "status", "created_by", "updated_at")
    list_filter = ("status",)
    search_fields = ("tenant_id", "team_id", "team_name")
    readonly_fields = ("created_at", "updated_at")


@admin.register(TeamsSignup)
class TeamsSignupAdmin(admin.ModelAdmin):
    list_display = ("org", "tenant_id", "step", "plan", "completed", "updated_at")
    list_filter = ("step", "plan", "completed")
    search_fields = ("tenant_id", "org", "email")
    readonly_fields = ("created_at", "updated_at")
