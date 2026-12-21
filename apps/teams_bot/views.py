import hmac
import json
import logging
import threading
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import bot_api, install, onboarding
from .auth import BotAuthError, verify_request

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "Hi! I'm iso42001ready. I post AI governance updates in ISO42001 Dashboard. "
    'Send "setup" to start the iso42001ready setup again, or "digest" for your weekly digest. '
    f"Open the full dashboard at {settings.FRONTEND_URL}"
)


def _words(activity):
    # In channels the text includes the <at>iso42001ready</at> mention; only the words matter.
    return (activity.get("text") or "").lower().replace("</at>", " ").split()


def _wants_setup(activity):
    words = _words(activity)
    return "setup" in words or "start" in words


def _tenant(activity):
    return ((activity.get("channelData") or {}).get("tenant") or {}).get("id", "")


def _run_later(fn, *args):
    """Run `fn` after Teams has its 200, logging anything that goes wrong."""

    def run():
        try:
            fn(*args)
        except Exception:
            logger.exception("Background Teams work failed")

    threading.Thread(target=run, daemon=True).start()


def _show_next_card(activity):
    """Replace the card whose button was pressed with the next one (a new post if that fails)."""
    message = bot_api.card_activity(onboarding.handle_submit(activity))
    service_url = activity["serviceUrl"]
    pressed_on = activity.get("replyToId")
    if pressed_on:
        try:
            bot_api.update(service_url, activity, pressed_on, message)
            return
        except bot_api.BotApiError as exc:
            logger.warning("Could not update the card, posting a new one: %s", exc)
    bot_api.reply(service_url, activity, message)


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
        if kind == "message" and (activity.get("value") or {}).get("verb") == onboarding.VERB:
            # A button (Action.Submit) on an onboarding card: answer now, swap the card after.
            _run_later(_show_next_card, activity)
            return HttpResponse(status=200)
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


@csrf_exempt
@require_POST
def cron_daily(request):
    """
    The daily job (GitHub Actions, once a day): post the deadline reminders and weekly
    digests due today. Needs the CRON_TOKEN secret in the X-Cron-Token header.
    """
    token = settings.CRON_TOKEN
    given = request.headers.get("X-Cron-Token", "")
    if not token or not hmac.compare_digest(given.encode(), token.encode()):
        return HttpResponse(status=403)
    return JsonResponse(onboarding.run_daily())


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
