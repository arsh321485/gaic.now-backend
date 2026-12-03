from urllib.parse import quote, urlencode

from django.conf import settings
from django.db import models


class TeamsWorkspace(models.Model):
    """The GAIC.now team in one organization's (tenant's) Microsoft Teams."""

    class Status(models.TextChoices):
        CREATING = "creating", "Creating"
        PROVISIONING = "provisioning", "Provisioning"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"
        REMOVED = "removed", "App removed"

    # One GAIC.now team per Microsoft tenant: the team the gaic.now Teams app
    # was last installed into.
    tenant_id = models.CharField(max_length=64, unique=True)
    team_id = models.CharField(max_length=64, blank=True, default="")
    team_name = models.CharField(max_length=256, blank=True, default="")
    dashboard_channel_id = models.CharField(max_length=128, blank=True, default="")
    # Link the login popup opens: the dashboard channel, else the team.
    web_url = models.URLField(max_length=2000, blank=True, default="")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CREATING)
    # Whether the gaic.now Teams app (bot) is currently added to the team.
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
        return f"{self.team_name or 'GAIC.now'} ({self.tenant_id}, {self.status})"

    def teams_link(self):
        """
        Link that opens GAIC Dashboard in the Teams tab. Built in Microsoft's
        documented deep-link format on teams.microsoft.com: Graph's own webUrl
        (teams.cloud.microsoft) loses the channel and lands on the last Chat.
        """
        if not (self.team_id and self.dashboard_channel_id):
            return self.web_url
        query = urlencode({"groupId": self.team_id, "tenantId": self.tenant_id})
        channel = quote(self.dashboard_channel_id, safe="")
        return f"https://teams.microsoft.com/l/channel/{channel}/{quote('GAIC Dashboard')}?{query}"
