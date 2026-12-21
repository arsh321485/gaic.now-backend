from django.contrib import admin

from .models import (
    AccessRequest,
    AIEvidence,
    AIReview,
    AISystem,
    LawUpdate,
    TeamMember,
    TeamsSignup,
    TeamsWorkspace,
)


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


@admin.register(AISystem)
class AISystemAdmin(admin.ModelAdmin):
    list_display = ("name", "owner_name", "review_status", "tenant_id", "updated_at")
    list_filter = ("review_status",)
    search_fields = ("name", "owner_name", "tenant_id")


@admin.register(AIEvidence)
class AIEvidenceAdmin(admin.ModelAdmin):
    list_display = ("control", "status", "system_id", "tenant_id", "updated_at")
    list_filter = ("status", "control")
    search_fields = ("control", "tenant_id", "system_id")


@admin.register(AIReview)
class AIReviewAdmin(admin.ModelAdmin):
    list_display = ("system_id", "status", "tenant_id", "created_at")
    list_filter = ("status",)


@admin.register(TeamMember)
class TeamMemberAdmin(admin.ModelAdmin):
    list_display = ("name", "role", "tenant_id", "welcomed_at")
    list_filter = ("role",)
    search_fields = ("name", "aad", "tenant_id")


@admin.register(AccessRequest)
class AccessRequestAdmin(admin.ModelAdmin):
    list_display = ("name", "need", "status", "tenant_id", "created_at")
    list_filter = ("status", "need")


@admin.register(LawUpdate)
class LawUpdateAdmin(admin.ModelAdmin):
    list_display = ("law_code", "tenant_id", "fingerprint", "created_at")
    search_fields = ("law_code", "tenant_id")
