import json
import logging
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import bot_api, install, onboarding
from .auth import BotAuthError, verify_request

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "Hi! I'm gaic.now. I post AI governance updates in GAIC Dashboard. "
    'Send "setup" to start the gaic.now setup again, or "digest" for your weekly digest. '
    f"Open the full dashboard at {settings.FRONTEND_URL}"
)


def _words(activity):
    # In channels the text includes the <at>gaic.now</at> mention; only the words matter.
    return (activity.get("text") or "").lower().replace("</at>", " ").split()


def _wants_setup(activity):
    words = _words(activity)
    return "setup" in words or "start" in words


def _tenant(activity):
    return ((activity.get("channelData") or {}).get("tenant") or {}).get("id", "")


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
        if kind == "invoke" and activity.get("name") == "adaptiveCard/action":
            # A button on an onboarding card: the response body replaces the card.
            return JsonResponse(onboarding.handle_action(activity))
        if kind in ("conversationUpdate", "installationUpdate"):
            if install.bot_added(activity):
                install.handle_install(activity)
            elif install.bot_removed(activity):
                install.handle_uninstall(activity)
        elif kind == "message" and _wants_setup(activity):
            bot_api.reply(
                activity["serviceUrl"], activity, bot_api.card_activity(onboarding.first_card())
            )
        elif kind == "message" and "digest" in _words(activity):
            card = onboarding.digest_for(_tenant(activity))
            bot_api.reply(activity["serviceUrl"], activity, bot_api.card_activity(card))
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


CARD_ART = Path(__file__).resolve().parent / "card_art"


@require_GET
def card_art(request, name):
    """Pictures on the Adaptive Cards (Teams loads them from here)."""
    path = CARD_ART / f"{name}.png"
    if not path.is_file():
        raise Http404
    response = HttpResponse(path.read_bytes(), content_type="image/png")
    response["Cache-Control"] = "public, max-age=86400"
    return response
