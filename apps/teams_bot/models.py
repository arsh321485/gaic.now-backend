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
