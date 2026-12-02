import json
import logging

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import bot_api, install
from .auth import BotAuthError, verify_request

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "Hi! I'm gaic.now. I post AI governance updates in the GAIC channels of this team. "
    f"Open the full dashboard at {settings.FRONTEND_URL}"
)


@csrf_exempt
@require_POST
def bot_messages(request):
    """Bot Framework messaging endpoint (Azure Bot -> Configuration -> Messaging endpoint)."""
    try:
        verify_request(request.headers.get("Authorization", ""))
    except BotAuthError as exc:
        logger.warning("Rejected bot request: %s", exc)
        return HttpResponse(status=401)

    try:
        activity = json.loads(request.body)
    except ValueError:
        return HttpResponse(status=400)

    kind = activity.get("type")
    logger.info(
        "Teams activity %s from channel %s, service %s",
        kind,
        activity.get("channelId"),
        activity.get("serviceUrl"),
    )
    try:
        if kind in ("conversationUpdate", "installationUpdate"):
            if install.bot_added(activity):
                install.handle_install(activity)
            elif install.bot_removed(activity):
                install.handle_uninstall(activity)
        elif kind == "message":
            bot_api.reply(activity["serviceUrl"], activity, {"type": "message", "text": HELP_TEXT})
    except Exception:
        # Never make Teams retry: log and acknowledge.
        logger.exception("Handling Teams %s activity failed", kind)
    return HttpResponse(status=200)


@require_GET
def teams_app(request):
    """Public info the frontend needs for its "Add to Microsoft Teams" button."""
    return JsonResponse(
        {
            "app_id": settings.TEAMS_APP_ID,
            "install_url": f"https://teams.microsoft.com/l/app/{settings.TEAMS_APP_ID}",
        }
    )
