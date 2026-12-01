"""
Create (or find) the "GAIC.now" team in the signed-in user's Microsoft Teams.

Runs during the Microsoft login callback with that login's delegated Graph
token (scopes Team.Create, Team.ReadBasic.All, Channel.Create,
Channel.ReadBasic.All); the token is never stored. Teams creates a team
asynchronously (HTTP 202), so we poll briefly for it to become readable; if it
is still provisioning, the next login picks it up.

The team gets the GAIC channels below; any that are missing (e.g. a team made
before a channel was added to the list) are created on the next login. The
popup opens the dashboard channel.

Nothing here raises: any failure is recorded on the TeamsWorkspace and
reported as a status, so a Teams problem never blocks the login itself.
"""

import logging
import re
import time

import requests
from django.db import IntegrityError

from .models import TeamsWorkspace

logger = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"
TEAM_NAME = "GAIC.now"
TEAM_DESCRIPTION = "GAIC.now: AI governance and compliance updates for your organization."
DASHBOARD_CHANNEL = "GAIC Dashboard"
CHANNELS = [
    (DASHBOARD_CHANNEL, "GAIC.now dashboard for your AI compliance status."),
    ("GAIC Governance", "AI governance obligations and policies."),
    ("GAIC Alerts", "New and upcoming AI regulation alerts and deadlines."),
    ("GAIC Reports", "GAIC.now compliance reports."),
]
TIMEOUT = 10
# Total wait for a new team to become readable: POLL_ATTEMPTS * POLL_INTERVAL seconds.
POLL_ATTEMPTS = 8
POLL_INTERVAL = 3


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


def _ensure_channels(token, team_id):
    """Create any missing GAIC channels; return the team's channels by lowercase name."""
    resp = _graph("GET", f"/teams/{team_id}/channels?$select=id,displayName,webUrl", token)
    if resp.status_code != 200:
        logger.warning("Listing channels of %s failed: %s", team_id, resp.status_code)
        return {}
    existing = {(c.get("displayName") or "").lower(): c for c in resp.json().get("value", [])}

    for name, description in CHANNELS:
        if name.lower() in existing:
            continue
        created = _graph(
            "POST",
            f"/teams/{team_id}/channels",
            token,
            json={"displayName": name, "description": description, "membershipType": "standard"},
        )
        if created.status_code in (200, 201):
            existing[name.lower()] = created.json()
        else:
            logger.warning(
                "Creating channel %r in %s failed: %s %s",
                name,
                team_id,
                created.status_code,
                created.text[:300],
            )
    return existing


def _mark_ready(workspace, team, token):
    workspace.team_id = team["id"]
    workspace.team_name = team.get("displayName") or TEAM_NAME
    workspace.web_url = team.get("webUrl") or ""
    try:
        dashboard = _ensure_channels(token, workspace.team_id).get(DASHBOARD_CHANNEL.lower())
    except Exception:
        logger.exception("Ensuring GAIC channels failed for team %s", workspace.team_id)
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
    """An existing GAIC.now team the user is already a member of."""
    resp = _graph("GET", "/me/joinedTeams?$select=id,displayName", token)
    if resp.status_code != 200:
        return None
    for team in resp.json().get("value", []):
        if (team.get("displayName") or "").strip().lower() == TEAM_NAME.lower():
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
        },
    )
    if resp.status_code not in (201, 202):
        logger.warning("GAIC.now team creation failed: %s %s", resp.status_code, resp.text[:300])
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


def ensure_gaic_team(access_token, user, tenant_id):
    """
    Make sure the user's organization has a GAIC.now team and return
    {"status", "team_id", "team_name", "web_url"}. Status is one of:
    ready, provisioning, not_member (team exists but this user is not in it),
    failed.
    """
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
            # A failed/unfinished attempt left a team id that no longer resolves: retry.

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
                # Another login from this organization is creating it right now.
                workspace = TeamsWorkspace.objects.get(tenant_id=tenant_id)
                return _result(workspace, status=TeamsWorkspace.Status.PROVISIONING)
        else:
            workspace.status = TeamsWorkspace.Status.CREATING
            workspace.error = ""
            workspace.created_by = workspace.created_by or user
            workspace.save()

        return _create_team(access_token, workspace)
    except Exception as exc:
        logger.exception("GAIC.now team provisioning failed for tenant %s", tenant_id)
        return {
            "status": "failed",
            "team_id": "",
            "team_name": TEAM_NAME,
            "web_url": "",
            "error": str(exc),
        }
