"""
gaic.now onboarding in Microsoft Teams: five Adaptive Cards shown one after
another in GAIC Dashboard, following the design screens in
files/ms-teams-screens (1 permissions, 2 regions and plan, 3 sign-up,
4 consent, 5 installed).

The bot posts card 1. Each button is an Action.Execute (Universal Actions):
Teams sends an `adaptiveCard/action` invoke and replaces the card with the one
we return, so the wizard runs inside a single message. Answers so far travel
in the action data ("s"), so nothing is stored until the user accepts on card
4; then they are saved on the organization's TeamsWorkspace.
"""

import json
import logging

from django.conf import settings
from django.utils import timezone

from .models import TeamsWorkspace

logger = logging.getLogger(__name__)

VERB = "gaic.onboarding"
SCHEMA = "http://adaptivecards.io/schemas/adaptive-card.json"

REGIONS = [
    ("sa", "KSA", "🇸🇦", "Saudi Arabia"),
    ("ae", "UAE", "🇦🇪", "United Arab Emirates"),
    ("eu", "EU", "🇪🇺", "European Union"),
    ("uk", "UK", "🇬🇧", "United Kingdom"),
    ("us", "US", "🇺🇸", "United States"),
    ("ca", "CAN", "🇨🇦", "Canada"),
    ("br", "BR", "🇧🇷", "Brazil"),
    ("cn", "CN", "🇨🇳", "China"),
    ("sg", "SG", "🇸🇬", "Singapore"),
    ("in", "IN", "🇮🇳", "India"),
    ("jp", "JP", "🇯🇵", "Japan"),
    ("kr", "KR", "🇰🇷", "South Korea"),
    ("global", "GLOBAL", "🌐", "Global"),
]
REGION_NAMES = {code: f"{short} {name}" for code, short, _, name in REGIONS}
PLATFORMS = [
    ("slack", "# Slack", "Channels, a direct message and pop-up forms"),
    ("teams", "👥 Microsoft Teams", "A personal chat, team channels and cards with forms"),
    ("gchat", "💬 Google Chat", "Google Workspace: a direct message, spaces and cards with forms"),
]
INPUTS = ("regions", "plan", "email", "agree", "platform", "org")


# --- card building blocks ---------------------------------------------------------------


def _text(text, **style):
    return {"type": "TextBlock", "text": text, "wrap": True, **style}


def _title(text):
    return _text(text, size="Large", weight="Bolder")


def _subtitle(text):
    return _text(text, isSubtle=True, spacing="Small")


def _step(number):
    return _text(f"Step {number} of 5", size="Small", isSubtle=True, weight="Bolder")


def _label(text, number=None):
    prefix = f"**{number}**  " if number else ""
    return _text(f"{prefix}{text}", weight="Bolder", spacing="Medium")


def _error(message):
    return _text(f"⚠️ {message}", color="Attention", spacing="Medium") if message else None


def _row(icon, title, detail, color="Default"):
    return {
        "type": "ColumnSet",
        "spacing": "Medium",
        "columns": [
            {"type": "Column", "width": "auto", "items": [_text(icon, size="Large")]},
            {
                "type": "Column",
                "width": "stretch",
                "items": [
                    _text(title, weight="Bolder", color=color),
                    _text(detail, isSubtle=True, spacing="None", size="Small"),
                ],
            },
        ],
    }


def _go(title, to, state, primary=False, keep_inputs=True):
    action = {
        "type": "Action.Execute",
        "title": title,
        "verb": VERB,
        "data": {"to": to, "s": json.dumps(state)},
    }
    if primary:
        action["style"] = "positive"
    if not keep_inputs:
        action["associatedInputs"] = "none"
    return action


def _card(body, actions):
    return {
        "type": "AdaptiveCard",
        "$schema": SCHEMA,
        "version": "1.5",
        "msteams": {"width": "Full"},
        "body": [item for item in body if item],
        "actions": actions,
    }


def _regions_input(state, flags=False):
    return {
        "type": "Input.ChoiceSet",
        "id": "regions",
        "isMultiSelect": True,
        "style": "compact",
        "placeholder": "Pick one or more regions",
        "value": ",".join(state.get("regions", [])),
        "choices": [
            {"title": f"{flag} {name}" if flags else f"{short} · {name}", "value": code}
            for code, short, flag, name in REGIONS
            if not (flags and code == "global")
        ],
    }


def _plan_input(state, detailed=False):
    free = (
        "Free · Your AI policy: two short forms, then a complete AI governance policy "
        "for your regions, aligned to ISO/IEC 42001."
        if detailed
        else "Free · Your AI policy"
    )
    pro = (
        "Pro · 14-day trial · Everything: AI system register, every law in every region, "
        "evidence, reviews, alerts, reports and ISO 42001 readiness."
        if detailed
        else "Pro trial · Everything, free for 14 days"
    )
    return {
        "type": "Input.ChoiceSet",
        "id": "plan",
        "style": "expanded",
        "value": state.get("plan", "free"),
        "choices": [{"title": free, "value": "free"}, {"title": pro, "value": "pro"}],
    }


def _agree_input(text):
    return {
        "type": "Input.Toggle",
        "id": "agree",
        "title": text,
        "value": "false",
        "valueOn": "true",
        "valueOff": "false",
        "wrap": True,
        "spacing": "Medium",
    }


def _admin_note():
    return _text(
        "Your organisation only lets admins add apps? "
        f"[Get a ready-made request for them.]({settings.FRONTEND_URL})",
        size="Small",
        isSubtle=True,
        spacing="Medium",
    )


# --- the five screens -------------------------------------------------------------------


def permissions_card(state, error=None):
    """Screen 1: what gaic.now will be able to do."""
    return _card(
        [
            _step(1),
            _title("What gaic.now will be able to do"),
            _subtitle("In plain words, before Microsoft Teams asks you to approve."),
            _row(
                "🗂️", "Create the GAIC Dashboard channel", "Your AI compliance status in one place"
            ),
            _row(
                "📨",
                "Post cards and reminders",
                "In GAIC Dashboard and in direct messages to people you invite",
            ),
            _row(
                "👥",
                "See who is in your workspace",
                "So you can pick your compliance team and AI system owners",
            ),
            _row(
                "🚫",
                "Never reads your other messages",
                "Only what is sent to gaic.now or pressed on its cards",
                color="Attention",
            ),
            _error(error),
            _admin_note(),
        ],
        [_go("Looks good", 2, state, primary=True)],
    )


def regions_plan_card(state, error=None):
    """Screen 2: where do you build, sell or use AI?"""
    return _card(
        [
            _step(2),
            _title("Where do you build, sell or use AI?"),
            _subtitle(
                "gaic.now tracks the laws for every region you pick. You can change this later."
            ),
            _label("Regions"),
            _regions_input(state),
            _label("Plan"),
            _plan_input(state),
            _label("Work email (optional, for your setup receipt)"),
            {
                "type": "Input.Text",
                "id": "email",
                "style": "Email",
                "placeholder": "you@company.com",
                "value": state.get("email", ""),
            },
            _agree_input(
                "I agree to the terms and privacy notice, and I understand gaic.now "
                "is not legal advice."
            ),
            _error(error),
            _admin_note(),
        ],
        [
            _go("← Back", 1, state, keep_inputs=False),
            _go("Continue to Microsoft Teams", 3, state, primary=True),
        ],
    )


def signup_card(state, error=None):
    """Screen 3: try gaic.now as your team would."""
    return _card(
        [
            _step(3),
            _title("Try gaic.now as your team would"),
            _subtitle(
                "Sign up, then press buttons in your Microsoft Teams workspace. "
                "gaic.now never reads your messages."
            ),
            _label("Where does your team chat?", 1),
            {
                "type": "Input.ChoiceSet",
                "id": "platform",
                "style": "expanded",
                "value": state.get("platform", "teams"),
                "choices": [
                    {"title": f"{name}: {detail}", "value": value}
                    for value, name, detail in PLATFORMS
                ],
            },
            _label("Pick a plan", 2),
            _plan_input(state, detailed=True),
            _label("Where do you build, sell or use AI?", 3),
            _regions_input(state, flags=True),
            _text(
                "Pick more than one to see multi-region operation: a lead per region, "
                "a report per region and alerts per region.",
                size="Small",
                isSubtle=True,
            ),
            _label("Organisation name", 4),
            {
                "type": "Input.Text",
                "id": "org",
                "maxLength": 60,
                "placeholder": "Your organisation",
                "value": state.get("org", ""),
            },
            _agree_input(
                "I agree to the terms and privacy notice. gaic.now stores only your choices, "
                "user ids and the answers you give it. It never reads your messages."
            ),
            _error(error),
        ],
        [
            _go("← Back", 2, state, keep_inputs=False),
            _go("Add to Microsoft Teams →", 4, state, primary=True),
        ],
    )


def consent_card(state, error=None):
    """Screen 4: Teams permission screen."""
    bullets = "\n".join(
        f"- {line}"
        for line in [
            "Send you messages and notifications as a bot",
            "Create the GAIC Dashboard channel in the team you add it to",
            "Read the names of people you pick in forms",
            "Read the basic profile of the team",
        ]
    )
    return _card(
        [
            _step(4),
            _title(f"gaic.now is asking to join {state.get('org') or 'your organisation'}"),
            _text("It will be able to:", spacing="Medium"),
            _text(bullets, spacing="Small"),
            _text(
                "It will not be able to read your channels or messages.",
                isSubtle=True,
                spacing="Medium",
            ),
            _error(error),
        ],
        [
            _go("Cancel", 3, state, keep_inputs=False),
            _go("Accept", 5, state, primary=True),
        ],
    )


def installed_card(state, error=None):
    """Screen 5: gaic.now is installed."""
    regions = ", ".join(REGION_NAMES[r] for r in state.get("regions", []) if r in REGION_NAMES)
    plan_line = (
        "⭐ Pro trial: everything, free for 14 days."
        if state.get("plan") == "pro"
        else "🆓 Free plan: your AI policy. Upgrade any time to track compliance "
        "across your AI systems."
    )
    name = state.get("name") or "there"
    body = [
        {
            "type": "Container",
            "style": "emphasis",
            "bleed": True,
            "items": [_text("**gaic.now**", size="Medium", color="Accent")],
        },
        {
            "type": "ColumnSet",
            "spacing": "Large",
            "columns": [
                {"type": "Column", "width": "auto", "items": [_text("🎉", size="ExtraLarge")]},
                {
                    "type": "Column",
                    "width": "stretch",
                    "verticalContentAlignment": "Center",
                    "items": [_title("gaic.now is installed")],
                },
            ],
        },
        _text(
            f"Hi **{name}**! Answer two short forms and gaic.now writes a complete "
            f"**AI governance policy** for your organisation in {regions or 'your regions'}, "
            "aligned to ISO/IEC 42001.",
            spacing="Medium",
        ),
        {
            "type": "Container",
            "style": "accent",
            "spacing": "Medium",
            "items": [_text(plan_line, size="Small")],
        },
        {
            "type": "ColumnSet",
            "spacing": "Large",
            "separator": True,
            "columns": [
                {
                    "type": "Column",
                    "width": "stretch",
                    "items": [
                        _text("gaic.now · Get AI Compliant Now", size="Small", isSubtle=True)
                    ],
                },
                {
                    "type": "Column",
                    "width": "auto",
                    "items": [_text("Not legal advice", size="Small", isSubtle=True)],
                },
            ],
        },
    ]
    if state.get("next"):
        body.append(
            _text(
                "✅ Got it. The setup forms arrive here in the next gaic.now update.",
                color="Good",
                spacing="Medium",
            )
        )
    body.append(_error(error))
    return _card(
        body,
        [
            {**_go("🚀 Start", "start", state, primary=True, keep_inputs=False)},
            {**_go("⏩ Use defaults", "defaults", state, keep_inputs=False)},
        ],
    )


SCREENS = {
    1: permissions_card,
    2: regions_plan_card,
    3: signup_card,
    4: consent_card,
    5: installed_card,
}


def first_card():
    return permissions_card({})


# --- button presses ---------------------------------------------------------------------


def _merge_inputs(state, data):
    """Apply the inputs submitted with this button press to the answers so far."""
    for key in INPUTS:
        if key not in data:
            continue
        value = data[key]
        if key == "regions":
            state[key] = [r for r in str(value).split(",") if r in REGION_NAMES]
        elif key == "agree":
            state[key] = value == "true"
        else:
            state[key] = str(value).strip()[:200]
    return state


def _validate(target, state, data):
    """Error message if the screen being left is incomplete, else None."""
    if target == 3 and "regions" in data:  # leaving screen 2
        if not state.get("regions"):
            return "Pick at least one region."
        if not state.get("agree"):
            return "Please accept the terms to continue."
    if target == 4 and "org" in data:  # leaving screen 3
        if not state.get("regions"):
            return "Pick at least one region."
        if not state.get("org"):
            return "Enter your organisation name."
        if not state.get("agree"):
            return "Please accept the terms to continue."
    return None


def _save(tenant_id, state):
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not workspace:
        logger.warning("Onboarding accepted for unknown tenant %s", tenant_id)
        return
    workspace.onboarding = {
        **{k: state.get(k) for k in ("regions", "plan", "email", "platform", "org", "next")},
        "accepted_by": state.get("name", ""),
        "accepted_by_aad": state.get("aad", ""),
        "accepted_at": timezone.now().isoformat(),
    }
    workspace.save(update_fields=["onboarding", "updated_at"])


def handle_action(activity):
    """Answer an adaptiveCard/action invoke with the next screen (invoke response body)."""
    action = (activity.get("value") or {}).get("action") or {}
    data = action.get("data") or {}
    try:
        state = json.loads(data.get("s") or "{}")
    except ValueError:
        state = {}
    state.pop("agree", None)  # terms must be accepted on each screen that asks for them
    _merge_inputs(state, data)

    sender = activity.get("from") or {}
    state.setdefault("name", sender.get("name", ""))
    state.setdefault("aad", sender.get("aadObjectId", ""))
    tenant_id = ((activity.get("channelData") or {}).get("tenant") or {}).get("id", "")

    target = data.get("to", 1)
    if action.get("verb") != VERB:
        card = first_card()
    elif target in ("start", "defaults"):
        state["next"] = "setup" if target == "start" else "setup finish"
        _save(tenant_id, state)
        card = installed_card(state)
    else:
        target = int(target) if str(target).isdigit() else 1
        error = _validate(target, state, data)
        if error:
            card = SCREENS[target - 1](state, error)
        else:
            if target == 5:
                _save(tenant_id, state)
            card = SCREENS.get(target, permissions_card)(state)
    return {"statusCode": 200, "type": "application/vnd.microsoft.card.adaptive", "value": card}
