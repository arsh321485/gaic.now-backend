"""
Build the Microsoft Teams app package (manifest.json + icons in a zip) that is
uploaded to Teams, to an organization's app catalog, or to Partner Center.

    uv run python manage.py build_teams_app

Icons are read from apps/teams_bot/teams_app/ (color.png 192x192, outline.png
32x32 white on transparent); plain placeholders are written there if missing.
"""

import struct
import zlib
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.teams_bot.app_package import APP_VERSION, ASSETS, package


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
    help = "Build the Microsoft Teams app package (zip) for iso42001ready."

    def add_arguments(self, parser):
        parser.add_argument("--app-version", default=APP_VERSION, help="Bump for every upload.")
        parser.add_argument("--out", default="dist/iso42001ready-teams-app.zip")

    def handle(self, *args, **options):
        if not settings.MICROSOFT_CLIENT_ID:
            self.stderr.write("MICROSOFT_CLIENT_ID is not set (.env).")
            return
        _placeholder_icons()
        out = Path(options["out"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(package(options["app_version"]))
        self.stdout.write(self.style.SUCCESS(f"Teams app package: {out.resolve()}"))
