from urllib.parse import quote, urlencode

from django.conf import settings
from django.db import models


class TeamsWorkspace(models.Model):
    """The iso42001ready team in one organization's (tenant's) Microsoft Teams."""

    class Status(models.TextChoices):
        CREATING = "creating", "Creating"
        PROVISIONING = "provisioning", "Provisioning"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"
        REMOVED = "removed", "App removed"

    # One iso42001ready team per Microsoft tenant: the team the iso42001ready Teams app
    # was last installed into.
    tenant_id = models.CharField(max_length=64, unique=True)
    team_id = models.CharField(max_length=64, blank=True, default="")
    team_name = models.CharField(max_length=256, blank=True, default="")
    dashboard_channel_id = models.CharField(max_length=128, blank=True, default="")
    # Link the login popup opens: the dashboard channel, else the team.
    web_url = models.URLField(max_length=2000, blank=True, default="")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CREATING)
    # Whether the iso42001ready Teams app (bot) is currently added to the team.
    bot_installed = models.BooleanField(default=False)
    # Version of the iso42001ready app known to be in the team ("" = not known).
    app_version = models.CharField(max_length=20, blank=True, default="")
    # People whose sign-in could not bring the app up to app_package.APP_VERSION
    # (no admin approval, or no Teams admin role): {"version": ..., "tried": [oid, ...]}.
    # They are not asked again for that version; an admin's approval clears it.
    app_update = models.JSONField(default=dict, blank=True)
    # Answers from the onboarding cards (regions, plan, organisation, ...).
    onboarding = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "teams_workspaces"

    def __str__(self):
        return f"{self.team_name or 'iso42001ready'} ({self.tenant_id}, {self.status})"

    def app_outdated(self):
        from .app_package import APP_VERSION

        return self.app_version != APP_VERSION

    def update_tried(self, oid):
        from .app_package import APP_VERSION

        update = self.app_update or {}
        return update.get("version") == APP_VERSION and oid in update.get("tried", [])

    def mark_update_tried(self, oid):
        from .app_package import APP_VERSION

        update = self.app_update or {}
        tried = update.get("tried", []) if update.get("version") == APP_VERSION else []
        self.app_update = {"version": APP_VERSION, "tried": [*tried, oid][-200:]}
        self.save(update_fields=["app_update", "updated_at"])

    def teams_link(self):
        """
        Link that opens ISO42001 Dashboard in the Teams tab. Built in Microsoft's
        documented deep-link format on teams.microsoft.com: Graph's own webUrl
        (teams.cloud.microsoft) loses the channel and lands on the last Chat.
        """
        if not (self.team_id and self.dashboard_channel_id):
            return self.web_url
        query = urlencode({"groupId": self.team_id, "tenantId": self.tenant_id})
        channel = quote(self.dashboard_channel_id, safe="")
        return (
            f"https://teams.microsoft.com/l/channel/{channel}/{quote('ISO42001 Dashboard')}?{query}"
        )


class TeamsSignup(models.Model):
    """
    One organisation's way through the Teams onboarding cards (screens 2 to 15): its
    answers on screens 2 to 5 and when it reached each later step. The answers the
    rest of the app reads (setup, policy, trial) stay on TeamsWorkspace.onboarding.
    """

    tenant_id = models.CharField(max_length=64, unique=True)
    # Furthest screen reached; Back never lowers it.
    step = models.PositiveSmallIntegerField(default=0)
    # Team setup finished (Finish setup on screen 13).
    completed = models.BooleanField(default=False)
    # Screen 2
    regions = models.JSONField(default=list, blank=True)
    email = models.CharField(max_length=200, blank=True, default="")
    # Where the email came from: "login" (iso42001ready sign-in), "teams" (Teams
    # profile), "typed" (entered or changed by the person).
    email_source = models.CharField(max_length=10, blank=True, default="")
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    # Screen 3
    plan = models.CharField(max_length=10, blank=True, default="")
    org = models.CharField(max_length=60, blank=True, default="")
    privacy_accepted_at = models.DateTimeField(null=True, blank=True)
    # Screen 4
    consent_accepted_at = models.DateTimeField(null=True, blank=True)
    consented_permissions = models.JSONField(default=list, blank=True)
    # Screen 5: "start" (the setup forms) or "defaults"
    choice = models.CharField(max_length=10, blank=True, default="")
    installed_at = models.DateTimeField(null=True, blank=True)
    # Screens 6 to 10
    setup_saved_at = models.DateTimeField(null=True, blank=True)
    policy_created_at = models.DateTimeField(null=True, blank=True)
    policy_ready_at = models.DateTimeField(null=True, blank=True)
    last_policy_edit_at = models.DateTimeField(null=True, blank=True)
    compare_viewed_at = models.DateTimeField(null=True, blank=True)
    trial_started_at = models.DateTimeField(null=True, blank=True)
    # Screens 11 to 15: team setup, the hub and the welcome post
    people_saved_at = models.DateTimeField(null=True, blank=True)
    alerts_saved_at = models.DateTimeField(null=True, blank=True)
    setup_finished_at = models.DateTimeField(null=True, blank=True)
    checklist_done = models.PositiveSmallIntegerField(default=0)
    checklist_saved_at = models.DateTimeField(null=True, blank=True)
    welcome_posted_at = models.DateTimeField(null=True, blank=True)
    # Real use after setup: AI systems registered and evidence recorded
    first_system_at = models.DateTimeField(null=True, blank=True)
    systems_count = models.PositiveIntegerField(default=0)
    first_evidence_at = models.DateTimeField(null=True, blank=True)
    evidence_count = models.PositiveIntegerField(default=0)
    # Reports and the library: when the organisation last used them
    report_viewed_at = models.DateTimeField(null=True, blank=True)
    iso_viewed_at = models.DateTimeField(null=True, blank=True)
    library_searched_at = models.DateTimeField(null=True, blank=True)
    # Reviews of high-risk systems, downloads, and what the daily job posted
    reviews_decided = models.PositiveIntegerField(default=0)
    last_review_at = models.DateTimeField(null=True, blank=True)
    register_downloaded_at = models.DateTimeField(null=True, blank=True)
    calendar_downloaded_at = models.DateTimeField(null=True, blank=True)
    last_reminder_at = models.DateTimeField(null=True, blank=True)
    last_digest_at = models.DateTimeField(null=True, blank=True)
    # {"name", "aad"} of whoever pressed the last button
    updated_by = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "teams_signups"

    def __str__(self):
        return f"{self.org or self.tenant_id} (step {self.step})"


# --- AI systems, evidence, reviews, people, access requests, law updates ------------------
# Each row also keeps the record as the Teams cards use it (`data`), so the cards read
# exactly what they wrote; the other fields are there to list, filter and search.


class AISystem(models.Model):
    """One AI system an organisation registered (screen 19)."""

    tenant_id = models.CharField(max_length=64, db_index=True)
    system_id = models.CharField(max_length=64)
    name = models.CharField(max_length=80, blank=True, default="")
    owner_name = models.CharField(max_length=200, blank=True, default="")
    review_status = models.CharField(max_length=20, blank=True, default="")
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ai_systems"
        constraints = [
            models.UniqueConstraint(fields=["tenant_id", "system_id"], name="one_system_per_id")
        ]

    def __str__(self):
        return f"{self.name or self.system_id} ({self.tenant_id})"


class AIEvidence(models.Model):
    """Evidence for one control, for one system ("" when organisation-wide)."""

    tenant_id = models.CharField(max_length=64, db_index=True)
    control = models.CharField(max_length=20)
    system_id = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=20, blank=True, default="")
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ai_evidence"
        verbose_name_plural = "AI evidence"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_id", "control", "system_id"], name="one_record_per_control"
            )
        ]

    def __str__(self):
        return f"{self.control} {self.status} ({self.system_id or 'organisation'})"


class AIReview(models.Model):
    """One review decision on a high-risk system: approved, changes or sent again."""

    tenant_id = models.CharField(max_length=64, db_index=True)
    system_id = models.CharField(max_length=64)
    status = models.CharField(max_length=20)
    note = models.TextField(blank=True, default="")
    message = models.TextField(blank=True, default="")
    by = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "ai_reviews"

    def __str__(self):
        return f"{self.system_id}: {self.status}"


class TeamMember(models.Model):
    """A person's role in an organisation's iso42001ready team."""

    class Role(models.TextChoices):
        ADMIN = "admins", "Admin"
        COMPLIANCE = "compliance", "Compliance"
        CONTRIBUTOR = "owners", "Contributor"
        VIEWER = "viewers", "Viewer"

    tenant_id = models.CharField(max_length=64, db_index=True)
    aad = models.CharField(max_length=64)
    name = models.CharField(max_length=200, blank=True, default="")
    role = models.CharField(max_length=20, choices=Role.choices)
    added_by = models.JSONField(default=dict, blank=True)
    welcomed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "team_members"
        constraints = [
            models.UniqueConstraint(fields=["tenant_id", "aad"], name="one_role_per_person")
        ]

    def __str__(self):
        return f"{self.name or self.aad}: {self.get_role_display()}"


class AccessRequest(models.Model):
    """Someone asking an admin for a higher role (screens 37 and 46)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting"
        GRANTED = "granted", "Granted"
        DECLINED = "declined", "Declined"

    tenant_id = models.CharField(max_length=64, db_index=True)
    aad = models.CharField(max_length=64)
    name = models.CharField(max_length=200, blank=True, default="")
    need = models.CharField(max_length=20, choices=TeamMember.Role.choices)
    wanted = models.CharField(max_length=40, blank=True, default="")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    decided_by = models.JSONField(default=dict, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "access_requests"

    def __str__(self):
        return f"{self.name or self.aad} → {self.get_need_display()} ({self.status})"


class LawUpdate(models.Model):
    """
    A law's library entry as last seen (tenant_id "") and, per organisation, the update
    posted to it (once per change).
    """

    tenant_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    law_code = models.CharField(max_length=40)
    fingerprint = models.CharField(max_length=64)
    changes = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "law_updates"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_id", "law_code", "fingerprint"], name="one_post_per_change"
            )
        ]

    def __str__(self):
        return f"{self.law_code} {self.fingerprint[:8]} ({self.tenant_id or 'library'})"
