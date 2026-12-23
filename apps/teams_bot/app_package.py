"""
The Microsoft Teams app package: manifest.json + icons in a zip.

Built by `manage.py build_teams_app` for a manual upload, and by apps.teams_bot.setup,
which uploads it to an organization's app catalog itself when an admin approved
iso42001ready (so nobody uploads a zip in the Teams admin center).
"""

import io
import json
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings

from .install import RSC_PERMISSIONS

# Bump for every change to the package; organizations get it on an admin's next sign-in.
APP_VERSION = "1.0.5"
ASSETS = Path(__file__).resolve().parent / "teams_app"


def version_key(version):
    """ "1.0.5" -> (1, 0, 5); anything unreadable sorts first."""
    try:
        return tuple(int(part) for part in (version or "").split("."))
    except ValueError:
        return ()


def manifest(version=APP_VERSION):
    backend, frontend = urlsplit(settings.BACKEND_URL), urlsplit(settings.FRONTEND_URL)
    return {
        "$schema": "https://developer.microsoft.com/en-us/json-schemas/teams/v1.25/MicrosoftTeams.schema.json",
        "manifestVersion": "1.25",
        "version": version,
        "id": settings.TEAMS_APP_ID,
        # Required by Teams for new uploads: the app works in standard, shared
        # and private channels (it only uses its own channels' basics).
        "supportsChannelFeatures": "tier1",
        "developer": {
            "name": "SecureITLab",
            "websiteUrl": settings.FRONTEND_URL,
            "privacyUrl": f"{settings.FRONTEND_URL}/privacy",
            "termsOfUseUrl": f"{settings.FRONTEND_URL}/terms",
            # Partner Center (Microsoft AI Cloud Partner Program) id; required
            # for the Teams Store and shown as the verified publisher.
            **({"mpnId": settings.MICROSOFT_PARTNER_ID} if settings.MICROSOFT_PARTNER_ID else {}),
        },
        "name": {
            "short": "iso42001ready",
            "full": "iso42001ready - AI compliance, certification-ready",
        },
        "description": {
            "short": "AI governance and compliance updates in your team channels.",
            "full": (
                "iso42001ready tracks AI regulations and their obligations for your organization. "
                "Add it to a team and it creates the ISO42001 Dashboard channel, walks you "
                "through setup there and posts compliance updates. "
                "It only reads messages sent to iso42001ready or actions on its own cards."
            ),
        },
        "icons": {"color": "color.png", "outline": "outline.png"},
        "accentColor": "#04261B",
        "bots": [
            {
                "botId": settings.MICROSOFT_CLIENT_ID,
                "scopes": ["team", "personal"],
                "isNotificationOnly": False,
                "supportsFiles": False,
            }
        ],
        "permissions": ["identity", "messageTeamMembers"],
        "validDomains": [backend.netloc, frontend.netloc],
        "webApplicationInfo": {"id": settings.MICROSOFT_CLIENT_ID},
        "authorization": {
            "permissions": {
                "resourceSpecific": [
                    {"name": name, "type": "Application"} for name in RSC_PERMISSIONS
                ]
            }
        },
    }


def package(version=APP_VERSION):
    """The zip's bytes."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zipped:
        zipped.writestr("manifest.json", json.dumps(manifest(version), indent=2))
        zipped.write(ASSETS / "color.png", "color.png")
        zipped.write(ASSETS / "outline.png", "outline.png")
    return out.getvalue()
