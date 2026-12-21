"""
Automatic Teams setup: create (or find) the organization's "iso42001ready" team,
with its channels, using the signed-in user's delegated Graph token.

Runs as its own step after Microsoft login (apps.users.microsoft), asking for
Team.Create, Team.ReadBasic.All and Channel.ReadBasic.All only; none need an
admin by default, and if an organization's policy does require one, only this
step stops; the login has already succeeded. The token is never stored.

The channels are created together with the team (part of the create request),
so Channel.Create, which does need an admin, is not used. Teams creates a team
asynchronously (HTTP 202), so we poll briefly until it is readable; if it is
still provisioning, the next sign-in picks it up.

Once the team is ready, the iso42001ready Teams app (the bot) is installed into it
too, with its RSC permissions consented by the user (the team's owner), so the
bot posts the onboarding cards in ISO42001 Dashboard without anyone adding the app
by hand. If that install fails, the team still works and the app can be added
from Teams.

Nothing here raises: failures are recorded on the TeamsWorkspace and reported
as a status.
"""

import logging
import re
import time
from urllib.parse import quote

import requests
from django.conf import settings
from django.db import IntegrityError

from .install import CHANNELS, DASHBOARD_NAMES, RSC_PERMISSIONS
from .models import TeamsWorkspace

logger = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Team.Create", "Team.ReadBasic.All", "Channel.ReadBasic.All", "AppCatalog.Read.All"]
# Installing the app also needs TeamsAppInstallation.ReadWriteSelfForTeam, which
# requires admin consent, so it is never requested (asking would block setup).
# Where an admin has granted it for the organization, Microsoft includes it in
# the token anyway and install_app() succeeds; elsewhere the install is refused
# and the app is added to the team from Teams instead.
INSTALL_ATTEMPTS = 4
TEAM_NAME = "iso42001ready"
# The team's name before the iso42001ready rename: an organisation that has it keeps it.
TEAM_NAMES = [TEAM_NAME, "GAIC.now"]
TEAM_DESCRIPTION = "iso42001ready: AI governance and compliance updates for your organization."
TIMEOUT = 10
# Total wait for a new team to become readable: POLL_ATTEMPTS * POLL_INTERVAL seconds.
POLL_ATTEMPTS = 8
POLL_INTERVAL = 3
# Looks for the ISO42001 Dashboard channel once the team is readable.
CHANNEL_ATTEMPTS = 5


def _graph(method, path, token, **kwargs):
    return requests.request(
        method,
        f"{GRAPH}{path}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=TIMEOUT,
        **kwargs,
    )


def _result(workspace, status=None):
    return {
        "status": status or workspace.status,
        "team_id": workspace.team_id,
        "team_name": workspace.team_name or TEAM_NAME,
        "web_url": workspace.web_url,
    }


def _read_team(token, team_id):
    """The team if this user can see it and it is provisioned, else None."""
    resp = _graph("GET", f"/teams/{team_id}?$select=id,displayName,webUrl", token)
    return resp.json() if resp.status_code == 200 else None


def _dashboard_channel(token, team_id):
    # A just-created team lists its channels a few seconds after the team
    # itself becomes readable, so look a few times before giving up.
    for attempt in range(CHANNEL_ATTEMPTS):
        if attempt:
            time.sleep(POLL_INTERVAL)
        resp = _graph("GET", f"/teams/{team_id}/channels?$select=id,displayName,webUrl", token)
        if resp.status_code != 200:
            continue
        for channel in resp.json().get("value", []):
            if (channel.get("displayName") or "").lower() in {n.lower() for n in DASHBOARD_NAMES}:
                return channel
    return None


def _mark_ready(workspace, team, token):
    workspace.team_id = team["id"]
    workspace.team_name = team.get("displayName") or TEAM_NAME
    workspace.web_url = team.get("webUrl") or ""
    try:
        dashboard = _dashboard_channel(token, workspace.team_id)
    except Exception:
        logger.exception("Finding ISO42001 Dashboard failed for team %s", workspace.team_id)
        dashboard = None
    if dashboard:
        workspace.dashboard_channel_id = dashboard.get("id") or ""
        workspace.web_url = dashboard.get("webUrl") or workspace.web_url
    workspace.status = TeamsWorkspace.Status.READY
    workspace.error = ""
    workspace.save()
    return _result(workspace)


def _mark_failed(workspace, error):
    workspace.status = TeamsWorkspace.Status.FAILED
    workspace.error = error[:2000]
    workspace.save(update_fields=["status", "error", "updated_at"])
    return _result(workspace)


def _find_joined_team(token):
    """An existing iso42001ready team the user is already a member of."""
    resp = _graph("GET", "/me/joinedTeams?$select=id,displayName", token)
    if resp.status_code != 200:
        return None
    for team in resp.json().get("value", []):
        if (team.get("displayName") or "").strip().lower() in {n.lower() for n in TEAM_NAMES}:
            return team
    return None


def _create_team(token, workspace):
    resp = _graph(
        "POST",
        "/teams",
        token,
        json={
            "template@odata.bind": f"{GRAPH}/teamsTemplates('standard')",
            "displayName": TEAM_NAME,
            "description": TEAM_DESCRIPTION,
            "visibility": "private",
            "channels": [
                {"displayName": name, "description": description, "isFavoriteByDefault": True}
                for name, description in CHANNELS
            ],
        },
    )
    if resp.status_code not in (201, 202):
        logger.warning(
            "iso42001ready team creation failed: %s %s", resp.status_code, resp.text[:300]
        )
        return _mark_failed(workspace, f"Create team failed ({resp.status_code}): {resp.text}")

    # 202: the new id is in Content-Location / Location, e.g. "/teams('<id>')".
    location = resp.headers.get("Content-Location") or resp.headers.get("Location") or ""
    match = re.search(r"teams\('([^']+)'\)", location)
    if not match:
        return _mark_failed(workspace, f"Team created but no team id in response: {location}")

    workspace.team_id = match.group(1)
    workspace.team_name = TEAM_NAME
    workspace.status = TeamsWorkspace.Status.PROVISIONING
    workspace.save(update_fields=["team_id", "team_name", "status", "updated_at"])

    for _ in range(POLL_ATTEMPTS):
        time.sleep(POLL_INTERVAL)
        team = _read_team(token, workspace.team_id)
        if team:
            return _mark_ready(workspace, team, token)
    return _result(workspace)


def _catalog_app_id(token):
    """The iso42001ready app's id in this organization's Teams app catalog."""
    flt = quote(f"externalId eq '{settings.TEAMS_APP_ID}'")
    resp = _graph("GET", f"/appCatalogs/teamsApps?$filter={flt}&$select=id", token)
    if resp.status_code != 200:
        logger.warning("Looking up iso42001ready in the app catalog failed: %s", resp.status_code)
        return None
    apps = resp.json().get("value", [])
    return apps[0]["id"] if apps else None


def install_app(token, team_id):
    """
    Add the iso42001ready Teams app (bot) to the team, consenting its RSC permissions
    as the signed-in team owner. Teams then sends the bot its install event, and
    the bot posts the onboarding card in ISO42001 Dashboard. Returns True on success.
    """
    app_id = _catalog_app_id(token)
    if not app_id:
        logger.warning("iso42001ready is not in this organization's Teams app catalog")
        return False
    body = {
        "teamsApp@odata.bind": f"{GRAPH}/appCatalogs/teamsApps/{app_id}",
        "consentedPermissionSet": {
            "resourceSpecificPermissions": [
                {"permissionValue": name, "permissionType": "Application"}
                for name in RSC_PERMISSIONS
            ]
        },
    }
    for attempt in range(INSTALL_ATTEMPTS):
        if attempt:
            time.sleep(POLL_INTERVAL)  # a brand-new team may not accept apps yet
        resp = _graph("POST", f"/teams/{team_id}/installedApps", token, json=body)
        if resp.status_code in (200, 201, 204, 409):  # 409: already installed
            return True
        if resp.status_code not in (404, 429, 500, 502, 503):
            break
    logger.warning(
        "Installing iso42001ready into team %s failed: %s %s",
        team_id,
        resp.status_code,
        resp.text[:300],
    )
    return False


def ensure_gaic_team(access_token, user, tenant_id):
    """
    Make sure the user's organization has a iso42001ready team with the iso42001ready app
    in it, and return {"status", "team_id", "team_name", "web_url"}. Status is
    one of: ready, provisioning, not_member (team exists but this user is not
    in it), failed.
    """
    result = _ensure_team(access_token, user, tenant_id)
    if result["status"] == TeamsWorkspace.Status.READY:
        workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
        if workspace and not workspace.bot_installed:
            try:
                install_app(access_token, workspace.team_id)
            except Exception:
                logger.exception("Installing iso42001ready failed for tenant %s", tenant_id)
    return result


def _ensure_team(access_token, user, tenant_id):
    try:
        workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()

        if workspace and workspace.team_id:
            team = _read_team(access_token, workspace.team_id)
            if team:
                return _mark_ready(workspace, team, access_token)
            if workspace.status == TeamsWorkspace.Status.PROVISIONING:
                return _result(workspace)
            if workspace.status == TeamsWorkspace.Status.READY:
                # The team exists, but this user cannot see it.
                return _result(workspace, status="not_member")
            # A failed or removed team that no longer resolves: set it up again.

        joined = _find_joined_team(access_token)
        if joined:
            if not workspace:
                workspace = TeamsWorkspace(tenant_id=tenant_id, created_by=user)
            team = _read_team(access_token, joined["id"]) or joined
            return _mark_ready(workspace, team, access_token)

        if not workspace:
            try:
                workspace = TeamsWorkspace.objects.create(tenant_id=tenant_id, created_by=user)
            except IntegrityError:
                # Another sign-in from this organization is creating it right now.
                workspace = TeamsWorkspace.objects.get(tenant_id=tenant_id)
                return _result(workspace, status=TeamsWorkspace.Status.PROVISIONING)
        else:
            workspace.status = TeamsWorkspace.Status.CREATING
            workspace.error = ""
            workspace.created_by = workspace.created_by or user
            workspace.save()

        return _create_team(access_token, workspace)
    except Exception:
        logger.exception("iso42001ready team setup failed for tenant %s", tenant_id)
        return {"status": "failed", "team_id": "", "team_name": TEAM_NAME, "web_url": ""}
