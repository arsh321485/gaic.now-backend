"""
What happens when the iso42001ready Teams app is added to (or removed from) a team.

Adding the app to a team grants its RSC permissions for that team only, so
the team's owner approves it themselves; no tenant admin is needed. With
them we make sure the ISO42001 Dashboard channel exists and post the onboarding
card (apps.teams_bot.onboarding) there.
"""

import logging

from django.db import IntegrityError

from apps.users.models import User

from . import bot_api, onboarding
from .models import TeamsWorkspace

logger = logging.getLogger(__name__)

DASHBOARD_CHANNEL = "ISO42001 Dashboard"
# Names the dashboard channel had before the iso42001ready rename; a team that has
# one keeps using it instead of getting a second dashboard.
OLD_DASHBOARD_CHANNELS = ["GAIC Dashboard"]
DASHBOARD_NAMES = [DASHBOARD_CHANNEL, *OLD_DASHBOARD_CHANNELS]
TEAM_NAME = "iso42001ready"
# The team's name before the rename. Teams with an old name are renamed once.
OLD_TEAM_NAMES = ["GAIC.now"]
CHANNELS = [
    (DASHBOARD_CHANNEL, "iso42001ready dashboard for your AI compliance status."),
]
# The app's RSC permissions (manifest), granted per team by its owner when the
# app is added to a team; no admin.
RSC_PERMISSIONS = [
    "Channel.Create.Group",  # create the ISO42001 Dashboard channel
    "ChannelSettings.ReadWrite.Group",  # find ISO42001 Dashboard; rename the old one
    "TeamSettings.ReadWrite.Group",  # team name; rename a team still called GAIC.now
    "TeamMember.Read.Group",  # pick compliance team members (later)
]


def _tenant_id(activity):
    return ((activity.get("channelData") or {}).get("tenant") or {}).get("id", "")


def _team(activity):
    return (activity.get("channelData") or {}).get("team") or {}


def bot_added(activity):
    """The app was added to a team, or updated there (e.g. a new version's permissions)."""
    if activity.get("type") == "installationUpdate":
        return activity.get("action") in ("add", "add-upgrade")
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


def dashboard_of(channels):
    """The dashboard channel among {lowercase name: channel}, under its new or old name."""
    return next((channels[n.lower()] for n in DASHBOARD_NAMES if n.lower() in channels), None)


def ensure_channels(tenant_id, group_id):
    """Create missing channels. Returns (channels by lowercase name, names created)."""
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
        if name == DASHBOARD_CHANNEL and dashboard_of(channels):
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


def rename_old_names(tenant_id, group_id, team_name, channels):
    """
    Give a team set up before the iso42001ready rename the new names: the team
    "GAIC.now" and the channel "GAIC Dashboard". A name someone chose is left alone,
    and so is an old channel when the team already has ISO42001 Dashboard. Returns
    the team's name.
    """
    old = next((channels[n.lower()] for n in OLD_DASHBOARD_CHANNELS if n.lower() in channels), None)
    if old and DASHBOARD_CHANNEL.lower() not in channels:
        resp = bot_api.graph(
            "PATCH",
            f"/teams/{group_id}/channels/{old['id']}",
            tenant_id,
            json={"displayName": DASHBOARD_CHANNEL},
        )
        if resp.status_code in (200, 204):
            channels[DASHBOARD_CHANNEL.lower()] = {**old, "displayName": DASHBOARD_CHANNEL}
        else:
            logger.warning("Renaming the dashboard of %s failed: %s", group_id, resp.status_code)
    if team_name.strip().lower() in {n.lower() for n in OLD_TEAM_NAMES}:
        resp = bot_api.graph(
            "PATCH", f"/teams/{group_id}", tenant_id, json={"displayName": TEAM_NAME}
        )
        if resp.status_code in (200, 204):
            return TEAM_NAME
        logger.warning("Renaming team %s failed: %s", group_id, resp.status_code)
    return team_name


def handle_install(activity):
    tenant_id, team = _tenant_id(activity), _team(activity)
    group_id = team.get("aadGroupId")
    if not (tenant_id and group_id):
        return  # Personal (1:1) install: nothing to provision.

    workspace = _workspace(tenant_id)
    # Onboarding only on a fresh install, not when Teams redelivers the same event.
    first_install = not (workspace.bot_installed and workspace.team_id == group_id)
    installer = (activity.get("from") or {}).get("aadObjectId")
    if installer and not workspace.created_by_id:
        workspace.created_by = User.objects.filter(ms_oid=installer, ms_tenant_id=tenant_id).first()
    workspace.team_id = group_id
    workspace.team_name = team.get("name") or workspace.team_name
    workspace.status = TeamsWorkspace.Status.PROVISIONING
    workspace.error = ""
    if activity.get("serviceUrl"):  # where the daily job posts reminders and digests
        workspace.onboarding = {**workspace.onboarding, "service_url": activity["serviceUrl"]}
    workspace.save()

    try:
        channels, _ = ensure_channels(tenant_id, group_id)
        try:
            workspace.team_name = rename_old_names(
                tenant_id, group_id, workspace.team_name, channels
            )
        except Exception:
            # Renaming is a nicety: a failure never stops the setup.
            logger.exception("Renaming the old names of team %s failed", group_id)
        dashboard = dashboard_of(channels)
        workspace.bot_installed = True
        if dashboard:
            workspace.dashboard_channel_id = dashboard.get("id", "")
            workspace.web_url = dashboard.get("webUrl", "")
            if first_install:
                bot_api.post_to_channel(
                    activity["serviceUrl"],
                    tenant_id,
                    workspace.dashboard_channel_id,
                    bot_api.card_activity(onboarding.first_card()),
                )
        workspace.status = TeamsWorkspace.Status.READY
    except Exception as exc:
        logger.exception("iso42001ready Teams setup failed for team %s", group_id)
        workspace.status = TeamsWorkspace.Status.FAILED
        workspace.error = str(exc)[:2000]
    workspace.save()


def handle_uninstall(activity):
    group_id = _team(activity).get("aadGroupId")
    TeamsWorkspace.objects.filter(tenant_id=_tenant_id(activity), team_id=group_id).update(
        status=TeamsWorkspace.Status.REMOVED, bot_installed=False
    )
