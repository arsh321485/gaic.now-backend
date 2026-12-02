"""
Build the Microsoft Teams app package (manifest.json + icons in a zip) that is
uploaded to Teams, to an organization's app catalog, or to Partner Center.

    uv run python manage.py build_teams_app

Icons are read from apps/teams_bot/teams_app/ (color.png 192x192, outline.png
32x32 white on transparent); plain placeholders are written there if missing.
"""

import json
import struct
import zipfile
import zlib
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand

ASSETS = Path(__file__).resolve().parents[2] / "teams_app"

# Granted per team by its owner when the app is added to a team (no admin).
RSC_PERMISSIONS = [
    "Channel.Create.Group",  # create the GAIC channels
    "ChannelSettings.Read.Group",  # list channels, find GAIC Dashboard
    "TeamSettings.Read.Group",  # team name
    "TeamMember.Read.Group",  # pick compliance team members (later)
]


def manifest(version):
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
        "name": {"short": "gaic.now", "full": "gaic.now - Get AI Compliant Now"},
        "description": {
            "short": "AI governance and compliance updates in your team channels.",
            "full": (
                "gaic.now tracks AI regulations and their obligations for your organization. "
                "Add it to a team and it creates the GAIC Dashboard, GAIC Governance, "
                "GAIC Alerts and GAIC Reports channels and posts compliance updates there. "
                "It only reads messages sent to gaic.now or actions on its own cards."
            ),
        },
        "icons": {"color": "color.png", "outline": "outline.png"},
        "accentColor": "#2741FF",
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


def _png(size, pixel):
    """A minimal RGBA PNG; pixel(x, y) -> (r, g, b, a)."""
    raw = b"".join(b"\x00" + b"".join(bytes(pixel(x, y)) for x in range(size)) for y in range(size))

    def chunk(kind, data):
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _placeholder_icons():
    ASSETS.mkdir(exist_ok=True)
    color, outline = ASSETS / "color.png", ASSETS / "outline.png"
    if not color.exists():
        color.write_bytes(_png(192, lambda x, y: (0x27, 0x41, 0xFF, 255)))
    if not outline.exists():
        border = lambda x, y: 3 <= x <= 28 and 3 <= y <= 28 and not (6 <= x <= 25 and 6 <= y <= 25)  # noqa: E731
        outline.write_bytes(
            _png(32, lambda x, y: (255, 255, 255, 255) if border(x, y) else (0, 0, 0, 0))
        )


class Command(BaseCommand):
    help = "Build the Microsoft Teams app package (zip) for gaic.now."

    def add_arguments(self, parser):
        parser.add_argument("--app-version", default="1.0.0", help="Bump for every upload.")
        parser.add_argument("--out", default="dist/gaic-now-teams-app.zip")

    def handle(self, *args, **options):
        if not settings.MICROSOFT_CLIENT_ID:
            self.stderr.write("MICROSOFT_CLIENT_ID is not set (.env).")
            return
        _placeholder_icons()
        out = Path(options["out"])
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
            package.writestr(
                "manifest.json", json.dumps(manifest(options["app_version"]), indent=2)
            )
            package.write(ASSETS / "color.png", "color.png")
            package.write(ASSETS / "outline.png", "outline.png")
        self.stdout.write(self.style.SUCCESS(f"Teams app package: {out.resolve()}"))
