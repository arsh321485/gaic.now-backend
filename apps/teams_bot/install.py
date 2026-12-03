"""
What happens when the gaic.now Teams app is added to (or removed from) a team.

Adding the app to a team grants its RSC permissions for that team only, so
the team's owner approves it themselves; no tenant admin is needed. With
them we create the GAIC channels and post a welcome card to GAIC Dashboard.
"""

import logging

from django.conf import settings
from django.db import IntegrityError

from apps.users.models import User

from . import bot_api
from .models import TeamsWorkspace

logger = logging.getLogger(__name__)

DASHBOARD_CHANNEL = "GAIC Dashboard"
CHANNELS = [
    (DASHBOARD_CHANNEL, "GAIC.now dashboard for your AI compliance status."),
    ("GAIC Governance", "AI governance obligations and policies."),
    ("GAIC Alerts", "New and upcoming AI regulation alerts and deadlines."),
    ("GAIC Reports", "GAIC.now compliance reports."),
]


def _tenant_id(activity):
    return ((activity.get("channelData") or {}).get("tenant") or {}).get("id", "")


def _team(activity):
    return (activity.get("channelData") or {}).get("team") or {}


def bot_added(activity):
    if activity.get("type") == "installationUpdate":
        return activity.get("action") == "add"
    bot_id = (activity.get("recipient") or {}).get("id")
    return any(m.get("id") == bot_id for m in activity.get("membersAdded") or [])


def bot_removed(activity):
    if activity.get("type") == "installationUpdate":
        return activity.get("action") == "remove"
    bot_id = (activity.get("recipient") or {}).get("id")
    return any(m.get("id") == bot_id for m in activity.get("membersRemoved") or [])


def _workspace(tenant_id):
    try:
        return TeamsWorkspace.objects.get_or_create(tenant_id=tenant_id)[0]
    except IntegrityError:
        return TeamsWorkspace.objects.get(tenant_id=tenant_id)


def ensure_channels(tenant_id, group_id):
    """Create missing GAIC channels. Returns (channels by lowercase name, names created)."""
    resp = bot_api.graph(
        "GET", f"/teams/{group_id}/channels?$select=id,displayName,webUrl", tenant_id
    )
    if resp.status_code != 200:
        raise bot_api.BotApiError(f"List channels failed: {resp.status_code} {resp.text[:300]}")
    channels = {(c.get("displayName") or "").lower(): c for c in resp.json().get("value", [])}

    created = []
    for name, description in CHANNELS:
        if name.lower() in channels:
            continue
        resp = bot_api.graph(
            "POST",
            f"/teams/{group_id}/channels",
            tenant_id,
            json={"displayName": name, "description": description, "membershipType": "standard"},
        )
        if resp.status_code in (200, 201):
            channels[name.lower()] = resp.json()
            created.append(name)
        else:
            logger.warning(
                "Creating channel %r in %s failed: %s %s",
                name,
                group_id,
                resp.status_code,
                resp.text[:300],
            )
    return channels, created


def welcome_card():
    return {
        "type": "AdaptiveCard",
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.4",
        "body": [
            {
                "type": "TextBlock",
                "text": "gaic.now is set up",
                "weight": "Bolder",
                "size": "Large",
            },
            {
                "type": "TextBlock",
                "wrap": True,
                "text": "AI governance updates for your organization will arrive here.",
            },
            {
                "type": "FactSet",
                "facts": [
                    {"title": "GAIC Dashboard", "value": "Your compliance status"},
                    {"title": "GAIC Governance", "value": "Obligations and policies"},
                    {"title": "GAIC Alerts", "value": "New rules and deadlines"},
                    {"title": "GAIC Reports", "value": "Compliance reports"},
                ],
            },
        ],
        "actions": [
            {"type": "Action.OpenUrl", "title": "Open gaic.now", "url": settings.FRONTEND_URL}
        ],
    }


def handle_install(activity):
    tenant_id, team = _tenant_id(activity), _team(activity)
    group_id = team.get("aadGroupId")
    if not (tenant_id and group_id):
        return  # Personal (1:1) install: nothing to provision.

    workspace = _workspace(tenant_id)
    # Welcome only on a fresh install, not when Teams redelivers the same event.
    first_install = not (workspace.bot_installed and workspace.team_id == group_id)
    installer = (activity.get("from") or {}).get("aadObjectId")
    if installer and not workspace.created_by_id:
        workspace.created_by = User.objects.filter(ms_oid=installer, ms_tenant_id=tenant_id).first()
    workspace.team_id = group_id
    workspace.team_name = team.get("name") or workspace.team_name
    workspace.status = TeamsWorkspace.Status.PROVISIONING
    workspace.error = ""
    workspace.save()

    try:
        channels, _ = ensure_channels(tenant_id, group_id)
        dashboard = channels.get(DASHBOARD_CHANNEL.lower())
        workspace.bot_installed = True
        if dashboard:
            workspace.dashboard_channel_id = dashboard.get("id", "")
            workspace.web_url = dashboard.get("webUrl", "")
            if first_install:
                bot_api.post_to_channel(
                    activity["serviceUrl"],
                    tenant_id,
                    workspace.dashboard_channel_id,
                    bot_api.card_activity(welcome_card()),
                )
        workspace.status = TeamsWorkspace.Status.READY
    except Exception as exc:
        logger.exception("GAIC.now Teams setup failed for team %s", group_id)
        workspace.status = TeamsWorkspace.Status.FAILED
        workspace.error = str(exc)[:2000]
    workspace.save()


def handle_uninstall(activity):
    group_id = _team(activity).get("aadGroupId")
    TeamsWorkspace.objects.filter(tenant_id=_tenant_id(activity), team_id=group_id).update(
        status=TeamsWorkspace.Status.REMOVED, bot_installed=False
    )
