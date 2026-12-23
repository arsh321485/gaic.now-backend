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

Publishing the app: the setup step first asks for ADMIN_SCOPES, which a Microsoft
365 admin approves once for the whole organization. With them, the app package
(apps.teams_bot.app_package) is uploaded to the organization's app catalog, or
updated there when a newer version ships, and the team's install is upgraded, so
nobody uploads a zip in the Teams admin center. Without an admin,
apps.users.microsoft falls back to SCOPES and only the team is set up.

Nothing here raises: failures are recorded on the TeamsWorkspace and reported
as a status.
"""

import logging
import re
import threading
import time
from urllib.parse import quote

import requests
from django.conf import settings
from django.db import IntegrityError, close_old_connections

from . import bot_api
from .app_package import APP_VERSION, package, version_key
from .install import CHANNELS, DASHBOARD_NAMES, OLD_TEAM_NAMES, RSC_PERMISSIONS, TEAM_NAME
from .models import TeamsWorkspace

logger = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Team.Create", "Team.ReadBasic.All", "Channel.ReadBasic.All", "AppCatalog.Read.All"]
# Installing the app also needs TeamsAppInstallation.ReadWriteSelfForTeam, which
# requires admin consent, so SCOPES never asks for it (asking would block setup).
# Where an admin has granted it for the organization, Microsoft includes it in
# the token anyway and install_app() succeeds; elsewhere the install is refused
# and the app is added to the team from Teams instead.
# What an admin approves once so the app is also published and kept up to date.
# Uploading to the catalog needs the Teams Administrator (or Global Administrator) role too.
ADMIN_SCOPES = [
    "Team.Create",
    "Team.ReadBasic.All",
    "Channel.ReadBasic.All",
    "AppCatalog.ReadWrite.All",
    "TeamsAppInstallation.ReadWriteSelfForTeam",
]
# Application permission (admin consent) to add people to the iso42001ready team.
MEMBER_PERMISSION = "TeamMember.ReadWrite.All"
GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
INSTALL_ATTEMPTS = 4
# An organisation whose team still has its old name keeps it (the bot renames it).
TEAM_NAMES = [TEAM_NAME, *OLD_TEAM_NAMES]
TEAM_DESCRIPTION = "iso42001ready: AI governance and compliance updates for your organization."
TIMEOUT = 10
# Total wait for a new team to become readable: POLL_ATTEMPTS * POLL_INTERVAL seconds.
POLL_ATTEMPTS = 8
POLL_INTERVAL = 3
# Looks for the ISO42001 Dashboard channel once the team is readable.
CHANNEL_ATTEMPTS = 5


def _graph(method, path, token, headers=None, timeout=TIMEOUT, **kwargs):
    return requests.request(
        method,
        f"{GRAPH}{path}",
        headers={"Authorization": f"Bearer {token}", **(headers or {})},
        timeout=timeout,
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


def _catalog_app(token):
    """
    The iso42001ready app in this organization's Teams app catalog: {"id", "version"}
    (its newest published version), or None.
    """
    flt = quote(f"externalId eq '{settings.TEAMS_APP_ID}'")
    expand = quote("appDefinitions($select=version,publishingState)")
    resp = _graph("GET", f"/appCatalogs/teamsApps?$filter={flt}&$expand={expand}", token)
    if resp.status_code != 200:
        logger.warning("Looking up iso42001ready in the app catalog failed: %s", resp.status_code)
        return None
    apps = resp.json().get("value", [])
    if not apps:
        return None
    versions = [
        d.get("version", "")
        for d in apps[0].get("appDefinitions") or []
        if d.get("publishingState", "published") == "published"
    ]
    return {"id": apps[0]["id"], "version": max(versions, key=version_key, default="")}


def publish_app(token, app):
    """
    Upload the app package (APP_VERSION) to the organization's app catalog: a new app,
    or a new version of `app`. Needs AppCatalog.ReadWrite.All and a Teams admin.
    Returns the catalog app ({"id", "version"}) on success, else None.
    """
    path = f"/appCatalogs/teamsApps/{app['id']}/appDefinitions" if app else "/appCatalogs/teamsApps"
    resp = _graph(
        "POST",
        path,
        token,
        headers={"Content-Type": "application/zip"},
        data=package(),
        timeout=30,
    )
    if resp.status_code not in (200, 201):
        logger.warning(
            "Publishing iso42001ready %s failed: %s %s",
            APP_VERSION,
            resp.status_code,
            resp.text[:300],
        )
        return None
    app_id = app["id"] if app else resp.json().get("id", "")
    return {"id": app_id, "version": APP_VERSION} if app_id else None


def _installed_app(token, team_id, app_id):
    """
    The app's install in the team: {"id", "version"}, {} when it is not installed, or
    None when the team's apps cannot be read (the token has no permission for it).
    """
    expand = quote("teamsApp,teamsAppDefinition")
    resp = _graph("GET", f"/teams/{team_id}/installedApps?$expand={expand}", token)
    if resp.status_code != 200 or "value" not in resp.json():
        return None
    for item in resp.json()["value"]:
        if (item.get("teamsApp") or {}).get("id") == app_id:
            version = (item.get("teamsAppDefinition") or {}).get("version", "")
            return {"id": item.get("id", ""), "version": version}
    return {}


def _consent():
    return {
        "resourceSpecificPermissions": [
            {"permissionValue": name, "permissionType": "Application"} for name in RSC_PERMISSIONS
        ]
    }


def install_app(token, team_id, app_id=None):
    """
    Add the iso42001ready Teams app (bot) to the team, consenting its RSC permissions
    as the signed-in team owner. Teams then sends the bot its install event, and
    the bot posts the onboarding card in ISO42001 Dashboard. Returns True on success.
    """
    app_id = app_id or (_catalog_app(token) or {}).get("id")
    if not app_id:
        logger.warning("iso42001ready is not in this organization's Teams app catalog")
        return False
    body = {
        "teamsApp@odata.bind": f"{GRAPH}/appCatalogs/teamsApps/{app_id}",
        "consentedPermissionSet": _consent(),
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


def upgrade_app(token, team_id, installation_id):
    """Move the team's install to the catalog's newest version. Returns True on success."""
    resp = _graph(
        "POST",
        f"/teams/{team_id}/installedApps/{installation_id}/upgrade",
        token,
        json={"consentedPermissionSet": _consent()},
    )
    if resp.status_code in (200, 204):
        return True
    logger.warning(
        "Upgrading iso42001ready in team %s failed: %s %s",
        team_id,
        resp.status_code,
        resp.text[:300],
    )
    return False


def _ensure_app(token, workspace, publish):
    """
    Make sure the team has the app, first publishing APP_VERSION to the catalog when
    `publish` (the token carries ADMIN_SCOPES). Records the version now in the team.
    """
    app = _catalog_app(token)
    if publish and (not app or version_key(app["version"]) < version_key(APP_VERSION)):
        app = publish_app(token, app) or app
    if not app:
        if not workspace.bot_installed:
            logger.warning("iso42001ready is not in this organization's Teams app catalog")
        return
    installed = _installed_app(token, workspace.team_id, app["id"])
    if installed is None:  # the team's apps cannot be read: add it unless the bot is there
        if workspace.bot_installed or not install_app(token, workspace.team_id, app["id"]):
            return
        version = app["version"]
    elif not installed:
        if not install_app(token, workspace.team_id, app["id"]):
            return
        version = app["version"]
    elif version_key(installed["version"]) < version_key(app["version"]):
        upgraded = upgrade_app(token, workspace.team_id, installed["id"])
        version = app["version"] if upgraded else installed["version"]
    else:
        version = installed["version"]
    if version and version != workspace.app_version:
        workspace.app_version = version
        workspace.save(update_fields=["app_version", "updated_at"])


def ensure_gaic_team(access_token, user, tenant_id, publish=False):
    """
    Make sure the user's organization has a iso42001ready team with the iso42001ready app
    in it, and return {"status", "team_id", "team_name", "web_url"}. Status is
    one of: ready, provisioning, not_member (team exists but this user is not
    in it), failed. With `publish` (an admin approved ADMIN_SCOPES) the app is also
    uploaded to, or updated in, the organization's app catalog.
    """
    result = _ensure_team(access_token, user, tenant_id)
    if result["status"] == TeamsWorkspace.Status.READY:
        if publish:
            # Uploading the package and upgrading the team can outlast the web
            # request's time limit, so the sign-in opens Teams while this runs.
            _in_background(_publish_in_background, access_token, user, tenant_id)
        else:
            _app_for(access_token, tenant_id, publish=False)
    return result


def join_team(workspace, oid):
    """
    Make the signed-in person a member of the organization's iso42001ready team, so
    opening ISO42001 Dashboard never asks a team owner to approve a join request.
    Uses the app's own Graph token and the TeamMember.ReadWrite.All Application
    permission an admin grants once (admin consent). Only ever this team and this
    person; someone already in it (an owner too) is left as they are.

    Returns "member", "added", "no_permission" or "failed"; never raises.
    """
    tenant_id = workspace.tenant_id
    if not (workspace.team_id and GUID.fullmatch(oid or "")):
        return "failed"
    try:
        roles = bot_api.graph_app_roles(tenant_id)
        if MEMBER_PERMISSION not in roles:
            roles = bot_api.graph_app_roles(tenant_id, fresh=True)  # granted just now?
        if MEMBER_PERMISSION not in roles:
            logger.info("Tenant %s has not granted %s", tenant_id, MEMBER_PERMISSION)
            return "no_permission"
        members = f"/teams/{workspace.team_id}/members"
        flt = quote(f"(microsoft.graph.aadUserConversationMember/userId eq '{oid}')")
        resp = bot_api.graph("GET", f"{members}?$filter={flt}", tenant_id)
        if resp.status_code == 200 and resp.json().get("value"):
            return "member"
        resp = bot_api.graph(
            "POST",
            members,
            tenant_id,
            json={
                "@odata.type": "#microsoft.graph.aadUserConversationMember",
                "roles": [],
                "user@odata.bind": f"{GRAPH}/users('{oid}')",
            },
        )
        if resp.status_code in (200, 201, 204, 409):
            return "added"
        logger.warning(
            "Adding %s to team %s failed: %s %s",
            oid,
            workspace.team_id,
            resp.status_code,
            resp.text[:300],
        )
    except Exception:
        logger.exception("Adding %s to the iso42001ready team failed", oid)
    return "failed"


def _in_background(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def _app_for(token, tenant_id, publish):
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if workspace:
        try:
            _ensure_app(token, workspace, publish)
        except Exception:
            logger.exception("Installing iso42001ready failed for tenant %s", tenant_id)
    return workspace


def _publish_in_background(token, user, tenant_id):
    try:
        workspace = _app_for(token, tenant_id, publish=True)
        if workspace and workspace.app_outdated() and user and user.ms_oid:
            # No Teams admin role, say: don't send this person through setup again.
            workspace.mark_update_tried(user.ms_oid)
    except Exception:
        logger.exception("Publishing iso42001ready failed for tenant %s", tenant_id)
    finally:
        close_old_connections()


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
