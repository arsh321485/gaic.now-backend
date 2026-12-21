"""
iso42001ready onboarding in Microsoft Teams: eight Adaptive Cards shown one after
another in ISO42001 Dashboard, following the design screens in
files/ms-teams-screens (1 permissions, 2 regions and plan, 3 sign-up,
4 consent, 5 installed, 6 setup: organisation, 7 setup: policy, 8 policy
written / Pro).

The bot posts card 1. Each button is an Action.Submit: Teams sends the button
data and inputs as a message, and the bot replaces the card with the next one
(handle_submit, then an update of that message), so the wizard runs inside a
single message. Cards posted before that used Action.Execute, which Teams sends
as an `adaptiveCard/action` invoke (handle_action) and still works. Answers so far travel
in the action data ("s"). They are saved on the organization's TeamsWorkspace
(`onboarding`) when the user accepts on card 4 (sign-up), creates the policy on
card 7 (or presses "Use defaults" on card 5) and asks for the Pro trial.

Writing the actual policy document from these answers is not built yet; the
answers are stored so it can.
"""

import hashlib
import json
import logging
import threading
import uuid
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import bot_api, documents, policy, regulations, store
from .models import AccessRequest, AIReview, LawUpdate, TeamMember, TeamsSignup, TeamsWorkspace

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


# --- card building blocks ---------------------------------------------------------------


def _text(text, **style):
    return {"type": "TextBlock", "text": text, "wrap": True, **style}


def _title(text):
    return _text(text, size="Large", weight="Bolder")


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


# What a slim button carries; the rest is read back from what was saved (_rehydrate).
SLIM_KEYS = (
    "name",
    "aad",
    "at",
    "trail",
    "sys_id",
    "report_region",
    "law",
    "find",
    "open_law",
    "rdate",
    "sys_filter",
    "sys_find",
    "want",
    "feature",
    "person",
    "ctl_filter",
    "ctl_find",
    "control_open",
)


def _go(title, to, state, primary=False, keep_inputs=True, slim=False, **extra):
    """
    A button. Its data carries the answers so far ("s"). Cards with many buttons
    (assessment, gaps, report, library) use slim ones, so the card stays under the
    size Teams accepts (about 28 KB).
    """
    # Action.Submit, not Action.Execute: Teams greys out the whole card while an
    # Action.Execute press waits for its answer. A Submit press arrives as a message
    # (views.bot_messages) and the next card replaces this one afterwards.
    if slim:
        carried = {k: state[k] for k in SLIM_KEYS if k in state} | {"slim": True}
    else:
        carried = _portable(state)
    action = {
        "type": "Action.Submit",
        "title": title,
        # The team member list is looked up again when needed, so cards stay small.
        "data": {"verb": VERB, "to": to, "s": json.dumps(carried), **extra},
    }
    if primary:
        action["style"] = "positive"
    if not keep_inputs:
        action["associatedInputs"] = "none"
    return action


def _portable(state):
    return {k: v for k, v in state.items() if k not in ("members", "member_emails", "notice")}


def _forward(title, to, state, **extra):
    """
    A form's main button. Opened to change something (from the summary, screen 13, or
    the hub, screen 14), it saves and goes back there.
    """
    if state.get("review"):
        back = state["review"] if state["review"] in (13, 14) else 13
        return _go("Save ✅", back, state, primary=True, **extra)
    return _go(title, to, state, primary=True, **extra)


def _notice(state):
    """A one-off note set by a button that only shows a message (e.g. coming soon)."""
    message = state.pop("notice", None)
    return _text(message, color="Accent", spacing="Medium") if message else None


def _card(body, actions):
    return {
        "type": "AdaptiveCard",
        "$schema": SCHEMA,
        "version": "1.5",
        "msteams": {"width": "Full"},
        "body": [item for item in body if item],
        "actions": actions,
    }


def _regions_input(state):
    return {
        "type": "Input.ChoiceSet",
        "id": "regions",
        "isMultiSelect": True,
        "style": "compact",
        "placeholder": "Pick one or more regions",
        "value": ",".join(state.get("regions", [])),
        "isRequired": True,
        "errorMessage": "Pick at least one region.",
        "choices": [
            {"title": f"{short} · {name}", "value": code} for code, short, _, name in REGIONS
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


# --- the five screens -------------------------------------------------------------------


CARD_ART = Path(__file__).resolve().parent / "card_art"
_art_versions = {}


def _art(name):
    """
    A picture from card_art/ (drawn from the design screens), served by views.card_art.
    The URL carries a fingerprint of the file: Teams keeps pictures by URL, so a changed
    picture needs a new URL to be shown.
    """
    if name not in _art_versions:
        path = CARD_ART / f"{name}.png"
        data = path.read_bytes() if path.is_file() else b""
        _art_versions[name] = hashlib.sha256(data).hexdigest()[:10]
    return f"{settings.BACKEND_URL}/api/v1/teams/art/{name}.png?v={_art_versions[name]}"


def _image(name, width, alt="", **extra):
    return {"type": "Image", "url": _art(name), "width": width, "altText": alt, **extra}


def _hero(step, title, subtitle, *below, icon=None, background="hero"):
    """The dark iso42001ready banner: logo, step bar (or "Installed"), heading, then `below`."""
    heading = _text(title, size="Large", weight="Bolder", color="Light", spacing="Large")
    if icon:
        heading = {
            "type": "ColumnSet",
            "spacing": "Large",
            "columns": [
                {"type": "Column", "width": "auto", "items": [_image(icon, "46px")]},
                {
                    "type": "Column",
                    "width": "stretch",
                    "verticalContentAlignment": "Center",
                    "items": [{**heading, "spacing": "None"}],
                },
            ],
        }
    name, alt = PROGRESS[step] if step in PROGRESS else (f"step-{step}", f"Step {step} of 5")
    progress = _image(name, "200px" if name.startswith(("edit", "team")) else "180px", alt)
    return {
        "type": "Container",
        "bleed": True,
        "backgroundImage": {"url": _art(background), "fillMode": "Cover"},
        "items": [
            {
                "type": "ColumnSet",
                "columns": [
                    {
                        "type": "Column",
                        "width": "stretch",
                        "verticalContentAlignment": "Center",
                        "items": [_image("logo", "240px", "iso42001ready.com")],
                    },
                    {"type": "Column", "width": "auto", "items": [progress]},
                ],
            },
            heading,
            _text(subtitle, color="Light", isSubtle=True, spacing="Small"),
            *below,
        ],
    }


# Hero progress pictures other than "Step n of 5": (picture, alt text).
PROGRESS = {
    "outcome": ("done-outcome", "Outcome"),
    "people": ("done-people", "People"),
    "access": ("done-access", "Access"),
    "welcome": ("done-welcome", "Welcome"),
    "admin": ("done-admin", "Admin"),
    "home": ("done-home", "Home"),
    "free": ("done-free", "Free plan"),
    "law": ("done-law", "Law update"),
    "controls": ("done-controls", "Controls"),
    "deadlines": ("done-deadlines", "Deadlines"),
    "reminder": ("done-reminder", "Reminder"),
    "digest": ("done-digest", "Weekly digest"),
    "review": ("done-review", "Review"),
    "register": ("done-register", "Register"),
    "tasks": ("done-tasks", "My tasks"),
    "gaps": ("done-gaps", "Gaps"),
    "sys-4": ("sys-4", "Step 4 of 4"),
    "iso": ("done-iso", "ISO/IEC 42001"),
    "library": ("done-library", "Library"),
    "briefing": ("done-briefing", "Region briefing"),
    "sys-1": ("sys-1", "Step 1 of 4"),
    "sys-2": ("sys-2", "Step 2 of 4"),
    "sys-3": ("sys-3", "Step 3 of 4"),
    "saved": ("done-saved", "Saved"),
    "team-1": ("team-1", "Team setup 1 of 3"),
    "team-2": ("team-2", "Team setup 2 of 3"),
    "team-3": ("team-3", "Team setup 3 of 3"),
    "setup": ("done-setup", "Setup complete"),
    "channel": ("done-channel", "Channel ready"),
    "setup-1": ("setup-1", "Setup 1 of 2"),
    "setup-2": ("setup-2", "Setup 2 of 2"),
    "ready": ("done-ready", "Ready"),
    "pro": ("done-pro", "Pro trial"),
    "compare": ("done-compare", "Compare plans"),
    "edit-1": ("edit-1", "Edit policy, 1 of 2"),
    "edit-2": ("edit-2", "Edit policy, 2 of 2"),
}


def _footer():
    return _columns(
        [
            (
                "stretch",
                [
                    _text(
                        "iso42001ready · AI compliance, certification-ready",
                        size="Small",
                        isSubtle=True,
                    )
                ],
            ),
            ("auto", [_text("ⓘ Not legal advice", size="Small", isSubtle=True)]),
        ],
        separator=True,
        spacing="Large",
    )


def _hero_note(text):
    return _text(text, size="Small", color="Light", spacing="Medium")


PRIVACY_NOTE = "🛡️ Privacy first · ISO/IEC 42001 aligned"


def _permission(icon, title, detail, allowed=True, size="40px"):
    """One line of screens 1 and 4: icon, what it means, and a Yes / Never tag."""
    color = "Default" if allowed else "Attention"
    return {
        "type": "Container",
        "style": "emphasis" if allowed else "attention",
        "roundedCorners": True,
        "spacing": "Small",
        "items": [
            {
                "type": "ColumnSet",
                "columns": [
                    {
                        "type": "Column",
                        "width": "auto",
                        "verticalContentAlignment": "Center",
                        "items": [_image(icon, size)],
                    },
                    {
                        "type": "Column",
                        "width": "stretch",
                        "verticalContentAlignment": "Center",
                        "items": [
                            _text(title, weight="Bolder", color=color),
                            _text(detail, isSubtle=True, spacing="None", size="Small"),
                        ],
                    },
                    {
                        "type": "Column",
                        "width": "auto",
                        "verticalContentAlignment": "Center",
                        "items": [
                            _image("tag-yes", "54px", "Yes")
                            if allowed
                            else _image("tag-never", "70px", "Never")
                        ],
                    },
                ],
            }
        ],
    }


def permissions_card(state, error=None):
    """Screen 1: what iso42001ready will be able to do (files/ms-teams-screens/screen-1.html)."""
    return _card(
        [
            _hero(
                1,
                "What iso42001ready will be able to do",
                "In plain words, before Microsoft Teams asks you to approve.",
                _hero_note(PRIVACY_NOTE),
            ),
            _permission(
                "icon-channel",
                "Create the ISO42001 Dashboard channel",
                "Your AI compliance status in one place",
            ),
            _permission(
                "icon-post",
                "Post cards and reminders",
                "In ISO42001 Dashboard and in direct messages to people you invite",
            ),
            _permission(
                "icon-people",
                "See who is in your workspace",
                "So you can pick your compliance team and AI system owners",
            ),
            _permission(
                "icon-private",
                "Never reads your other messages",
                "Only what is sent to iso42001ready or pressed on its cards",
                allowed=False,
            ),
            _error(error),
            _admin_row(),
        ],
        [_go("Looks good, continue →", 2, state, primary=True)],
    )


def _admin_row():
    """For organisations where only admins may add apps (screens 1 and 2)."""
    return _columns(
        [
            ("auto", [_image("icon-admin", "30px")]),
            (
                "stretch",
                [
                    _text(
                        "Your organisation only lets admins add apps?", size="Small", isSubtle=True
                    ),
                    _text(
                        f"[Get a ready-made request for them →]({settings.FRONTEND_URL})",
                        size="Small",
                        weight="Bolder",
                        spacing="None",
                    ),
                ],
            ),
        ],
        separator=True,
        spacing="Large",
    )


def _columns(columns, **extra):
    """A ColumnSet from (width, items) pairs, each column centred vertically."""
    return {
        "type": "ColumnSet",
        "columns": [
            {"type": "Column", "width": width, "verticalContentAlignment": "Center", "items": items}
            for width, items in columns
        ],
        **extra,
    }


def _box(*items, style="emphasis", **extra):
    """A rounded, shaded box (the design's soft panels)."""
    return {
        "type": "Container",
        "style": style,
        "roundedCorners": True,
        "items": list(items),
        **extra,
    }


def _form_label(label, number=None):
    """A form label; numbered fields get the design's purple number."""
    text = _text(label, weight="Bolder")
    if not number:
        return {**text, "spacing": "Large"}
    return _columns(
        [("auto", [_image(f"num-{number}", "22px", str(number))]), ("stretch", [text])],
        spacing="Large",
    )


def _lead(text):
    return _text(text.upper(), size="Small", weight="Bolder", isSubtle=True, spacing="Medium")


def regions_plan_card(state, error=None):
    """Screen 2: where do you build, sell or use AI? (files/ms-teams-screens/screen-2.html)"""
    return _card(
        [
            _hero(
                2,
                "Where do you build, sell or use AI?",
                "iso42001ready tracks the laws for every region you pick. "
                "You can change this later.",
                _hero_note(PRIVACY_NOTE),
            ),
            _form_label("🌐 Regions"),
            _regions_input(state),
            _form_label("✉️ Work email (optional, for your setup receipt)"),
            {
                "type": "Input.Text",
                "id": "email",
                "style": "Email",
                "placeholder": "you@company.com",
                "value": state.get("email", ""),
            },
            _box(
                _agree_input(
                    "I agree to the terms and privacy notice, and I understand iso42001ready "
                    "is not legal advice."
                ),
                spacing="Large",
            ),
            _error(error),
            _admin_row(),
        ],
        [_go("Continue to Microsoft Teams →", 3, state, primary=True, form="regions")],
    )


def signup_card(state, error=None):
    """Screen 3: try iso42001ready as your team would (files/ms-teams-screens/screen-3.html)."""
    return _card(
        [
            _hero(
                3,
                "Try iso42001ready as your team would",
                "Sign up, then press buttons in your Microsoft Teams workspace. "
                "iso42001ready never reads your messages.",
                _hero_note(PRIVACY_NOTE),
            ),
            # The chat app is Microsoft Teams here, and the regions come from screen 2.
            _form_label("Pick a plan", 1),
            _box(_plan_input(state, detailed=True), spacing="Small"),
            _form_label("Organisation name (required)", 2),
            {
                "type": "Input.Text",
                "id": "org",
                "maxLength": 60,
                "placeholder": "🏢 Your organisation",
                "value": state.get("org", ""),
                "isRequired": True,
                "errorMessage": "Enter your organisation name.",
            },
            _box(
                _agree_input(
                    "I agree to the terms and privacy notice. iso42001ready stores only your "
                    "choices, user ids and the answers you give it. It never reads your messages."
                ),
                spacing="Large",
            ),
            _error(error),
        ],
        [_go("Add to Microsoft Teams →", 4, state, primary=True, form="signup")],
    )


def consent_card(state, error=None):
    """Screen 4: Teams permission screen (files/ms-teams-screens/screen-4.html)."""
    org = state.get("org") or "your organisation"
    joining = _columns(
        [
            ("auto", [_image("join", "128px", f"iso42001ready joins {org}")]),
            (
                "stretch",
                [
                    _text(f"**{org}**", color="Light"),
                    _text(
                        "Microsoft Teams · Team",
                        size="Small",
                        color="Light",
                        isSubtle=True,
                        spacing="None",
                    ),
                ],
            ),
        ],
        spacing="Large",
    )
    return _card(
        [
            _hero(
                4,
                f"iso42001ready is asking to join {org}",
                "Review what it can do, then accept to add it to your team.",
                joining,
            ),
            _lead("It will be able to"),
            _permission(
                "icon-bell",
                "Send you messages and notifications as a bot",
                "Setup steps, reminders and alerts arrive in chat",
                size="34px",
            ),
            _permission(
                "icon-channel",
                "Create the ISO42001 Dashboard channel",
                "In the team you add it to",
                size="34px",
            ),
            _permission(
                "icon-people",
                "Read the names of people you pick in forms",
                "Only the people you choose, nobody else",
                size="34px",
            ),
            _permission(
                "icon-profile",
                "Read the basic profile of the team",
                "Team name and description",
                size="34px",
            ),
            {
                **_permission(
                    "icon-private",
                    "It will not be able to read your channels or messages",
                    "Only what is sent to iso42001ready or pressed on its cards",
                    allowed=False,
                ),
                "spacing": "Medium",
            },
            _error(error),
            _text(PRIVACY_NOTE, size="Small", isSubtle=True, separator=True, spacing="Large"),
        ],
        [_go("Accept ✓", 5, state, primary=True)],
    )


def _flow_step(number, title, detail):
    return _box(
        _columns(
            [
                ("auto", [_image(f"flow-{number}", "28px", str(number))]),
                (
                    "stretch",
                    [
                        _text(title, weight="Bolder"),
                        _text(detail, size="Small", isSubtle=True, spacing="None"),
                    ],
                ),
            ]
        )
    )


def installed_card(state, error=None):
    """Screen 5: iso42001ready is installed (files/ms-teams-screens/screen-5.html)."""
    regions = ", ".join(REGION_NAMES[r] for r in state.get("regions", []) if r in REGION_NAMES)
    pro = state.get("plan") == "pro"
    plan_line = (
        "**Pro trial: everything, free for 14 days.** Your AI policy first, then track "
        "compliance across your AI systems."
        if pro
        else "**Free plan: your AI policy.** Upgrade any time to track compliance across "
        "your AI systems."
    )
    name = state.get("name") or "there"
    body = [
        _hero(
            5,
            "iso42001ready is installed",
            f"Hi **{name}**! Answer two short forms and iso42001ready writes a complete "
            f"**AI governance policy** for your organisation in {regions or 'your regions'}, "
            "aligned to ISO/IEC 42001.",
            _columns(
                [
                    ("auto", [_image("pill-installed", "100px", "Installed")]),
                    (
                        "stretch",
                        [_hero_note(f"📍 {regions or 'Your regions'}   ·   🛡️ ISO/IEC 42001")],
                    ),
                ],
                spacing="Medium",
            ),
            icon="party",
            background="hero-installed",
        ),
        _lead("How it works"),
        _columns(
            [
                (
                    "stretch",
                    [
                        _flow_step(
                            1,
                            "Answer two short forms",
                            "About your organisation and how you use AI",
                        )
                    ],
                ),
                ("auto", [_text("→", isSubtle=True, size="Large")]),
                (
                    "stretch",
                    [
                        _flow_step(
                            2,
                            "Get your AI policy",
                            "iso42001ready writes the complete document for you",
                        )
                    ],
                ),
            ],
            spacing="Small",
        ),
        _box(
            _columns(
                [
                    (
                        "auto",
                        [
                            _image("badge-pro", "86px", "Pro trial")
                            if pro
                            else _image("badge-free", "48px", "Free")
                        ],
                    ),
                    ("stretch", [_text(plan_line, size="Small")]),
                ]
            ),
            style="accent",
            spacing="Medium",
        ),
        _footer(),
        _error(error),
    ]
    return _card(
        body,
        [
            _go("⏩ Use defaults", "defaults", state, keep_inputs=False),
            _go("🚀 Start", 6, state, primary=True, keep_inputs=False),
        ],
    )


# --- setup forms (screens 6 and 7) and the Pro card (screen 8) --------------------------

SECTORS = [
    ("financial", "💳 Financial services"),
    ("healthcare", "🩺 Healthcare and life sciences"),
    ("public", "🏛️ Public sector"),
    ("manufacturing", "🏭 Manufacturing and industrials"),
    ("technology", "💻 Technology"),
    ("retail", "🛍️ Retail and consumer"),
    ("energy", "⚡ Energy and utilities"),
    ("telecoms", "📡 Telecoms and media"),
    ("education", "🎓 Education"),
    ("other", "🏢 Other"),
]
SIZES = [
    ("lt50", "Under 50 people"),
    ("50-249", "50 to 249"),
    ("250-999", "250 to 999"),
    ("1000+", "1,000 or more"),
]
STANDARDS = [
    ("iso42001", "🏅 ISO/IEC 42001, certification-ready (recommended)"),
    ("nist-ai-rmf", "🧭 NIST AI Risk Management Framework"),
]
APPROVERS = [
    ("board", "Board of Directors"),
    ("leadership", "Senior leadership team"),
    ("owners", "Owners or partners"),
]
ISO_MONTHS = ["12", "18", "24", "36"]
AI_TOOLS = [
    ("m365-copilot", "Microsoft 365 Copilot"),
    ("chatgpt", "ChatGPT Enterprise / Team"),
    ("claude", "Claude for Work (Team / Enterprise)"),
    ("gemini", "Gemini for Google Workspace"),
    ("github-copilot", "GitHub Copilot Business / Enterprise"),
]
REGION_FLAGS = {code: f"{flag} {name}" for code, _, flag, name in REGIONS}
# Pre-filled answers for the setup forms ("Use defaults" takes all of them).
SETUP_DEFAULTS = {
    "sector": "technology",
    "size": "50-249",
    "standards": ["iso42001"],
    "owner": "Head of Legal & Compliance",
    "approver": "board",
    "report_to": "Audit & Risk Committee",
    "chair": "Chief Executive Officer",
    "effective": "On approval",
    "iso_months": "24",
    "entities": "",
    "tools": [],
    "other_tools": "",
}
# Dropdowns on the setup forms start empty ("Select ..."): the user picks them.
PICKED_ON_FORMS = {"sector", "size", "hq", "approver", "iso_months"}


def _with_defaults(state, picks=True):
    """Fill every setup answer the user hasn't given yet (but not the dropdowns, unless `picks`)."""
    for key, value in SETUP_DEFAULTS.items():
        if picks or key not in PICKED_ON_FORMS:
            state.setdefault(key, list(value) if isinstance(value, list) else value)
    regions = state.get("regions") or ["global"]
    state["regions"] = regions
    if picks:
        state.setdefault("hq", regions[0])
    state.setdefault("laws", list(regions))
    return state


def _form_title(text):
    return _text(f"**iso42001ready** setup · {text}", size="Small", isSubtle=True, weight="Bolder")


def _choice(
    input_id, choices, value, multi=False, style="compact", placeholder=None, required=None
):
    """A choice set; `required` is the message Teams shows when nothing is picked."""
    choice_set = {
        "type": "Input.ChoiceSet",
        "id": input_id,
        "style": style,
        "value": ",".join(value) if multi else (value or ""),
        "choices": [{"title": title, "value": val} for val, title in choices],
    }
    if multi:
        choice_set["isMultiSelect"] = True
    if placeholder:
        choice_set["placeholder"] = placeholder
    if required:
        choice_set.update(isRequired=True, errorMessage=required)
    return choice_set


def _field(input_id, value, multiline=False, placeholder=None, max_length=200):
    field = {
        "type": "Input.Text",
        "id": input_id,
        "value": value,
        "maxLength": max_length,
        "isMultiline": multiline,
    }
    if placeholder:
        field["placeholder"] = placeholder
    return field


def _side_by_side(*pairs):
    """Form fields two to a row (the design's grid): each pair is (label, input)."""
    return _columns(
        [("stretch", [_form_label(label), field]) for label, field in pairs],
        spacing="Small",
    )


def _group(icon, title, detail):
    """A titled part of a long form, with its icon (screen 7)."""
    return _columns(
        [
            ("auto", [_image(icon, "30px")]),
            (
                "stretch",
                [
                    _text(title, weight="Bolder", size="Medium"),
                    _text(detail, size="Small", isSubtle=True, spacing="None"),
                ],
            ),
        ],
        separator=True,
        spacing="ExtraLarge",
    )


def organisation_card(state, error=None):
    """Screen 6: setup 1 of 2, the organisation (files/ms-teams-screens/screen-6.html)."""
    _with_defaults(state, picks=False)
    region_choices = [(code, label) for code, label in REGION_FLAGS.items()]
    return _card(
        [
            _hero(
                "setup-1",
                "Tell iso42001ready about your organisation",
                "Select your sector, size and headquarters.",
                _hero_note(PRIVACY_NOTE),
            ),
            _form_label("🏢 Organisation name (required)"),
            {
                **_field(
                    "org", state.get("org", ""), placeholder="Your organisation", max_length=60
                ),
                "isRequired": True,
                "errorMessage": "Enter your organisation name.",
            },
            _side_by_side(
                (
                    "🏭 Sector (required)",
                    _choice(
                        "sector",
                        SECTORS,
                        state.get("sector"),
                        placeholder="Select sector",
                        required="Select your sector.",
                    ),
                ),
                (
                    "👥 Size (required)",
                    _choice(
                        "size",
                        SIZES,
                        state.get("size"),
                        placeholder="Select size",
                        required="Select your size.",
                    ),
                ),
            ),
            _form_label("✏️ Your sector (required if you picked Other)"),
            _field(
                "sector_other",
                state.get("sector_other", ""),
                placeholder="e.g. Legal services",
                max_length=60,
            ),
            _form_label("📍 Headquarters (required)"),
            _choice(
                "hq",
                region_choices,
                state.get("hq"),
                placeholder="Select headquarters",
                required="Select your headquarters.",
            ),
            _error(error),
        ],
        [_forward("Next ➡️", 7, state, form="organisation")],
    )


def _laws_title(code, short, name):
    """A region's laws by name, as on screen 7 ("KSA · SDAIA RAI Policy (draft)")."""
    laws = [
        law["name"] + (" (draft)" if law["status"] == "draft" else "")
        for law in regulations.laws_for([code])
    ]
    return f"{short} · {', '.join(laws) if laws else f'{name} AI rules'}"


def policy_card(state, error=None):
    """Screen 7: setup 2 of 2, what the AI policy covers (files/ms-teams-screens/screen-7.html)."""
    _with_defaults(state, picks=False)
    where = ", ".join(REGION_NAMES[r] for r in state["regions"] if r in REGION_NAMES)
    laws = [
        (code, _laws_title(code, short, name))
        for code, short, _, name in REGIONS
        if code in state["regions"]
    ]
    return _card(
        [
            _hero(
                "setup-2",
                "Pick what your AI policy covers",
                f"In {where}. Select who approves the policy and your ISO time frame, then "
                "check the rest.",
                _hero_note(PRIVACY_NOTE),
            ),
            _group(
                "icon-scale",
                "What the policy covers",
                "Laws for your regions and the standards to follow",
            ),
            _form_label("⚖️ Regional laws and regulations"),
            _choice("laws", laws, state["laws"], multi=True, style="expanded"),
            _form_label("🧭 Standards and frameworks"),
            _choice("standards", STANDARDS, state["standards"], multi=True, style="expanded"),
            _group("icon-doc", "Policy details", "Who owns, approves and receives the policy"),
            _side_by_side(
                ("👤 Policy owner (role or name and role)", _field("owner", state["owner"])),
                (
                    "🏛️ Who approves the policy and owns AI risk? (required)",
                    _choice(
                        "approver",
                        APPROVERS,
                        state.get("approver"),
                        placeholder="Select who approves",
                        required="Select who approves the policy.",
                    ),
                ),
            ),
            _side_by_side(
                (
                    "📊 Where the AI risk report goes twice a year",
                    _field("report_to", state["report_to"]),
                ),
                ("🪑 Chair of the AI Governance Committee", _field("chair", state["chair"])),
            ),
            _side_by_side(
                ("📅 Effective date", _field("effective", state["effective"])),
                (
                    "🏅 Align with ISO/IEC 42001 within (required)",
                    _choice(
                        "iso_months",
                        [(m, f"{m} months") for m in ISO_MONTHS],
                        state.get("iso_months"),
                        placeholder="Select a time frame",
                        required="Select your ISO/IEC 42001 time frame.",
                    ),
                ),
            ),
            _form_label(
                "🏢 Subsidiaries or legal entities (one per line: name, country, what it does)"
            ),
            _field(
                "entities",
                state["entities"],
                multiline=True,
                placeholder="Acme Arabia, Saudi Arabia, manufacturing of switchgear",
                max_length=2000,
            ),
            _group("icon-tools", "Approved AI tools", "They go in the Approved AI Tools List"),
            _form_label("🧰 AI tools you have approved"),
            _choice("tools", AI_TOOLS, state["tools"], multi=True, style="expanded"),
            _form_label("➕ Other approved AI tools (comma separated)"),
            _field(
                "other_tools",
                state["other_tools"],
                placeholder="e.g. Perplexity Enterprise, Midjourney",
                max_length=500,
            ),
            _error(error),
        ],
        [_forward("Create my policy 📜", 8, state, form="policy")],
    )


def _link_row(title, detail, action):
    """A shaded row that is itself the button (screen 8)."""
    return _box(
        _columns(
            [
                (
                    "stretch",
                    [
                        _text(f"**{title}**", size="Small"),
                        _text(detail, size="Small", isSubtle=True, spacing="None"),
                    ],
                ),
                ("auto", [_text("›", size="Large", isSubtle=True)]),
            ]
        ),
        selectAction=action,
        spacing="Small",
    )


def policy_written_card(state, error=None):
    """Screen 8: the AI governance policy is ready (files/ms-teams-screens/screen-8.html)."""
    _with_defaults(state)
    tenant = state.get("tenant", "")
    org = state.get("org") or "your organisation"
    where = (
        ", ".join(REGION_NAMES[r].split(" ", 1)[1] for r in _org_regions(state)) or "your regions"
    )
    approved = _saved(state).get("policy_approved")
    status = f"Approved by {approved['approver']}" if approved else "Draft for approval"
    policy_url = documents.url_for(tenant, "policy")
    parts = []
    for section in _policy(state):
        number, name = policy.number_and_name(section)
        parts.append(
            _text(
                f"[{number} {name}]({policy_url}#{section['id']})",
                size="Small",
                spacing="Small",
            )
        )
        parts.append(
            _text(f"ISO 42001 {section['iso']}", size="Small", isSubtle=True, spacing="None")
        )
    body = [
        _hero(
            "ready",
            "Your AI governance policy is ready",
            f"Written for **{org}** in {where}, and mapped to ISO/IEC 42001.",
        ),
        _notice(state),
        _box(
            _columns(
                [
                    ("auto", [_image("icon-doc", "40px")]),
                    (
                        "stretch",
                        [
                            _text("**AI Governance Policy**"),
                            _text(
                                f"13 sections and 3 annexes · {status}",
                                size="Small",
                                isSubtle=True,
                                spacing="None",
                            ),
                        ],
                    ),
                ]
            ),
            spacing="Medium",
        ),
        {
            "type": "ActionSet",
            "actions": [
                {
                    **documents.open_action("📄 Open the policy", tenant, "policy"),
                    "style": "positive",
                },
                documents.open_action("📝 Download Word", tenant, "policy-docx"),
            ],
        },
        _link_row(
            "See what is inside",
            "All 16 parts, with their ISO 42001 clauses",
            {"type": "Action.ToggleVisibility", "targetElements": ["policy-parts"]},
        ),
        {"type": "Container", "id": "policy-parts", "isVisible": False, "items": parts},
        _link_row(
            "Edit a section",
            "Change the wording of any part",
            _go("✏️ Edit a section", 36, state, keep_inputs=False),
        ),
        _link_row(
            "Change policy details",
            "Owner, approver, laws and approved AI tools",
            _go("⚙️ Change policy details", 7, state, keep_inputs=False),
        ),
        _box(
            _text("**Pro makes your policy happen**"),
            _text(
                "It runs the AI register, risk tiers, approvals, evidence, alerts and reports "
                "your policy asks for, right here in chat. No card details needed.",
                size="Small",
                spacing="Small",
            ),
            {
                "type": "ActionSet",
                "actions": [
                    _go(
                        "🚀 Start 14-day Pro trial", "trial", state, primary=True, keep_inputs=False
                    ),
                    _go("⭐ Compare plans", 9, state, keep_inputs=False),
                ],
            },
            style="accent",
            spacing="Large",
        ),
        _error(error),
        _text("ⓘ Not legal advice", size="Small", isSubtle=True, separator=True, spacing="Large"),
    ]
    return _card(body, [])


# --- Pro trial and team setup (screens 9 to 14) -----------------------------------------

TRIAL_DAYS = 14
ROLES = [("contributor", "Contributor"), ("viewer", "Viewer")]
REMINDERS = [("30", "30 days before"), ("7", "7 days before"), ("1", "1 day before")]
# Screen 12 asks for one of these; the choice is saved as the list of days.
REMINDER_CHOICES = [
    ("30,7,1", "30, 7 and 1 day before"),
    ("30,7", "30 and 7 days before"),
    ("7,1", "7 days and 1 day before"),
    ("30", "30 days before"),
    ("7", "7 days before"),
    ("1", "1 day before"),
]
DIGEST_DAYS = [
    ("monday", "Monday"),
    ("tuesday", "Tuesday"),
    ("wednesday", "Wednesday"),
    ("thursday", "Thursday"),
    ("friday", "Friday"),
    ("none", "No weekly digest"),
]
PRIVACY = [("private", "Private (invited people only)"), ("public", "Public (anyone can join)")]
PEOPLE_GROUPS = [
    ("compliance", "🛡️ Compliance team (review high-risk systems, see everything)", "🛡️ Compliance"),
    ("owners", "🧑‍💻 AI system owners (register systems, record evidence)", "🧑‍💻 Owners"),
    ("viewers", "👀 Viewers (leadership, audit: reports only)", "👀 Viewers"),
]
# Screen 11: (key, title, what they do)
PEOPLE_PICKERS = [
    ("compliance", "Compliance team", "Reviews high-risk systems and sees everything"),
    ("owners", "AI system owners", "Register systems and record evidence"),
    ("viewers", "Viewers", "Leadership and audit, reports only"),
]
TEAM_DEFAULTS = {
    "compliance": [],
    "owners": [],
    "viewers": [],
    "default_role": "contributor",
    "reminders": ["30", "7", "1"],
    "digest": "monday",
    "privacy": "private",
    "welcome": True,
}
# Region starter checklists (control panel, region briefing) live with the library.
CHECKLISTS = regulations.FIRST_STEPS
# Buttons for features that are not built yet: pressing one shows a note.
COMING_SOON_NOTE = "🚧 {feature} is coming in a later iso42001ready update."


def _team_members(state):
    """
    {AAD user id: display name} for the organisation's iso42001ready team, from Graph
    with the app's RSC grant (TeamMember.Read.Group). Cached in the card state.
    """
    if "members" in state:
        return state["members"]
    members = {}
    workspace = TeamsWorkspace.objects.filter(tenant_id=state.get("tenant", "")).first()
    if workspace and workspace.team_id:
        try:
            resp = bot_api.graph(
                "GET", f"/teams/{workspace.team_id}/members?$top=100", workspace.tenant_id
            )
            if resp.status_code == 200:
                found = [m for m in resp.json().get("value", []) if m.get("userId")]
                members = {
                    m["userId"]: m.get("displayName") or m.get("email") or "Someone" for m in found
                }
                state["member_emails"] = {m["userId"]: m.get("email") or "" for m in found}
            else:
                logger.warning("Listing team members failed: %s", resp.status_code)
        except Exception:
            logger.exception("Listing team members failed for %s", workspace.team_id)
    if state.get("aad") and state["aad"] not in members:
        members[state["aad"]] = state.get("name") or "You"
    state["members"] = members
    return members


# Dropdowns on the team setup forms start empty ("Select ..."): the user picks them.
TEAM_PICKS = {"default_role", "reminders", "digest", "privacy"}


def _with_team_defaults(state, picks=True):
    for key, value in TEAM_DEFAULTS.items():
        if picks or key not in TEAM_PICKS:
            state.setdefault(key, list(value) if isinstance(value, list) else value)
    return state


def _long_date(iso_date):
    """2027-01-04 -> 4 January 2027."""
    try:
        day = date.fromisoformat(iso_date)
    except ValueError:
        return iso_date
    return f"{day.day} {day:%B %Y}"


def _trial_until(state):
    return (
        state.get("trial_ends") or (timezone.localdate() + timedelta(days=TRIAL_DAYS)).isoformat()
    )


def _soon(title, screen, state):
    return _go(title, "soon", state, keep_inputs=False, screen=screen, feature=title[2:])


def _plain_card(body, actions, error=None, state=None):
    """Body text cards (screens 9, 10, 13) share the iso42001ready footer."""
    footer = {
        "type": "ColumnSet",
        "spacing": "Large",
        "separator": True,
        "columns": [
            {
                "type": "Column",
                "width": "stretch",
                "items": [
                    _text(
                        "iso42001ready · AI compliance, certification-ready",
                        size="Small",
                        isSubtle=True,
                    )
                ],
            },
            {
                "type": "Column",
                "width": "auto",
                "items": [_text("Not legal advice", size="Small", isSubtle=True)],
            },
        ],
    }
    return _card([*body, _notice(state or {}), _error(error), footer], actions)


PLAN_ROWS = [
    ("📜", "Your tailored AI policy", "A complete AI governance policy for your regions", True),
    ("🤖", "AI system register", "Mapped to every law in your regions", False),
    (
        "🏅",
        "ISO/IEC 42001 certification readiness",
        "With your Statement of Applicability",
        False,
    ),
    ("📊", "Compliance report on demand", "By law, region and system", False),
    ("👀", "Reviews, tasks, evidence and reminders", "For your whole team", False),
    ("🌍", "Multi-region operation", "With region leads and region reports", False),
]


def _plan_row(cells, **extra):
    """What you get | Free | Pro."""
    return _columns(
        [("stretch", cells[0]), ("auto", cells[1]), ("auto", cells[2])], spacing="Small", **extra
    )


def compare_plans_card(state, error=None):
    """Screen 9: Free and Pro side by side (files/ms-teams-screens/screen-9.html)."""
    included = _text("✓ Included", size="Small", color="Good", weight="Bolder")
    rows = [
        _plan_row(
            [
                [_text("WHAT YOU GET", size="Small", weight="Bolder", isSubtle=True)],
                [
                    _image("badge-free", "48px", "Free"),
                    _text("Your plan", size="Small", isSubtle=True, spacing="None"),
                ],
                [
                    _image("badge-pro", "86px", "Pro trial"),
                    _text("14-day trial", size="Small", isSubtle=True, spacing="None"),
                ],
            ],
        )
    ]
    for icon, name, detail, free in PLAN_ROWS:
        rows.append(
            _plan_row(
                [
                    [
                        _text(f"{icon} **{name}**", size="Small"),
                        _text(detail, size="Small", isSubtle=True, spacing="None"),
                    ],
                    [included if free else _text("– Not included", size="Small", isSubtle=True)],
                    [included],
                ],
                separator=True,
            )
        )
    return _card(
        [
            _hero(
                "compare",
                "Compliance tracking is part of iso42001ready Pro",
                "Your free plan includes your tailored AI policy.",
                icon="party-star",
            ),
            *rows,
            _text(
                "Only an admin can start the trial. No card details needed.",
                size="Small",
                isSubtle=True,
                spacing="Medium",
            ),
            _notice(state),
            _error(error),
            _footer(),
        ],
        [
            _go("📜 My AI policy", 8, state, keep_inputs=False),
            _go("🚀 Start 14-day Pro trial", "trial", state, primary=True, keep_inputs=False),
        ],
    )


def _next_step(number, name, detail):
    return _box(
        _columns(
            [
                ("auto", [_image(f"next-{number}", "26px", str(number))]),
                (
                    "stretch",
                    [
                        _text(f"**{name}**", size="Small"),
                        _text(detail, size="Small", isSubtle=True, spacing="None"),
                    ],
                ),
            ]
        )
    )


def trial_started_card(state, error=None):
    """Screen 10: the Pro trial has started (files/ms team/trial-started-card.html)."""
    steps = [
        (1, "People", "Your compliance team"),
        (2, "Alerts", "Where alerts go"),
        (3, "Summary", "Check and finish"),
    ]
    return _card(
        [
            _hero(
                "pro",
                "Your 14-day Pro trial has started",
                f"Your trial runs until **{_long_date(_trial_until(state))}**.",
                icon="party-star",
            ),
            _box(
                _columns(
                    [
                        ("auto", [_image("icon-unlock", "34px")]),
                        ("stretch", [_text("**Everything is unlocked** for your whole team.")]),
                    ]
                ),
                style="good",
                spacing="Medium",
            ),
            _lead("Next, set up your team in 3 short steps"),
            _columns([("stretch", [_next_step(*step)]) for step in steps], spacing="Small"),
            _notice(state),
            _error(error),
            _footer(),
        ],
        [
            _go("⚙️ Set up your team and channels", 11, state, primary=True, keep_inputs=False),
            _go("➕ Register AI system", 19, state, keep_inputs=False),
            _go("🏅 ISO 42001 readiness", 26, state, keep_inputs=False),
        ],
    )


def _members_note():
    return _text(
        "Only members of the iso42001ready team are listed. To add someone, open the team, "
        "add them as a member, then press 🔄 Refresh list.",
        size="Small",
        isSubtle=True,
        spacing="Small",
    )


def _member_buttons(state, screen):
    """Open the iso42001ready team (to add members) and list the members again."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=state.get("tenant", "")).first()
    buttons = [_go("🔄 Refresh list", screen, state, keep_inputs=False)]
    link = workspace.teams_link() if workspace else ""
    if link:
        buttons.insert(
            0, {"type": "Action.OpenUrl", "title": "➕ Add people to the team", "url": link}
        )
    return buttons


def _person_title(state, user_id, name):
    email = (state.get("member_emails") or {}).get(user_id)
    you = " (you)" if user_id == state.get("aad") else ""
    return f"{name}{you} · {email}" if email else f"{name}{you}"


def people_card(state, error=None):
    """Screen 11: team setup 1 of 3, who is involved (files/ms-teams-screens/screen-11.html)."""
    _with_team_defaults(state, picks=False)
    members = _team_members(state)
    choices = [
        (user_id, _person_title(state, user_id, name))
        for user_id, name in sorted(members.items(), key=lambda item: item[1].lower())
    ]
    body = [
        _hero(
            "team-1",
            "Who should be involved?",
            "You are already an admin. You can change this later.",
        ),
        _members_note(),
    ]
    for key, title, detail in PEOPLE_PICKERS:
        body += [
            _form_label(title),
            _text(detail, size="Small", isSubtle=True, spacing="None"),
            _choice(key, choices, state[key], multi=True, placeholder="Select a person"),
        ]
    body += [
        _form_label("Everyone else is a (required)"),
        _text(
            "The role for anyone else who opens the app",
            size="Small",
            isSubtle=True,
            spacing="None",
        ),
        _choice(
            "default_role",
            ROLES,
            state.get("default_role"),
            placeholder="Select a role",
            required="Select a role.",
        ),
        _error(error),
    ]
    return _card(body, [_forward("Next ➡️", 12, state, form="people"), *_member_buttons(state, 11)])


def alerts_card(state, error=None):
    """Screen 12: team setup 2 of 3, reminders, digest (files/ms-teams-screens/screen-12.html)."""
    _with_team_defaults(state, picks=False)
    remind = ",".join(state.get("reminders") or [])
    return _card(
        [
            _hero(
                "team-2",
                "How should we keep you posted?",
                "Everything is posted in the ISO42001 Dashboard channel.",
            ),
            _form_label("⏰ Remind us before key legal dates (required)"),
            _text(
                "When you want to hear about a deadline",
                size="Small",
                isSubtle=True,
                spacing="None",
            ),
            _choice(
                "remind",
                REMINDER_CHOICES,
                remind if remind in dict(REMINDER_CHOICES) else "",
                placeholder="Select when to remind",
                required="Select when to remind you.",
            ),
            _form_label("🗞️ Weekly digest (required)"),
            _text("A short summary of what changed", size="Small", isSubtle=True, spacing="None"),
            _choice(
                "digest",
                DIGEST_DAYS,
                state.get("digest"),
                placeholder="Select a day",
                required="Select a day for the weekly digest.",
            ),
            _form_label("🔒 Who can see ISO42001 Dashboard? (required)"),
            _choice(
                "privacy",
                PRIVACY,
                state.get("privacy"),
                placeholder="Select who can see it",
                required="Select who can see ISO42001 Dashboard.",
            ),
            _box(
                {
                    "type": "Input.Toggle",
                    "id": "welcome",
                    "title": "👋 Send everyone a welcome message when setup finishes",
                    "value": "true" if state["welcome"] else "false",
                    "valueOn": "true",
                    "valueOff": "false",
                    "wrap": True,
                },
                spacing="Large",
            ),
            _error(error),
        ],
        [_forward("Review ✅", 13, state, form="alerts")],
    )


def _names(state, key):
    members = _team_members(state)
    names = [members.get(user_id, "Someone") for user_id in state.get(key, [])]
    return ", ".join(names) if names else "_Nobody yet_"


def _summary_box(title, lines, edit_to, state):
    """One part of the summary (screen 13), with its Edit button."""
    return _box(
        _columns(
            [
                (
                    "stretch",
                    [
                        _text(f"**{title}**"),
                        _text("\n\n".join(lines), size="Small", spacing="Small"),
                    ],
                ),
                (
                    "auto",
                    [
                        {
                            "type": "ActionSet",
                            "actions": [
                                _go(
                                    f"✏️ Edit {title.lower()}",
                                    edit_to,
                                    {**state, "review": 13},
                                    keep_inputs=False,
                                )
                            ],
                        }
                    ],
                ),
            ]
        ),
        spacing="Medium",
    )


def _law_names(state):
    return [law["name"] for law in regulations.laws_for(state.get("laws") or [])]


def summary_card(state, error=None):
    """Screen 13: team setup 3 of 3, check your setup (files/ms-teams-screens/screen-13.html)."""
    _with_defaults(state)
    _with_team_defaults(state)
    sector = (
        state.get("sector_other")
        if state["sector"] == "other" and state.get("sector_other")
        else dict(SECTORS).get(state["sector"], "").split(" ", 1)[-1]
    )
    size = dict(SIZES).get(state["size"], "")
    hq = REGION_NAMES.get(state["hq"], "").split(" ", 1)[-1]
    rules = _law_names(state) + [
        {"iso42001": "ISO/IEC 42001", "nist-ai-rmf": "NIST AI Risk Management Framework"}[s]
        for s in state["standards"]
    ]
    people = [f"{title}: {_names(state, key)}" for key, title, _ in PEOPLE_PICKERS]
    people.append(f"Everyone else: {dict(ROLES)[state['default_role']]}")
    remind = dict(REMINDER_CHOICES).get(",".join(state["reminders"]), "no reminders")
    alerts = [
        f"Reminders {remind}",
        "No weekly digest"
        if state["digest"] == "none"
        else f"Weekly digest on {dict(DIGEST_DAYS)[state['digest']]}",
        f"ISO42001 Dashboard is {state['privacy']}",
        f"Welcome messages {'on' if state['welcome'] else 'off'}",
    ]
    invited = any(state.get(key) for key, *_ in PEOPLE_PICKERS)
    body = [
        _hero("team-3", "Check your setup", "Change anything that is wrong, then finish."),
        _summary_box(
            "Organisation",
            [
                state.get("org") or "Your organisation",
                f"{sector} · {size}",
                f"Headquarters in {hq}",
            ],
            6,
            state,
        ),
        _summary_box("Rules to track", rules or ["None selected"], 7, state),
        _summary_box("People and roles", people, 11, state),
        _summary_box("Alerts and channel", alerts, 12, state),
        _text(
            "Finishing creates the ISO42001 Dashboard channel"
            + (" and invites the people above." if invited else "."),
            size="Small",
            isSubtle=True,
            spacing="Medium",
        ),
        _notice(state),
        _error(error),
    ]
    return _card(
        body,
        [_go("🚀 Finish setup", 14, state, primary=True, keep_inputs=False, form="finish")],
    )


def _ticks(state):
    """{control code: ticked} from the starter checklist on screen 14."""
    return {code: tick.get("done") for code, tick in (_saved(state).get("checklist") or {}).items()}


def _item_done(code, evidence, ticks):
    """A starter checklist item is done when ticked, or when its evidence says so."""
    return ticks[code] if code in ticks else _is_done(evidence, code)


def _stat(number, label):
    return _box(
        _text(str(number), size="ExtraLarge", weight="Bolder", color="Good"),
        _text(label, size="Small", isSubtle=True, spacing="None"),
        spacing="Small",
    )


def _toggle_row(title, detail, target):
    return _link_row(title, detail, {"type": "Action.ToggleVisibility", "targetElements": [target]})


def control_panel_card(state, error=None):
    """Screen 14: setup complete, the hub (files/ms-teams-screens/screen-14.html)."""
    _with_defaults(state)
    _with_team_defaults(state)
    saved = _saved(state)
    people = {state.get("aad")} | {
        user_id for key, *_ in PEOPLE_GROUPS for user_id in state.get(key, [])
    }
    people.discard(None)
    people.discard("")
    evidence, ticks = _evidence(state), _ticks(state)
    items = _starter_items(state)
    done = sum(_item_done(code, evidence, ticks) for _, code, _ in items)
    workspace = _workspace(state)
    link = workspace.teams_link() if workspace else ""
    open_buttons = [_go("➕ Register AI system", 19, state, keep_inputs=False)]
    if link:
        open_buttons.insert(
            0,
            {
                "type": "Action.OpenUrl",
                "title": "Open ISO42001 Dashboard",
                "url": link,
                "style": "positive",
            },
        )
    checklist = [
        {
            "type": "Input.Toggle",
            "id": f"chk_{code}",
            "title": step,
            "value": "true" if _item_done(code, evidence, ticks) else "false",
            "valueOn": "true",
            "valueOff": "false",
            "wrap": True,
        }
        for step, code, _ in items
    ]
    more = [
        _go("📊 Compliance report", 25, state, keep_inputs=False),
        _go("📋 My tasks", 23, state, keep_inputs=False),
        _go("🗂️ Your AI systems", 44, state, keep_inputs=False),
        _go("⏰ Deadlines", 30, state, keep_inputs=False),
        _go("🧭 Control panel", 48, state, keep_inputs=False),
        _go("🏠 Your home", 49, state, keep_inputs=False),
        _go("🧩 Control catalogue", 54, state, keep_inputs=False),
        _go("🗺️ Region briefing", 18, state, keep_inputs=False),
        _go("🌍 Region reports", 33, state, keep_inputs=False),
        _go("🏅 ISO 42001 readiness", 26, state, keep_inputs=False),
        _go("⚙️ Settings", 41, state, keep_inputs=False),
    ]
    body = [
        _hero(
            "setup",
            "Your AI compliance hub is open",
            "The ISO42001 Dashboard channel is ready in Microsoft Teams.",
        ),
        _notice(state),
        _columns(
            [
                ("stretch", [_stat(len(saved.get("systems", [])), "AI systems")]),
                ("stretch", [_stat(len(people), "People with a role")]),
                ("stretch", [_stat(len(_law_names(state)), "Laws tracked")]),
            ],
            spacing="Medium",
        ),
        {"type": "ActionSet", "spacing": "Medium", "actions": open_buttons},
        _toggle_row("Starter checklist", f"{done} of {len(items)} done", "starter-checklist"),
        {
            "type": "Container",
            "id": "starter-checklist",
            "isVisible": False,
            "items": [
                *checklist,
                {
                    "type": "ActionSet",
                    "actions": [
                        _go("💾 Save checklist", 14, state, primary=True, form="checklist"),
                        _go("✅ Starter checklist", 27, state, keep_inputs=False),
                    ],
                },
            ],
        },
        _link_row(
            "People and roles",
            "Add people or change what they can do",
            _go("👥 People and roles", 11, {**state, "review": 14}, keep_inputs=False),
        ),
        _link_row(
            "AI policy",
            "Open, download or edit your policy",
            _go("📜 AI policy", 8, state, keep_inputs=False),
        ),
        _toggle_row("More", "Reports, tasks, briefing and ISO 42001 readiness", "more"),
        {
            "type": "Container",
            "id": "more",
            "isVisible": False,
            "items": [{"type": "ActionSet", "actions": more}],
        },
        _error(error),
        _text(
            "You are an admin · ⓘ Not legal advice",
            size="Small",
            isSubtle=True,
            separator=True,
            spacing="Large",
        ),
    ]
    return _card(body, [])


# --- welcome posts when setup finishes (screens 15 to 17) -------------------------------
# Posted as separate messages in ISO42001 Dashboard (the design's Governance, Alerts and
# Reports channels are not created).


WELCOME_STEPS = [
    ("Register an AI system", "Answer a few questions about it"),
    ("See what applies", "It is matched to every AI law and risk tier"),
    ("Record evidence", "Attach proof for each control"),
    ("Share the report", "Anyone with access can open the latest one"),
]


def governance_welcome_card(state, error=None):
    """Screen 15: welcome to the AI compliance hub (files/ms-teams-screens/screen-15.html)."""
    return _card(
        [
            _hero(
                "channel",
                "Welcome to your AI compliance hub",
                "This is where your team keeps AI compliant, in four steps.",
            ),
            *(
                _next_step(number, name, detail)
                for number, (name, detail) in enumerate(WELCOME_STEPS, start=1)
            ),
            {
                "type": "ActionSet",
                "spacing": "Medium",
                "actions": [
                    _go("➕ Register AI system", 19, state, primary=True, keep_inputs=False),
                    _go("📊 Compliance report", 25, state, keep_inputs=False),
                ],
            },
            _text(
                "Legal deadline reminders and the weekly digest are posted in this channel too.",
                size="Small",
                isSubtle=True,
                spacing="Medium",
            ),
            _notice(state),
            _error(error),
        ],
        [_go("📚 Regulation library", 28, state, keep_inputs=False)],
    )


def alerts_welcome_card(state, error=None):
    """Screen 16: where deadline reminders will appear."""
    return _card(
        [
            _text("🔔 Regulatory deadline reminders and library updates will appear here."),
            _notice(state),
            _error(error),
        ],
        [_go("⏰ Upcoming deadlines", 30, state, keep_inputs=False)],
    )


def reports_welcome_card(state, error=None):
    """Screen 17: where compliance reports land."""
    return _card(
        [
            _text(
                "📊 Compliance reports land here. Press **📊 Compliance report** on any "
                "iso42001ready message for an up-to-date one."
            ),
            _notice(state),
            _error(error),
        ],
        [_go("📊 Compliance report", 25, state, primary=True, keep_inputs=False)],
    )


# Setup posts screen 15. Screens 16 and 17 stay for cards posted before.
WELCOME_SCREENS = (15,)


def _post_welcome_cards(service_url, tenant_id, state):
    """Post screen 15 to ISO42001 Dashboard, once per organisation (first Finish setup)."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not (workspace and workspace.dashboard_channel_id and service_url):
        logger.warning("No ISO42001 Dashboard to post welcome cards to for %s", tenant_id)
        return
    if workspace.onboarding.get("welcome_posted_at"):
        return
    portable = _portable(state)
    for screen in WELCOME_SCREENS:
        try:
            bot_api.post_to_channel(
                service_url,
                tenant_id,
                workspace.dashboard_channel_id,
                bot_api.card_activity(show(screen, dict(portable))),
            )
        except Exception:
            logger.exception("Posting welcome card %s failed for %s", screen, tenant_id)
    _save(tenant_id, state, welcome_posted_at=_now())
    _track(tenant_id, state, 15, first=("welcome_posted_at",))


def _in_background(fn, *args):
    """Run slow follow-up work (Teams posts) after the card has been answered."""
    threading.Thread(target=fn, args=args, daemon=True).start()


# --- regulation library (screens 18, 28, 29, 30) ----------------------------------------
# Content comes from apps.teams_bot.regulations (only China is in the design so far).


def _org_regions(state):
    return [r for r in state.get("regions") or [] if r in REGION_NAMES]


def _region_label(code):
    short, name = REGION_NAMES[code].split(" ", 1)
    return short, name


def _header(state, right=""):
    return {
        "type": "Container",
        "style": "emphasis",
        "bleed": True,
        "items": [
            {
                "type": "ColumnSet",
                "columns": [
                    {
                        "type": "Column",
                        "width": "stretch",
                        "items": [_text("**iso42001ready**", size="Medium", color="Accent")],
                    },
                    {
                        "type": "Column",
                        "width": "auto",
                        "items": [
                            _text(
                                right or state.get("org") or "",
                                weight="Bolder",
                                horizontalAlignment="Right",
                            )
                        ],
                    },
                ],
            }
        ],
    }


def _missing_regions_note(regions):
    missing = [r for r in regions if not regulations.laws_for([r])]
    if not missing:
        return None
    names = ", ".join(_region_label(r)[1] for r in missing)
    return _text(
        f"📥 Laws for {names} are being added to the iso42001ready library.",
        isSubtle=True,
        size="Small",
        spacing="Medium",
    )


def _hint(text):
    """The small grey line under a form label."""
    return _text(text, size="Small", isSubtle=True, spacing="None")


def _next_date(law):
    """(day, what) of the law's next dated milestone, or None."""
    today = timezone.localdate().isoformat()
    return next(((day, what) for day, what in sorted(law["key_dates"]) if day >= today), None)


def _law_line(law):
    icon, word = regulations.STATUS[law["status"]]
    upcoming = _next_date(law)
    return _columns(
        [
            (
                "stretch",
                [
                    _text(f"**{law['name']}**", size="Small"),
                    _hint(
                        f"Next: {_long_date(upcoming[0])}, {upcoming[1]}"
                        if upcoming
                        else "No dated milestone ahead"
                    ),
                ],
            ),
            ("auto", [_text(f"{icon} {word}", size="Small", weight="Bolder")]),
        ],
        spacing="Small",
    )


def region_briefing_card(state, error=None):
    """Screen 18 (design 16): what applies where you operate."""
    regions = _org_regions(state)
    laws = regulations.laws_for(regions)
    covered = [r for r in regions if regulations.laws_for([r])]
    names = [_region_label(r)[1] for r in covered]
    where = f"{len(names)} regions" if len(names) > 2 else " and ".join(names) or "your regions"
    evidence, ticks = _evidence(state), _ticks(state)
    body = [
        _hero(
            "briefing",
            "What applies where you operate",
            f"{len(laws)} law{'s' if len(laws) != 1 else ''} tracked in {where}, "
            "and what to do first.",
        ),
    ]
    for index, region in enumerate(covered):
        short, name = _region_label(region)
        region_laws = regulations.laws_for([region])
        steps = CHECKLISTS.get(region, [])
        inside = [_law_line(law) for law in region_laws]
        if steps:
            inside.append(_lead("First steps"))
            inside += [
                _text(
                    f"{'☑' if _item_done(code, evidence, ticks) else '☐'} {step}",
                    size="Small",
                    spacing="Small",
                )
                for step, code in steps
            ]
        body += [
            _toggle_row(
                f"{short} {name}",
                f"{len(region_laws)} law{'s' if len(region_laws) != 1 else ''} tracked",
                f"region-{region}",
            ),
            {
                "type": "Container",
                "id": f"region-{region}",
                "isVisible": index == 0,
                "items": inside,
            },
        ]
    body += [
        _missing_regions_note(regions),
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [
                _go("➕ Register AI system", 19, state, primary=True, keep_inputs=False),
                _go("✅ Starter checklist", 27, state, keep_inputs=False),
            ],
        },
        _notice(state),
        _error(error),
    ]
    return _card(
        body,
        [
            _go("📚 Regulation library", 28, state, keep_inputs=False),
            _go("⏰ Deadlines", 30, state, keep_inputs=False),
        ],
    )


LIBRARY_LISTED = 8
LIBRARY_BUTTONS_PER_ROW = 3


def _law_flag(law):
    """The flag for a law's buttons: its country's (US states use the US flag)."""
    flags = {code: flag for code, _, flag, _ in REGIONS}
    return flags.get(law["region"].split("-")[0], "🌐")


def _law_words(law):
    return " ".join(
        [
            law["name"],
            law["short"],
            law["place"],
            law["summary"],
            *(o[1] for o in law["obligations"]),
        ]
    ).lower()


def _law_details(law):
    """Everything about one law, shown when its row is opened."""
    today = timezone.localdate().isoformat()
    items = [
        _text(law["summary"], size="Small"),
        {
            "type": "FactSet",
            "spacing": "Small",
            "facts": [
                {"title": "Regulator", "value": law["regulator"]},
                {"title": "Penalties", "value": law["penalties"]},
            ],
        },
    ]
    if law["key_dates"]:
        items.append(_lead("Key dates"))
        items += [
            _text(
                f"{'● Passed' if day <= today else '○ Ahead'} · {_long_date(day)} · {what}",
                size="Small",
                spacing="Small",
            )
            for day, what in law["key_dates"]
        ]
    items += [_hint(note) for note in law["notes"]]
    items.append(_lead(_plural(law["obligation_count"], "requirement")))
    for refs, text, iso, *_ in law["obligations"]:
        items += [_text(text, size="Small", spacing="Small"), _hint(f"{refs} · ISO 42001 {iso}")]
    more = law["obligation_count"] - len(law["obligations"])
    if more > 0:
        items.append(_hint(f"and {more} more"))
    if law["open_items"]:
        items.append(_hint(f"Open items: {' · '.join(law['open_items'])}"))
    return {"type": "Container", "items": items}


def regulation_library_card(state, error=None):
    """Screen 28 (design 25): every law in the library, those tracked for you first."""
    laws = regulations.REGULATIONS
    mine = {law["code"] for law in regulations.laws_for(_org_regions(state))}
    words = (state.get("find") or "").lower().split()
    shown = [law for law in laws if all(w in _law_words(law) for w in words)]
    opened = state.get("law")

    def rows(group):
        items = []
        for law in group:
            icon, word = regulations.STATUS[law["status"]]
            items.append(
                _link_row(
                    f"{law['short']} · {law['name']}",
                    f"{law['place']} · {icon} {word}",
                    _go(
                        f"{_law_flag(law)} {law['name']}",
                        28,
                        state,
                        keep_inputs=False,
                        slim=True,
                        law=law["code"],
                    ),
                )
            )
            if law["code"] == opened:
                items.append(_law_details(law))
        return items

    body = [
        _hero(
            "library",
            "Regulation library",
            f"{len(laws)} laws and frameworks, {len(mine)} tracked for you.",
        ),
        _columns(
            [
                (
                    "stretch",
                    [
                        _field(
                            "find",
                            state.get("find", ""),
                            placeholder="Search by name, place or topic",
                            max_length=100,
                        )
                    ],
                ),
                (
                    "auto",
                    [
                        {
                            "type": "ActionSet",
                            "actions": [_go("🔎 Search", 28, state, form="library")],
                        }
                    ],
                ),
            ],
            spacing="Medium",
        ),
    ]
    tracked = [law for law in shown if law["code"] in mine]
    others = [law for law in shown if law["code"] not in mine]
    if tracked:
        body += [_lead("Tracked for you"), *rows(tracked)]
    if others:
        body += [_lead("Also in the library"), *rows(others)]
    if not shown:
        body.append(_text("Nothing matches your search.", spacing="Medium"))
    body += [_notice(state), _error(error)]
    return _card(body, [_go("⏰ Deadlines", 30, state, keep_inputs=False)])


def regulation_detail_card(state, error=None):
    """Screen 29: one law: summary, regulator, status, penalties, dates, obligations."""
    law = regulations.BY_CODE.get(state.get("law", "")) or regulations.REGULATIONS[0]
    dates = "\n".join(f"📅 {day} – {what}" for day, what in law["key_dates"])
    obligations = [f"🔹 {refs}: {duty} → ISO {iso}" for refs, duty, iso, *_ in law["obligations"]]
    more = law["obligation_count"] - len(law["obligations"])
    if more > 0:
        obligations.append(f"_and {more} more_")
    body = [
        _header(state),
        _title(f"{law['short']} · {law['name']}"),
        _text(law["summary"], spacing="Medium"),
        {
            "type": "FactSet",
            "spacing": "Medium",
            "facts": [
                {"title": "Regulator", "value": law["regulator"]},
                {"title": "Status", "value": law["status"]},
                {"title": "Penalties", "value": law["penalties"]},
            ],
        },
        _text("Key dates", weight="Bolder", spacing="Medium"),
        _text(dates, spacing="Small"),
        *[
            _text(f"_{note}_", size="Small", isSubtle=True, spacing="Small")
            for note in law["notes"]
        ],
        _text(
            f"**Obligations ({law['obligation_count']})** · mapped to ISO/IEC 42001",
            spacing="Medium",
        ),
        _text("\n\n".join(obligations), spacing="Small"),
    ]
    if law["open_items"]:
        body.append(
            _text(
                f"**Open items:** {' · '.join(law['open_items'])}",
                size="Small",
                spacing="Medium",
            )
        )
    return _plain_card(body, [], error, state)


DEADLINE_DAYS = 365


def _days_to(day):
    """Days from today to an ISO date, or None when the date is not set (TBC)."""
    try:
        return (date.fromisoformat(day) - timezone.localdate()).days
    except ValueError:
        return None


def _away(days):
    return "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"


def _tracked_laws(state):
    """The laws for the organisation's regions and for every registered system's regions."""
    regions = set(_org_regions(state))
    for system in _saved(state).get("systems", []):
        regions |= set(system.get("regions") or [])
    return regulations.laws_for(sorted(regions))


def _law_dates(state):
    """[(day, law, what)] for the tracked laws."""
    return [(day, law, what) for law in _tracked_laws(state) for day, what in law["key_dates"]]


def _dates_ahead(state, days=DEADLINE_DAYS):
    """The dated milestones in the next `days` days, soonest first."""
    return sorted(
        (
            x
            for x in _law_dates(state)
            if (_days_to(x[0]) is not None and 0 <= _days_to(x[0]) <= days)
        ),
        key=lambda x: x[0],
    )


def _affected(state, code):
    """The saved systems a law applies to."""
    return [
        system
        for system in _saved(state).get("systems", [])
        if code in {law["code"] for law in regulations.laws_for(system.get("regions") or [])}
    ]


def _remind_words(state):
    days = state.get("reminders") or (_saved(state).get("team_setup") or {}).get("reminders")
    chosen = dict(REMINDER_CHOICES).get(",".join(days or []))
    return f"{chosen} each date" if chosen else "on the days you choose in Alerts"


def _date_row(state, day, law, what):
    days = _days_to(day)
    hit = len(_affected(state, law["code"]))
    when = date.fromisoformat(day)
    return _box(
        _columns(
            [
                (
                    "auto",
                    [
                        _text(f"**{when.day}**", size="Large", spacing="None"),
                        _hint(f"{when:%b %Y}"),
                    ],
                ),
                (
                    "stretch",
                    [
                        _text(f"**{what}**", size="Small"),
                        _hint(
                            f"{law['name']}"
                            + (f" · Affects {_plural(hit, 'AI system')}" if hit else "")
                        ),
                    ],
                ),
                (
                    "auto",
                    [
                        _text(
                            _away(days),
                            size="Small",
                            weight="Bolder",
                            color="Attention"
                            if days <= 7
                            else "Warning"
                            if days <= 30
                            else "Default",
                        )
                    ],
                ),
            ]
        ),
        selectAction=_go(
            f"⏰ {law['name']}", 42, state, keep_inputs=False, slim=True, law=law["code"], rdate=day
        ),
        spacing="Small",
    )


def deadlines_card(state, error=None):
    """Screen 30 (design 26): key legal dates for the next 12 months."""
    ahead = _dates_ahead(state)
    every = _law_dates(state)
    later = [x for x in every if _days_to(x[0]) is None or _days_to(x[0]) > DEADLINE_DAYS]
    passed = sorted(
        (x for x in every if (_days_to(x[0]) or 0) < 0), key=lambda x: x[0], reverse=True
    )
    systems = _saved(state).get("systems", [])
    body = [
        _hero(
            "deadlines",
            "Key legal dates",
            f"{_plural(len(ahead), 'date') if ahead else 'Nothing'} in the next 12 months for "
            f"{'your AI systems' if systems else 'your regions'}.",
        ),
    ]
    if ahead:
        body += [_date_row(state, *x) for x in ahead]
    else:
        body.append(
            _box(
                _text("**No dates in the next 12 months**"),
                _hint(
                    "None of the laws that apply to you has a dated milestone. We will tell you "
                    "here when one is set."
                ),
                spacing="Medium",
            )
        )
    body.append(
        _columns(
            [
                ("stretch", [_hint(f"Reminders are posted {_remind_words(state)}.")]),
                (
                    "auto",
                    [
                        {
                            "type": "ActionSet",
                            "actions": [
                                _go("Change", 12, {**state, "review": 14}, keep_inputs=False)
                            ],
                        }
                    ],
                ),
            ],
            spacing="Medium",
        )
    )
    for title_text, detail, items, word in (
        ("Later, or not dated yet", "Beyond 12 months", later, "○ Ahead"),
        ("Already passed", "These rules may apply to you now", passed, "● Passed"),
    ):
        if items:
            key = "later" if word.startswith("○") else "passed"
            body += [
                _toggle_row(title_text, detail, f"dates-{key}"),
                {
                    "type": "Container",
                    "id": f"dates-{key}",
                    "isVisible": False,
                    "items": [
                        _text(
                            f"{word} · {_long_date(day)} · **{law['name']}**: {what}",
                            size="Small",
                            spacing="Small",
                        )
                        for day, law, what in items
                    ],
                },
            ]
    actions = [_go("📋 See what to do", 23, state, keep_inputs=False)]
    if ahead:
        actions.insert(
            0,
            {
                **documents.open_action(
                    "📅 Add to my calendar", state.get("tenant", ""), "deadlines"
                ),
                "style": "positive",
            },
        )
    body += [
        {"type": "ActionSet", "spacing": "Medium", "actions": actions},
        _notice(state),
        _error(error),
    ]
    return _card(body, [_go("📚 Regulation library", 28, state, keep_inputs=False)])


def _law_score(state, system, code, evidence):
    """(percent, tier) of one system against one law."""
    system_state = {**state, **_system_state(system)}
    for _, tier, items, law in _requirements(system_state, evidence):
        if law and law["code"] == code:
            return _score_of(items), tier
    return 0, "Not yet classified"


def deadline_reminder_card(state, error=None):
    """Screen 42 (design 27): a deadline coming up, who it affects and what to do first."""
    ahead = _dates_ahead(state)
    law = regulations.BY_CODE.get(state.get("law"))
    found = next((x for x in ahead if x[1] is law and x[0] == state.get("rdate")), None)
    found = found or next((x for x in ahead if x[1] is law), None) or (ahead[0] if ahead else None)
    if not found:
        return _card(
            [
                _hero("reminder", "Deadline reminder", "Nothing is due in the next 12 months."),
                _box(
                    _text("**No reminder to show**"),
                    _hint("None of the laws that apply to you has a date coming up."),
                    spacing="Medium",
                ),
                _error(error),
            ],
            [_go("⏰ All deadlines", 30, state, keep_inputs=False)],
        )
    day, law, what = found
    days = _days_to(day)
    evidence = _evidence(state)
    icon, word = regulations.STATUS[law["status"]]
    heading = (
        f"{law['name']}: {days} days to go"
        if days > 1
        else f"{law['name']}: due {'tomorrow' if days else 'today'}"
    )
    body = [
        _hero("reminder", heading, _long_date(day)),
        _box(
            _columns(
                [
                    (
                        "auto",
                        [
                            _text(
                                str(days),
                                size="ExtraLarge",
                                weight="Bolder",
                                color="Attention" if days <= 7 else "Default",
                            ),
                            _hint("day left" if days == 1 else "days left"),
                        ],
                    ),
                    (
                        "stretch",
                        [
                            _text(f"**{what}**"),
                            _text(law["regulator"], size="Small", spacing="None"),
                            _text(f"{icon} {word}", size="Small", isSubtle=True, spacing="Small"),
                        ],
                    ),
                ]
            ),
            spacing="Medium",
        ),
    ]
    hit = _affected(state, law["code"])
    if hit:
        body.append(_lead(f"Affects {_plural(len(hit), 'AI system')}"))
        for system in hit:
            percent, tier = _law_score(state, system, law["code"], evidence)
            body.append(
                _score_row(
                    system.get("name") or "AI system",
                    "This use is banned"
                    if tier == regulations.TIERS[0]
                    else f"{tier} · {percent}% compliant with this law",
                    percent,
                    _go(
                        f"🔎 {system.get('name')}",
                        20,
                        {**state, **_system_state(system)},
                        keep_inputs=False,
                        slim=True,
                    ),
                )
            )
    else:
        body.append(_lead("No AI system registered under this law yet"))
    todo = []
    for system_state in [{**state, **_system_state(x)} for x in hit] or [state]:
        for action in _next_actions(system_state):
            if law["name"] in action["laws"] and action["code"] not in {a["code"] for a, _ in todo}:
                todo.append((action, system_state))
    if todo:
        body.append(_lead("Do this first"))
        for number, (action, system_state) in enumerate(todo[:3], start=1):
            body.append(
                _box(
                    _columns(
                        [
                            ("auto", [_text(f"**{number}**", size="Small")]),
                            (
                                "stretch",
                                [
                                    _text(f"{action['icon']} **{action['name']}**", size="Small"),
                                    _hint(action["applies"]),
                                ],
                            ),
                        ]
                    ),
                    selectAction=_go(
                        f"🧾 {action['name']}",
                        21,
                        system_state,
                        keep_inputs=False,
                        slim=True,
                        control=action["code"],
                        scope=action["scope"],
                    ),
                    spacing="Small",
                )
            )
    actions = [
        _go("📋 See all my tasks", 23, state, keep_inputs=False),
        _go("⏰ All deadlines", 30, state, keep_inputs=False),
    ]
    if not hit:
        actions.insert(0, _go("➕ Register AI system", 19, state, primary=True, keep_inputs=False))
    body += [
        {"type": "ActionSet", "spacing": "Medium", "actions": actions},
        _notice(state),
        _error(error),
    ]
    return _card(
        body,
        [_go("📚 About this law", 28, state, keep_inputs=False, slim=True, law=law["code"])],
    )


# --- AI systems: register, assessment, next best actions (screens 19, 20, 24) -----------
# UI with the design's rules: obligations apply by the system's traits and the actions
# list is fixed (regulations.ACTIONS). Compliance stays 0%: scoring evidence comes with
# the compliance report.

SYSTEM_REGIONS = [
    ("eu", "🇪🇺 European Union"),
    ("uk", "🇬🇧 United Kingdom"),
    ("us", "🇺🇸 United States (federal)"),
    ("us-co", "🇺🇸 Colorado"),
    ("us-ca", "🇺🇸 California"),
    ("us-nyc", "🇺🇸 New York City"),
    ("us-tx", "🇺🇸 Texas"),
    ("us-il", "🇺🇸 Illinois"),
    ("us-ut", "🇺🇸 Utah"),
    ("cn", "🇨🇳 China"),
    ("sg", "🇸🇬 Singapore"),
    ("ca", "🇨🇦 Canada"),
    ("in", "🇮🇳 India"),
    ("jp", "🇯🇵 Japan"),
    ("kr", "🇰🇷 South Korea"),
    ("br", "🇧🇷 Brazil"),
    ("sa", "🇸🇦 Saudi Arabia"),
    ("ae", "🇦🇪 United Arab Emirates"),
]
SYSTEM_ROLES = [
    ("deployer", "We use / deploy it (bought or licensed)"),
    ("provider", "We build it / put it on the market"),
    ("both", "Both"),
]
DECISIONS = [
    ("employment", "💼 Hiring, promotion, workers"),
    ("credit", "💳 Credit / lending"),
    ("insurance", "☂️ Insurance"),
    ("housing", "🏠 Housing"),
    ("education", "🎓 Education / exams"),
    ("healthcare", "🩺 Healthcare"),
    ("legal", "⚖️ Legal services / justice"),
    ("public_services", "🏛️ Public benefits / essential services"),
    ("law_enforcement", "🚓 Law enforcement"),
    ("migration", "🛂 Migration / border"),
    ("infrastructure", "⚡ Critical infrastructure"),
    ("biometric_cat", "🧬 Biometric identification / categorisation"),
]
TRAITS = [
    ("personal_data", "🔒 Processes personal data"),
    ("chats", "💬 Chats or interacts directly with people"),
    ("generates", "🎨 Generates text, images, audio or video"),
    ("deepfakes", "🎭 Creates realistic likenesses (deepfakes)"),
    ("biometric_id", "🪪 Remote biometric identification"),
    ("emotion", "😶 Emotion recognition"),
    ("gpai", "🧠 General-purpose AI model (we provide it)"),
    ("frontier", "🚀 Frontier-scale model (≥10^25–10^26 FLOP)"),
    ("companion", "🫂 Companion / emotional-support chatbot"),
    ("children", "🧒 Used by or about children"),
    ("public_opinion", "📣 Public-opinion / social-mobilisation capability"),
    ("million_users", "🌐 >1m monthly users"),
    ("safety_component", "⚙️ Safety component of a regulated product"),
    ("social_scoring", "⛔ Social scoring of people"),
    ("manipulative", "⛔ Subliminal / manipulative techniques"),
    ("face_scraping", "⛔ Untargeted face-image scraping"),
    ("crime_prediction", "⛔ Predicting crime from profiling"),
]
PROHIBITED = {value for value, title in TRAITS if title.startswith("⛔")}
SYSTEM_SIZES = [("small", "Under 50 staff"), ("medium", "50–999 staff"), ("large", "1,000+ staff")]
# Setup's organisation size (screen 6) to the register form's.
SIZE_FROM_SETUP = {"lt50": "small", "50-249": "medium", "250-999": "medium", "1000+": "large"}
SYSTEM_FIELDS = (
    "sys_id",
    "sys_name",
    "sys_purpose",
    "sys_owner",
    "sys_role",
    "sys_regions",
    "sys_decisions",
    "sys_traits",
    "sys_banned",
    "sys_size",
    "sys_public",
)
# Screen 19 asks about banned uses on their own: (value, title) without the ⛔.
BANNED_USES = [(value, title[2:]) for value, title in TRAITS if value in PROHIBITED]
USES = [(value, title) for value, title in TRAITS if value not in PROHIBITED]
NEXT_ACTIONS_SHOWN = 4


def _new_system(state):
    """Start a register form: a fresh id, regions and size taken from setup."""
    for key in SYSTEM_FIELDS:
        state.pop(key, None)
    system_regions = {value for value, _ in SYSTEM_REGIONS}
    state.update(
        sys_id=uuid.uuid4().hex,
        sys_owner=state.get("aad", ""),
        sys_role="",
        sys_regions=[r for r in state.get("regions", []) if r in system_regions],
        sys_decisions=[],
        sys_traits=[],
        sys_banned=[],
        sys_size=SIZE_FROM_SETUP.get(state.get("size"), "medium"),
        sys_public=state.get("sector") == "public",
    )
    return state


def _system_traits(state):
    """The system's traits, plus "provider" when the organisation builds it."""
    traits = set(state.get("sys_traits") or []) | set(state.get("sys_banned") or [])
    if state.get("sys_role") in ("provider", "both"):
        traits.add("provider")
    return traits


def _system_laws(state):
    return regulations.laws_for(state.get("sys_regions", []))


def _is_saved_system(state):
    return any(s.get("id") == state.get("sys_id") for s in _saved(state).get("systems", []))


def register_system_card(state, error=None):
    """Screen 19 (design 17): register an AI system, or change its answers."""
    if not state.get("sys_id"):
        _new_system(state)
    members = _team_members(state)
    owners = [
        (user_id, _person_title(state, user_id, name))
        for user_id, name in sorted(members.items(), key=lambda item: item[1].lower())
    ]
    editing = _is_saved_system(state)
    return _card(
        [
            _hero(
                "sys-1",
                f"Edit {state.get('sys_name') or 'AI system'}"
                if editing
                else "Register an AI system",
                "Tell us what it does. We match it to every AI law that applies.",
            ),
            _group("icon-doc", "About the system", "What it is and who looks after it"),
            _form_label("🤖 System name (required)"),
            _hint("The name your team uses"),
            {
                **_field(
                    "sys_name",
                    state.get("sys_name", ""),
                    placeholder="e.g. CV screening assistant",
                    max_length=80,
                ),
                "isRequired": True,
                "errorMessage": "Enter the system name.",
            },
            _form_label("📝 What does it do?"),
            _hint("Purpose, users, vendor or model"),
            _field(
                "sys_purpose",
                state.get("sys_purpose", ""),
                multiline=True,
                placeholder="e.g. Ranks job applicants for recruiters",
                max_length=1000,
            ),
            _form_label("👤 Business owner"),
            _hint("The person accountable for this system"),
            _choice("sys_owner", owners, state.get("sys_owner", "")),
            _form_label("🏗️ Your role for this system (required)"),
            _hint("Builders and users have different duties"),
            _choice(
                "sys_role",
                SYSTEM_ROLES,
                state.get("sys_role"),
                placeholder="Select a role",
                required="Select your role for this system.",
            ),
            _group("icon-scale", "Reach and impact", "This decides which laws apply"),
            _form_label("🌍 Where is it used? (required)"),
            _hint("Include places where it affects people"),
            _choice(
                "sys_regions",
                SYSTEM_REGIONS,
                state["sys_regions"],
                multi=True,
                placeholder="Select regions",
                required="Pick at least one region.",
            ),
            _form_label("⚖️ Does it influence decisions about any of these?"),
            _hint("Leave empty if none apply"),
            _choice(
                "sys_decisions",
                DECISIONS,
                state["sys_decisions"],
                multi=True,
                placeholder="None of these",
            ),
            _group("icon-tools", "How it works", "This decides the risk tier"),
            _form_label("🔎 What does it do or use?"),
            _hint("Select everything that applies"),
            _choice(
                "sys_traits",
                USES,
                [t for t in state["sys_traits"] if t not in PROHIBITED],
                multi=True,
                placeholder="None of these",
            ),
            _form_label("⛔ Does it do any of these?"),
            _hint("These uses are banned in some places"),
            _choice(
                "sys_banned",
                BANNED_USES,
                state.get("sys_banned") or [t for t in state["sys_traits"] if t in PROHIBITED],
                multi=True,
                placeholder="None of these",
            ),
            _group("icon-people", "Your organisation", "Filled in from your setup"),
            _form_label("🏢 Organisation size"),
            _hint("Some laws are lighter for small organisations"),
            _choice("sys_size", SYSTEM_SIZES, state["sys_size"]),
            {
                "type": "Input.Toggle",
                "id": "sys_public",
                "title": "🏛️ We are a public-sector body",
                "value": "true" if state.get("sys_public") else "false",
                "valueOn": "true",
                "valueOff": "false",
                "spacing": "Medium",
            },
            _error(error),
        ],
        [_go("Assess 🚀", 20, state, primary=True, form="system")],
    )


REQUIREMENTS_SHOWN = 4
HIGH_TIERS = {regulations.TIERS[0], "High risk"}


def _score_box(percent, word, headline, about, tags=()):
    """The big score with what it means (assessment, tasks, gaps, report, ISO)."""
    return _box(
        _columns(
            [
                (
                    "auto",
                    [
                        _text(
                            f"{percent}%",
                            size="ExtraLarge",
                            weight="Bolder",
                            color="Good" if percent >= 80 else "Attention",
                        ),
                        _hint(word),
                    ],
                ),
                (
                    "stretch",
                    [
                        _text(headline, weight="Bolder"),
                        _text(about, size="Small", spacing="None"),
                        *(
                            [_text(" · ".join(tags), size="Small", isSubtle=True, spacing="Small")]
                            if tags
                            else []
                        ),
                    ],
                ),
            ]
        ),
        spacing="Medium",
    )


def _plural(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


def _system_tier(state):
    """(highest tier, {law code: tier}, banned uses named) for the system on the card."""
    traits = _system_traits(state)
    laws = _system_laws(state)
    banned = [title for value, title in BANNED_USES if value in traits]
    tiers = {law["code"]: regulations.tier(law, state.get("sys_decisions"), traits) for law in laws}
    if banned:
        highest = regulations.TIERS[0]
    elif laws:
        highest = min(tiers.values(), key=regulations.TIERS.index)
    else:
        highest = "Not yet classified"
    return highest, tiers, banned


def _control_score(code, state, evidence):
    """A control's score for this system (organisation-wide controls count once); None = n/a."""
    system = "" if code in regulations.ORGANISATION_CONTROLS else state.get("sys_id", "")
    status = evidence.get((code, system), {}).get("status")
    return None if status == "na" else EVIDENCE_SCORE.get(status, 0.0)


def _requirements(state, evidence):
    """[(name, tier, [(title, ref, control, score)], law or None)] for each law, then ISO."""
    traits = _system_traits(state)
    _, tiers, _ = _system_tier(state)
    rows = []
    for law in _system_laws(state):
        items = []
        for refs, text, iso, *_ in regulations.obligations_for(law, traits):
            control = regulations.ISO_TO_CONTROL.get(iso)
            score = _control_score(control, state, evidence) if control else 0.0
            items.append((text, refs, control, score))
        # A banned use is banned under every law here, whatever the law's own tiers.
        tier = regulations.TIERS[0] if _system_tier(state)[2] else tiers[law["code"]]
        rows.append((law["name"], tier, items, law))
    iso = []
    for ref, name in regulations.ISO_42001:
        controls = regulations.ISO_CONTROLS.get(ref, [])
        scores = [_control_score(c, state, evidence) for c in controls]
        counted = [x for x in scores if x is not None]
        score = sum(counted) / len(counted) if counted else None
        need = next(
            (c for c, x in zip(controls, scores, strict=True) if x not in (None, 1.0)), None
        )
        iso.append((name, f"ISO/IEC 42001 {ref}", need, score))
    rows.append((regulations.ISO_NAME, "Framework", iso, None))
    return rows


def _met(score):
    return score is None or score >= 1.0


def _score_of(items):
    counted = [score for *_, score in items if score is not None]
    return _percent(sum(counted), len(counted)) if counted else 100


def _requirement(title, ref, score):
    dot = "🟢" if _met(score) else ("🟡" if score else "⚪")
    return [_text(f"{dot} {title}", size="Small", spacing="Small"), _hint(ref)]


def _add_evidence_buttons(state, items, most=3):
    """Add evidence for the first open controls among these requirements."""
    controls = []
    for *_, control, score in items:
        if control and not _met(score) and control not in controls:
            controls.append(control)
    if not controls:
        return []
    return [
        {
            "type": "ActionSet",
            "actions": [
                _go(
                    f"Add evidence: {regulations.CONTROL[code][1]}",
                    21,
                    state,
                    keep_inputs=False,
                    slim=True,
                    control=code,
                    scope="organisation" if code in regulations.ORGANISATION_CONTROLS else "system",
                )
                for code in controls[:most]
            ],
        }
    ]


def _review_words(state):
    names = [p.get("name") for p in (_saved(state).get("team_setup") or {}).get("compliance", [])]
    names = [n for n in names if n]
    return (
        f"sent to {' and '.join(names)} for review"
        if names
        else "posted in ISO42001 Dashboard for review"
    )


def system_assessment_card(state, error=None):
    """Screen 20 (design 18): the system, assessed against every law in its regions."""
    evidence = _evidence(state)
    highest, _, banned = _system_tier(state)
    rows = _requirements(state, evidence)
    every = [item for *_, items, _ in rows for item in items]
    still = sum(not _met(score) for *_, score in every)
    percent = _score_of(every)
    owner = _team_members(state).get(state.get("sys_owner")) or "You"
    count = len(rows)
    body = [
        _hero(
            "sys-2",
            state.get("sys_name") or "AI system",
            f"Matched to {count} law{'s' if count != 1 else ''} and frameworks · Owner: {owner}",
        ),
        _notice(state),
        _box(
            _columns(
                [
                    (
                        "auto",
                        [
                            _text(
                                f"{percent}%",
                                size="ExtraLarge",
                                weight="Bolder",
                                color="Good" if percent >= 80 else "Attention",
                            ),
                            _hint("compliant"),
                        ],
                    ),
                    (
                        "stretch",
                        [
                            _text(_level(percent), weight="Bolder"),
                            _text(
                                f"{still} of {len(every)} requirements still need evidence."
                                if still
                                else "Every requirement has evidence.",
                                size="Small",
                                spacing="None",
                            ),
                            _text(
                                f"Risk tier: {highest}",
                                size="Small",
                                weight="Bolder",
                                color="Attention" if highest in HIGH_TIERS else "Default",
                                spacing="Small",
                            ),
                        ],
                    ),
                ]
            ),
            spacing="Medium",
        ),
    ]
    if banned:
        body.append(
            _box(
                _text(
                    f"⛔ At least one law bans this use ({', '.join(banned)}). Speak to legal "
                    f"before using it further. It has been {_review_words(state)}.",
                    size="Small",
                ),
                style="attention",
                spacing="Medium",
            )
        )
    elif highest == "High risk":
        body.append(
            _box(
                _text(
                    f"⚠️ This is a high-risk system, so it has been {_review_words(state)}.",
                    size="Small",
                ),
                style="warning",
                spacing="Medium",
            )
        )
    # Only the opened law's requirements are on the card (pressing another opens it):
    # with every law's in it, a system in many regions makes a card Teams refuses.
    codes = [law["code"] if law else "iso" for *_, law in rows]
    opened = state.get("open_law") if state.get("open_law") in codes else codes[0]
    for (name, tier, items, law), code in zip(rows, codes, strict=True):
        met = sum(_met(score) for *_, score in items)
        if tier == regulations.TIERS[0]:
            about = "This use is banned"
        elif items:
            about = f"{tier} · {_score_of(items)}% · {met} of {len(items)} requirements met"
        else:
            about = f"{tier} · No requirements right now"
        open_first = [i for i in items if not _met(i[3])] + [i for i in items if _met(i[3])]
        inside = []
        for title, ref, _, score in open_first[:REQUIREMENTS_SHOWN]:
            inside += _requirement(title, ref, score)
        if len(open_first) > REQUIREMENTS_SHOWN:
            inside.append(_hint(f"and {len(open_first) - REQUIREMENTS_SHOWN} more · see Gaps"))
        inside += _add_evidence_buttons(state, open_first)
        upcoming = _next_date(law) if law else None
        if upcoming:
            inside.append(_hint(f"From {_long_date(upcoming[0])}: {upcoming[1]}"))
        if not inside:
            inside.append(_hint("Nothing to do for this system right now."))
        body.append(
            _link_row(
                name,
                about,
                _go(f"⚖️ {name}", 20, state, keep_inputs=False, slim=True, open_law=code),
            )
        )
        if code == opened:
            body.append({"type": "Container", "items": inside})
    missing = [
        title.split(" ", 1)[1]
        for value, title in SYSTEM_REGIONS
        if value in state.get("sys_regions", []) and not regulations.laws_for([value])
    ]
    if missing:
        body.append(
            _text(
                f"📥 Laws for {', '.join(missing)} are being added to the iso42001ready library.",
                isSubtle=True,
                size="Small",
                spacing="Medium",
            )
        )
    body += [
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [
                _go(
                    "🧾 Record evidence",
                    21,
                    state,
                    primary=True,
                    keep_inputs=False,
                    scope="system",
                ),
                _go("📊 Compliance report", 25, state, keep_inputs=False),
            ],
        },
        _error(error),
    ]
    return _card(
        body,
        [
            _go("✏️ Edit answers", 19, state, keep_inputs=False, edit="1"),
            _go("🎯 Gaps", 24, state, keep_inputs=False),
        ],
    )


GAPS_SHOWN = 8


def _gap_row(state, number, gap):
    return _box(
        _columns(
            [
                ("auto", [_text(f"**{number}**", size="Small")]),
                (
                    "stretch",
                    [
                        _text(f"{gap['icon']} **{gap['name']}**", size="Small"),
                        _hint(f"{gap['applies']} · {', '.join(gap['laws'])}"),
                    ],
                ),
                (
                    "auto",
                    [
                        _text(str(gap["closes"]), size="Large", weight="Bolder"),
                        _hint("requirement" if gap["closes"] == 1 else "requirements"),
                    ],
                ),
            ]
        ),
        selectAction=_go(
            f"🧾 {gap['name']}",
            21,
            state,
            keep_inputs=False,
            slim=True,
            control=gap["code"],
            scope=gap["scope"],
        ),
        spacing="Small",
    )


def next_actions_card(state, error=None):
    """Screen 24 (design 22): next best actions, the controls that close the most."""
    _with_latest_system(state)
    gaps = _next_actions(state)
    whole = sum(g["scope"] == "organisation" for g in gaps)
    tags = []
    if whole:
        tags.append(f"{whole} organisation-wide")
    if len(gaps) > whole:
        tags.append(f"{len(gaps) - whole} for one system")
    rows = [_gap_row(state, number, gap) for number, gap in enumerate(gaps, 1)]
    body = [
        _hero(
            "gaps",
            "Next best actions",
            f"What is missing for {state.get('sys_name') or 'your AI systems'}, most useful first.",
        ),
        _score_box(
            _compliance(state)["percent"],
            "compliant",
            _plural(len(gaps), "open gap") if gaps else "No open gaps",
            "Each gap is a control without full evidence."
            if gaps
            else "Every control that applies has evidence.",
            tags,
        ),
        *rows[:GAPS_SHOWN],
    ]
    if len(rows) > GAPS_SHOWN:
        body += [
            {
                "type": "ActionSet",
                "actions": [
                    {
                        "type": "Action.ToggleVisibility",
                        "title": f"Show {len(rows) - GAPS_SHOWN} more",
                        "targetElements": ["more-gaps"],
                    }
                ],
            },
            {
                "type": "Container",
                "id": "more-gaps",
                "isVisible": False,
                "items": rows[GAPS_SHOWN:],
            },
        ]
    body += [
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [
                _go("📋 Work through them", 23, state, primary=True, keep_inputs=False),
                _go("📊 Compliance report", 25, state, keep_inputs=False),
            ],
        },
        _error(error),
        _text("ⓘ Not legal advice", size="Small", isSubtle=True, separator=True, spacing="Large"),
    ]
    return _card(body, [])


def _save_system(tenant_id, state, service_url=""):
    """
    Add the registered system to the workspace, or update it (same id). A high-risk or
    banned use is marked for review once, and the review is posted in ISO42001 Dashboard.
    """
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not workspace:
        logger.warning("AI system registered for unknown tenant %s", tenant_id)
        return
    saved = _saved({"tenant": tenant_id}).get("systems", [])
    before = next((s for s in saved if s.get("id") == state.get("sys_id")), {})
    system = {
        **{key.removeprefix("sys_"): state.get(key) for key in SYSTEM_FIELDS},
        "owner_name": _team_members(state).get(state.get("sys_owner"), ""),
        "registered_by": before.get("registered_by") or _person(state),
        "registered_at": before.get("registered_at") or _now(),
        "updated_at": _now(),
    }
    highest, _, _ = _system_tier(state)
    review = before.get("review")
    if highest in HIGH_TIERS and not review:
        team = _saved({"tenant": tenant_id}).get("team_setup") or {}
        review = {
            "status": "pending",
            "tier": highest,
            "sent_to": [p.get("name") for p in team.get("compliance", []) if p.get("name")],
            "at": _now(),
        }
        _in_background(_post_review, service_url, tenant_id, _portable(state), highest)
    if review:
        system["review"] = review
    systems = [s for s in saved if s.get("id") != system["id"]]
    _save(tenant_id, state, systems=[*systems, system])
    _track(
        tenant_id,
        state,
        first=("first_system_at",),
        systems_count=len(systems) + 1,
    )


def _post_review(service_url, tenant_id, state, tier):
    """Tell ISO42001 Dashboard that a high-risk (or banned) system needs a review."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not (workspace and workspace.dashboard_channel_id and service_url):
        return
    who = (state.get("name") or "Someone").strip()
    card = _card(
        [
            _text("🔎 **Review needed**", size="Medium"),
            _text(
                f"**{state.get('sys_name') or 'An AI system'}** was registered by {who} and "
                f"assessed as **{tier.lower()}**. The compliance team should review it.",
                spacing="Small",
            ),
        ],
        [_go("🔎 Review it", 43, state, primary=True, keep_inputs=False)],
    )
    try:
        bot_api.post_to_channel(
            service_url, tenant_id, workspace.dashboard_channel_id, bot_api.card_activity(card)
        )
    except Exception:
        logger.exception("Posting the review of %s failed", state.get("sys_id"))


# --- evidence, tasks and the starter checklist (screens 21, 22, 23, 27) -----------------
# Evidence is saved on the workspace (onboarding["evidence"]), one record per control and
# system ("" for organisation-wide). A control marked implemented or not applicable is
# done and leaves My tasks, Next best actions and the starter checklist.

EVIDENCE_STATUS = [
    ("implemented", "✅ Implemented", "implemented"),
    ("partial", "🟨 Partly in place", "partly in place"),
    ("planned", "🗓️ Planned", "planned"),
    ("na", "➖ Not applicable", "not applicable"),
]
DONE_STATUS = {"implemented", "na"}
EVIDENCE_STATUS_TITLES = [(value, title) for value, title, _ in EVIDENCE_STATUS]
SCOPES = ("system", "organisation")
MY_TASKS_SHOWN = 5


def _workspace(state):
    return TeamsWorkspace.objects.filter(tenant_id=state.get("tenant", "")).first()


def _evidence(state):
    """{(control, system id or ""): record} recorded for the organisation."""
    records = _saved(state).get("evidence", [])
    return {(r.get("control"), r.get("system", "")): r for r in records}


def _evidence_for(state, scope):
    """The system id evidence is recorded against ("" when organisation-wide)."""
    return state.get("sys_id", "") if scope == "system" else ""


def _is_done(evidence, code, system=""):
    return evidence.get((code, system), {}).get("status") in DONE_STATUS


def _system_state(system):
    """A saved system's answers as card state (sys_* keys)."""
    return {key: system.get(key.removeprefix("sys_")) for key in SYSTEM_FIELDS}


def _with_latest_system(state):
    """Without a system on the card (e.g. from the control panel), use the latest one."""
    if not state.get("sys_id"):
        systems = _saved(state).get("systems", [])
        if systems:
            state.update(_system_state(systems[-1]))
    return state


def _next_actions(state):
    """The controls still to do for the system and the organisation, best first."""
    laws = _system_laws(state)
    traits = _system_traits(state)
    names = {law["code"]: law["name"] for law in laws}
    names["iso"] = regulations.ISO_NAME
    evidence = _evidence(state)
    actions = []
    for code, scope in regulations.ACTIONS:
        closed = regulations.closes(code, laws, traits)
        if scope == "system" and not state.get("sys_id"):
            continue
        if not closed or _is_done(evidence, code, _evidence_for(state, scope)):
            continue
        icon, name = regulations.CONTROL[code]
        actions.append(
            {
                "code": code,
                "icon": icon,
                "name": name,
                "scope": scope,
                "applies": (state.get("sys_name") or "AI system")
                if scope == "system"
                else "Organisation-wide",
                "closes": sum(closed.values()),
                "laws": [names[law] for law in names if law in closed],
            }
        )
    return sorted(actions, key=lambda action: -action["closes"])


def _start_evidence(state):
    """Open the evidence form: the chosen control (if any), with what was recorded before."""
    if state.get("ev_control") not in regulations.CONTROL:
        state["ev_control"] = ""
    if state.get("ev_scope") not in SCOPES or not state.get("sys_id"):
        state["ev_scope"] = "system" if state.get("sys_id") else "organisation"
    before = _evidence(state).get((state["ev_control"], _evidence_for(state, state["ev_scope"])))
    before = before or {}
    state["ev_status"] = before.get("status", "")
    state["ev_link"] = before.get("link", "")
    state["ev_note"] = before.get("note", "")
    return state


def _evidence_subject(state):
    if state.get("ev_scope") == "system":
        return state.get("sys_name") or "AI system"
    return "your organisation"


def record_evidence_card(state, error=None):
    """Screen 21 (design 19): record evidence for a control."""
    if "ev_status" not in state:
        _start_evidence(state)
    return _card(
        [
            _hero(
                "sys-3",
                "Record evidence",
                f"For {_evidence_subject(state)}.",
            ),
            _text(f"For **{_evidence_subject(state)}**", size="Small", spacing="Medium"),
            _form_label("🧩 Which control? (required)"),
            _hint("One piece of evidence counts towards every law that needs it"),
            _choice(
                "ev_control",
                [(code, f"{icon} {name}") for code, icon, name in regulations.CONTROLS],
                state.get("ev_control"),
                placeholder="Select a control",
                required="Select a control.",
            ),
            _form_label("📍 Status (required)"),
            _hint("How far along you are"),
            _choice(
                "ev_status",
                [(value, title) for value, title, _ in EVIDENCE_STATUS],
                state.get("ev_status"),
                style="expanded",
                required="Select a status.",
            ),
            _form_label("🔗 Link to the proof"),
            _hint("A document, page or ticket your team can open"),
            _field("ev_link", state.get("ev_link", ""), placeholder="https://…", max_length=500),
            _form_label("📝 Note"),
            _hint("Anything a reviewer should know"),
            _field("ev_note", state.get("ev_note", ""), multiline=True, max_length=1000),
            _error(error),
        ],
        [_go("Save ✅", 22, state, primary=True, form="evidence")],
    )


def evidence_saved_card(state, error=None):
    """Screen 22 (design 20): evidence saved (screen 35 when marked not applicable)."""
    code = state.get("ev_control")
    icon, name = regulations.CONTROL.get(code, ("🧩", "Control"))
    status = {value: words for value, _, words in EVIDENCE_STATUS}.get(state.get("ev_status"), "")
    mark = "➖" if state.get("ev_status") == "na" else "✅"
    next_up = next(iter(_next_actions(state)), None)
    body = [
        _hero(
            "saved",
            "Evidence saved",
            f"{name} is {status} for {_evidence_subject(state)}.",
        ),
        _text(
            f"{mark} {icon} **{name}** marked **{status}** for {_evidence_subject(state)}.",
            spacing="Medium",
        ),
        _text(
            "Saved. This task stays in My tasks until it is implemented or marked not applicable.",
            isSubtle=True,
            spacing="Small",
        )
        if state.get("ev_status") not in DONE_STATUS
        else None,
    ]
    if state.get("ev_link"):
        body.append(
            {
                "type": "ActionSet",
                "actions": [
                    {
                        "type": "Action.OpenUrl",
                        "title": "🔗 Open the proof",
                        "url": state["ev_link"],
                    }
                ],
            }
        )
    if state.get("ev_scope") == "system" and code in regulations.ORGANISATION_CONTROLS:
        body.append(
            _hint(
                "This is usually an organisation-wide control. Your compliance team can record "
                "it once for every system."
            )
        )
    actions = []
    if next_up:
        body.append(
            _box(
                _lead("Up next"),
                _text(
                    f"{next_up['icon']} **{next_up['name']}** · {next_up['applies']}",
                    size="Small",
                ),
                spacing="Medium",
            )
        )
        actions.append(
            _go(
                "➡️ Next task",
                21,
                state,
                primary=True,
                keep_inputs=False,
                control=next_up["code"],
                scope=next_up["scope"],
            )
        )
    actions.append(_go("📋 My tasks", 23, state, keep_inputs=False))
    if state.get("ev_scope") == "system":
        actions.append(_go("🔎 Open assessment", 20, state, keep_inputs=False))
    else:
        actions.append(_go("✅ Starter checklist", 27, state, keep_inputs=False))
    body += [_notice(state), _error(error)]
    return _card(body, actions)


def _task_buttons(number, code, scope, state):
    """A task's buttons; `number` is None when it is the only one left."""
    prefix = f"{number} · " if number else ""
    return {
        "type": "ActionSet",
        "spacing": "Small",
        "actions": [
            _go(
                f"{prefix}🧾 Record evidence",
                21,
                state,
                keep_inputs=False,
                control=code,
                scope=scope,
            ),
            _go(
                f"{prefix}➖ Not applicable",
                "na",
                state,
                keep_inputs=False,
                control=code,
                scope=scope,
            ),
        ],
    }


def my_tasks_card(state, error=None):
    """Screen 23 (design 21): what to do next, the tasks that help most first."""
    _with_latest_system(state)
    every = _next_actions(state)
    tasks = every[:MY_TASKS_SHOWN]
    evidence = _evidence(state)
    recorded = {value: title for value, title, _ in EVIDENCE_STATUS}
    report = _compliance(state)
    if every:
        about = (
            f"Here {'is the one' if len(tasks) == 1 else f'are the {len(tasks)}'} to start with."
        )
    else:
        about = "Every control that applies has evidence."
    body = [
        _hero("tasks", "What to do next", "The tasks that help most come first."),
        _score_box(
            report["percent"],
            "compliant",
            _plural(len(every), "open task") if every else "No open tasks",
            about,
            [_plural(report["systems"], "AI system")],
        ),
    ]
    # Only the Undo button carries what to undo; the card's other buttons drop it.
    undo = state.pop("undo", None)
    if undo:
        body.append(
            _box(
                _columns(
                    [
                        (
                            "stretch",
                            [_text(f"{undo['name']} marked not applicable.", size="Small")],
                        ),
                        (
                            "auto",
                            [
                                {
                                    "type": "ActionSet",
                                    "actions": [
                                        _go(
                                            "↩️ Undo",
                                            "undo",
                                            {**state, "undo": undo},
                                            keep_inputs=False,
                                        )
                                    ],
                                }
                            ],
                        ),
                    ]
                ),
                style="accent",
                spacing="Medium",
            )
        )
    for number, task in enumerate(tasks, 1):
        status = evidence.get((task["code"], _evidence_for(state, task["scope"])), {}).get("status")
        so_far = f" · {recorded[status]}" if status in recorded else ""
        body.append(
            _box(
                _text(
                    f"**{number}** {task['icon']} **{task['name']}** · {task['applies']}{so_far}",
                    size="Small",
                ),
                _hint(
                    f"Counts towards {_plural(task['closes'], 'requirement')} in "
                    f"{', '.join(task['laws'])}"
                ),
                _task_buttons(number, task["code"], task["scope"], state),
                spacing="Small",
            )
        )
    if not every:
        body.append(_text("🎉 No open tasks.", size="Large", weight="Bolder", spacing="Medium"))
    body += [
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [
                _go("🎯 See all gaps", 24, state, keep_inputs=False),
                _go("📊 Compliance report", 25, state, keep_inputs=False),
            ],
        },
        _notice(state),
        _error(error),
    ]
    return _card(
        body,
        [
            _go("➕ Register AI system", 19, state, keep_inputs=False),
            _go("↺ Start the tasks again", "reset", state, keep_inputs=False),
        ],
    )


def _starter_items(state):
    """(step, control code, region or None) for every organisation, then its regions."""
    items = [(step, code, None) for step, code in regulations.FIRST_STEPS_EVERYWHERE]
    for region in _org_regions(state):
        items += [(step, code, region) for step, code in CHECKLISTS.get(region, [])]
    return items


def starter_checklist_card(state, error=None):
    """Screen 27: the starter checklist for the organisation's regions."""
    items = _starter_items(state)
    evidence, ticks = _evidence(state), _ticks(state)
    done = sum(_item_done(code, evidence, ticks) for _, code, _ in items)
    regions = [r for r in _org_regions(state) if any(region == r for *_, region in items)]
    where = "".join(f" and {' '.join(_region_label(r))}" for r in regions)
    body = [
        _header(state),
        _title(f"✅ Starter checklist · {done} of {len(items)} done"),
        _text(
            f"For your organisation{where}. Each item is an organisation-wide control, so "
            "finishing it counts towards every law at once.",
            isSubtle=True,
            spacing="Small",
        ),
    ]
    # Only the items still open are numbered; the last one left has plain buttons.
    left = len(items) - done
    number = 0
    for step, code, region in items:
        icon, name = regulations.CONTROL[code]
        finished = _item_done(code, evidence, ticks)
        if not finished and left > 1:
            number += 1
        label = f"**{number}** ❌" if not finished and left > 1 else ("✅" if finished else "❌")
        body += [
            _text(f"{label} {step}", spacing="Large", separator=True),
            _text(
                f"{icon} {name} · {_region_label(region)[0] if region else 'All regions'}",
                size="Small",
                isSubtle=True,
                spacing="None",
            ),
        ]
        if not finished:
            body.append(_task_buttons(number or None, code, "organisation", state))
    return _plain_card(body, [], error, state)


def _save_evidence(tenant_id, state):
    """Add or replace the record for this control and system."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not workspace:
        logger.warning("Evidence for unknown tenant %s", tenant_id)
        return
    record = {
        "control": state["ev_control"],
        "system": _evidence_for(state, state.get("ev_scope")),
        "system_name": state.get("sys_name", "") if state.get("ev_scope") == "system" else "",
        "status": state.get("ev_status", "implemented"),
        "link": state.get("ev_link", ""),
        "note": state.get("ev_note", ""),
        "by": _person(state),
        "at": _now(),
    }
    key = (record["control"], record["system"])
    records = [
        r
        for r in _saved({"tenant": tenant_id}).get("evidence", [])
        if (r.get("control"), r.get("system", "")) != key
    ]
    _save(tenant_id, state, evidence=[*records, record])
    _track(tenant_id, state, first=("first_evidence_at",), evidence_count=len(records) + 1)


# --- compliance report, ISO 42001 readiness, weekly digest (screens 25, 26, 31) ---------
# Scores come from the evidence recorded so far: implemented counts in full, partly in
# place half, planned not at all; not applicable is left out. A law's score is the share
# of its obligations closed across every registered system and the organisation.

EVIDENCE_SCORE = {"implemented": 1.0, "partial": 0.5, "planned": 0.0}
REPORT_ACTIONS_SHOWN = 3
WEAKEST_AREAS_SHOWN = 4
ISO_NEXT_SHOWN = 3
DIGEST_DAYS_AHEAD = 30


def _percent(done, total):
    return round(100 * done / total) if total else 0


def _level(percent):
    if percent < 50:
        return "🔴 At risk"
    if percent < 80:
        return "🟠 Needs work"
    return "🟢 On track"


def _readiness(percent):
    if percent < 10:
        return "Getting started"
    if percent < 50:
        return "In progress"
    if percent < 80:
        return "Well on the way"
    return "Ready for audit"


# What _saved read, per organisation, for the button press being answered (cleared at
# the start of each press and on every save).
_cache = threading.local()


def _saved(state):
    """Everything saved for the organisation: onboarding, plus systems, evidence, people."""
    tenant = state.get("tenant", "")
    cached = getattr(_cache, "saved", {})
    if tenant not in cached:
        cached[tenant] = store.workspace_data(tenant)
        _cache.saved = cached
    return cached[tenant]


def _forget():
    _cache.saved = {}


def _control_scores(evidence):
    """{control: best score across its records}; None when only marked not applicable."""
    scores = {}
    for (code, _), record in evidence.items():
        status = record.get("status")
        if status == "na":
            scores.setdefault(code, None)
        else:
            scores[code] = max(scores.get(code) or 0.0, EVIDENCE_SCORE.get(status, 0.0))
    return scores


def _compliance(state, region=None):
    """
    Scores and open actions across every registered system and the organisation; for a
    region (region reports), only its systems and its own laws count.
    """
    systems = _saved(state).get("systems", [])
    evidence = _evidence(state)
    names = {"iso": regulations.ISO_NAME}
    for system in systems:
        names.update({law["code"]: law["name"] for law in regulations.laws_for(system["regions"])})
    if region:
        own = {law["code"] for law in regulations.laws_for([region])}
        names = {code: name for code, name in names.items() if code in own}
        systems = [
            s for s in systems if own & {law["code"] for law in regulations.laws_for(s["regions"])}
        ]
    all_laws = [regulations.BY_CODE[code] for code in names if code != "iso"]
    all_traits = {t for system in systems for t in _system_traits(_system_state(system))}
    totals = dict.fromkeys(names, 0.0)
    done = dict.fromkeys(names, 0.0)
    open_actions = []
    for code, scope in regulations.ACTIONS:
        if scope == "system":
            targets = [
                (
                    system["id"],
                    system.get("name") or "AI system",
                    regulations.closes(
                        code,
                        regulations.laws_for(system["regions"]),
                        _system_traits(_system_state(system)),
                    ),
                )
                for system in systems
            ]
        else:
            targets = [("", "Organisation-wide", regulations.closes(code, all_laws, all_traits))]
        for system_id, applies, closed in targets:
            closed = {law: n for law, n in closed.items() if law in names}
            status = evidence.get((code, system_id), {}).get("status")
            if not closed or status == "na":
                continue
            for law, n in closed.items():
                totals[law] += n
                done[law] += n * EVIDENCE_SCORE.get(status, 0.0)
            if status not in DONE_STATUS:
                icon, name = regulations.CONTROL[code]
                open_actions.append(
                    {
                        "code": code,
                        "icon": icon,
                        "name": name,
                        "applies": applies,
                        "system": system_id,
                        "closes": sum(closed.values()),
                    }
                )
    scores = _control_scores(evidence)
    areas = []
    for area, prefixes in regulations.AREAS:
        values = [
            scores.get(code, 0.0)
            for code, *_ in regulations.CONTROLS
            if code.startswith(prefixes) and scores.get(code, 0.0) is not None
        ]
        if values:
            areas.append((area, _percent(sum(values), len(values))))
    return {
        "percent": _percent(sum(done.values()), sum(totals.values())),
        "by_law": [(names[law], _percent(done[law], totals[law])) for law in names],
        "open": sorted(open_actions, key=lambda action: -action["closes"]),
        "systems": len(systems),
        "high_risk": sum(_system_tier(_system_state(s))[0] in HIGH_TIERS for s in systems),
        "banned": sum(bool(_system_tier(_system_state(s))[2]) for s in systems),
        "by_law_code": [(law, _percent(done[law], totals[law])) for law in names],
        "areas": sorted(areas, key=lambda area: area[1])[:WEAKEST_AREAS_SHOWN],
        "all_areas": areas,
        "iso": _iso_readiness(scores),
    }


def _iso_readiness(scores):
    """(overall %, [(ref, title, %)]) for ISO/IEC 42001 from the control scores."""
    items = []
    for ref, title in regulations.ISO_42001:
        values = [
            scores.get(code, 0.0)
            for code in regulations.ISO_CONTROLS[ref]
            if scores.get(code, 0.0) is not None
        ]
        items.append((ref, title, _percent(sum(values), len(values)) if values else 100))
    return round(sum(p for *_, p in items) / len(items)), items


def _report_top(state, title, subtitle):
    """The dark banner of the report and digest: title, organisation and date, score."""
    report = _compliance(state, state.get("report_region"))
    return report, [
        _header(state, title),
        _text(
            f"{state.get('org') or 'Your organisation'} · {timezone.localdate():%d %b %Y}",
            size="Small",
            isSubtle=True,
            horizontalAlignment="Right",
            spacing="Small",
        ),
        {
            "type": "ColumnSet",
            "spacing": "Medium",
            "columns": [
                {
                    "type": "Column",
                    "width": "auto",
                    "items": [
                        _text(
                            f"{report['percent']}%",
                            size="ExtraLarge",
                            weight="Bolder",
                            color="Accent",
                        ),
                        _text("compliant", size="Small", isSubtle=True, spacing="None"),
                    ],
                },
                {
                    "type": "Column",
                    "width": "stretch",
                    "verticalContentAlignment": "Center",
                    "items": [
                        _text(subtitle, weight="Bolder"),
                        _text(_level(report["percent"]), spacing="Small"),
                    ],
                },
            ],
        },
    ]


def _tiles(tiles):
    return {
        "type": "ColumnSet",
        "spacing": "Medium",
        "separator": True,
        "columns": [
            {
                "type": "Column",
                "width": "stretch",
                "items": [
                    _text(str(number), size="ExtraLarge", weight="Bolder", color="Accent"),
                    _text(label, size="Small", isSubtle=True, spacing="None"),
                ],
            }
            for number, label in tiles
        ],
    }


def _percent_rows(rows):
    return {
        "type": "FactSet",
        "spacing": "Small",
        "facts": [{"title": name, "value": f"{percent}%"} for name, percent in rows],
    }


def _action_lines(actions, closes=True):
    return "\n\n".join(
        f"**{number}** {a['icon']} **{a['name']}** · {a['applies']}"
        + (f"\n\nCloses {a['closes']} legal obligations" if closes else "")
        for number, a in enumerate(actions, 1)
    )


def _score_row(title, detail, percent, action=None):
    """A line of the report: what, a word about it, and its score."""
    row = _box(
        _columns(
            [
                ("stretch", [_text(f"**{title}**", size="Small"), _hint(detail)]),
                ("auto", [_text(f"{percent}%", weight="Bolder")]),
            ]
        ),
        spacing="Small",
    )
    if action:
        row["selectAction"] = action
    return row


def _system_score(state, system, evidence):
    """(percent, highest tier, card state) for one saved system."""
    system_state = {**state, **_system_state(system)}
    every = [item for *_, items, _ in _requirements(system_state, evidence) for item in items]
    return _score_of(every), _system_tier(system_state)[0], system_state


def compliance_report_card(state, error=None):
    """Screen 25 (design 23): the compliance report, by law, system and region."""
    region = state.get("report_region")
    report = _compliance(state, region)
    org = state.get("org") or "Your organisation"
    where = f"{org}, {_region_label(region)[1]}" if region else org
    evidence = _evidence(state)
    first = report["open"][0]["name"] if report["open"] else ""
    body = [
        _hero(
            "sys-4",
            f"Compliance report · {' '.join(_region_label(region))}"
            if region
            else "Compliance report",
            f"{where} · {_long_date(timezone.localdate().isoformat())}",
        ),
        _score_box(
            report["percent"],
            "compliant",
            _level(report["percent"]),
            f"Best next step: {first}." if first else "Every control that applies has evidence.",
            [_plural(report["banned"], "banned use")] if report["banned"] else (),
        ),
        _columns(
            [
                ("stretch", [_stat(report["systems"], "AI systems")]),
                ("stretch", [_stat(report["high_risk"], "High risk")]),
                ("stretch", [_stat(len(report["by_law"]), "Laws and frameworks")]),
                ("stretch", [_stat(len(report["open"]), "Open gaps")]),
            ],
            spacing="Medium",
        ),
    ]
    laws = sorted(report["by_law_code"], key=lambda law: law[1])
    if laws:
        lines = []
        for code, percent in laws:
            law = regulations.BY_CODE.get(code)
            if law:
                lines.append(
                    _score_row(
                        law["name"],
                        regulations.STATUS[law["status"]][1],
                        percent,
                        _go(f"📚 {law['name']}", 28, state, keep_inputs=False, slim=True, law=code),
                    )
                )
            else:
                lines.append(_score_row(regulations.ISO_NAME, "Framework", percent))
        body += [
            _toggle_row("By law", "Lowest score first", "by-law"),
            {"type": "Container", "id": "by-law", "isVisible": True, "items": lines},
        ]
    systems = _saved(state).get("systems", [])
    if systems and not region:
        lines = []
        for system in systems:
            percent, tier, system_state = _system_score(state, system, evidence)
            lines.append(
                _score_row(
                    system.get("name") or "AI system",
                    tier,
                    percent,
                    _go(f"🔎 {system.get('name')}", 20, system_state, keep_inputs=False, slim=True),
                )
            )
        body += [
            _toggle_row("By AI system", _plural(len(systems), "system"), "by-system"),
            {"type": "Container", "id": "by-system", "isVisible": False, "items": lines},
        ]
    regions = [r for r in _org_regions(state) if regulations.laws_for([r])]
    if len(regions) > 1 and not region:
        lines = []
        for code in regions:
            part = _compliance(state, code)
            lines.append(
                _score_row(
                    _region_label(code)[1],
                    _plural(part["systems"], "AI system"),
                    part["percent"],
                    _go(
                        f"📊 {_region_label(code)[0]} report",
                        25,
                        state,
                        keep_inputs=False,
                        region=code,
                    ),
                )
            )
        body += [
            _toggle_row("By region", "Each region scored on its own laws", "by-region"),
            {"type": "Container", "id": "by-region", "isVisible": False, "items": lines},
        ]
    if report["areas"]:
        body += [
            _toggle_row("Weakest areas", "Where evidence is missing most", "areas"),
            {
                "type": "Container",
                "id": "areas",
                "isVisible": False,
                "items": [_score_row(area, "", percent) for area, percent in report["areas"]],
            },
        ]
    if report["open"]:
        lines = []
        for action in report["open"][:REPORT_ACTIONS_SHOWN]:
            scope = "system" if action["system"] else "organisation"
            target = {**state}
            if action["system"]:
                saved = next((x for x in systems if x.get("id") == action["system"]), None)
                target = {**state, **_system_state(saved)} if saved else state
            lines.append(
                _box(
                    _columns(
                        [
                            (
                                "stretch",
                                [
                                    _text(f"{action['icon']} **{action['name']}**", size="Small"),
                                    _hint(
                                        f"{action['applies']} · Counts towards "
                                        f"{_plural(action['closes'], 'requirement')}"
                                    ),
                                ],
                            ),
                            (
                                "auto",
                                [
                                    {
                                        "type": "ActionSet",
                                        "actions": [
                                            _go(
                                                "Add evidence",
                                                21,
                                                target,
                                                keep_inputs=False,
                                                slim=True,
                                                control=action["code"],
                                                scope=scope,
                                            )
                                        ],
                                    }
                                ],
                            ),
                        ]
                    ),
                    spacing="Small",
                )
            )
        body += [
            _toggle_row("Top actions", "What to do first", "top-actions"),
            {"type": "Container", "id": "top-actions", "isVisible": False, "items": lines},
        ]
    body += [
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [
                {
                    **documents.open_action(
                        "📄 Open full report", state.get("tenant", ""), "report"
                    ),
                    "style": "positive",
                },
                _go("🏅 ISO 42001 readiness", 26, state, keep_inputs=False),
            ],
        },
        _notice(state),
        _error(error),
        _text("ⓘ Not legal advice", size="Small", isSubtle=True, separator=True, spacing="Large"),
    ]
    return _card(body, [])


def _iso_next(scores):
    """Controls not yet in place, those closing duties in the most laws and ISO areas first."""
    refs = {}
    for ref, codes in regulations.ISO_CONTROLS.items():
        for code in codes:
            refs.setdefault(code, []).append(ref)
    # How many laws in the library have duties this control closes.
    laws = {
        code: [
            law["code"]
            for law in regulations.REGULATIONS
            if any(regulations.ISO_TO_CONTROL.get(o[2]) == code for o in law["obligations"])
        ]
        for code, *_ in regulations.CONTROLS
    }
    open_codes = [
        code
        for code, *_ in regulations.CONTROLS
        if code in refs and scores.get(code, 0.0) is not None and scores.get(code, 0.0) < 1
    ]
    ranked = sorted(open_codes, key=lambda code: (-len(laws.get(code, [])), -len(refs[code])))
    return [(code, refs[code], len(laws.get(code, []))) for code in ranked[:ISO_NEXT_SHOWN]]


ISO_STAGES = [
    "Getting started",
    "Building the management system",
    "Ready for stage 1 audit",
    "Ready for stage 2 audit",
]


def _iso_stage(percent):
    return ISO_STAGES[0 if percent < 25 else 1 if percent < 60 else 2 if percent < 85 else 3]


def iso_readiness_card(state, error=None):
    """Screen 26 (design 24): are you ready for ISO/IEC 42001 certification?"""
    _with_latest_system(state)
    scores = _control_scores(_evidence(state))
    percent, items = _iso_readiness(scores)
    stage = _iso_stage(percent)
    reached = ISO_STAGES.index(stage)
    met = sum(p >= 100 for *_, p in items)
    clauses = [(ref, title, p) for ref, title, p in items if "Cl." in ref]
    annex = [(ref, title, p) for ref, title, p in items if ref.startswith("A.")]
    clause_score = round(sum(p for *_, p in clauses) / len(clauses)) if clauses else 0
    do_next = []
    for code, refs, laws in _iso_next(scores):
        icon, name = regulations.CONTROL[code]
        also = f" · Also used by {_plural(laws, 'law')}" if laws else ""
        do_next.append(
            _box(
                _columns(
                    [
                        (
                            "stretch",
                            [
                                _text(f"{icon} **{name}**", size="Small"),
                                _hint(f"ISO {', '.join(refs[:3])}{also}"),
                            ],
                        ),
                        (
                            "auto",
                            [
                                {
                                    "type": "ActionSet",
                                    "actions": [
                                        _go(
                                            "Add evidence",
                                            21,
                                            state,
                                            keep_inputs=False,
                                            slim=True,
                                            control=code,
                                            scope="organisation",
                                        )
                                    ],
                                }
                            ],
                        ),
                    ]
                ),
                spacing="Small",
            )
        )
    body = [
        _hero(
            "iso",
            "Are you ready for certification?",
            "Evidence you record for any law counts here too.",
        ),
        _score_box(
            percent,
            "ready",
            stage,
            f"{met} of {len(items)} clauses and controls have full evidence.",
        ),
        _text(
            "  →  ".join(
                f"{'●' if index <= reached else '○'} {name}"
                for index, name in enumerate(ISO_STAGES)
            ),
            size="Small",
            spacing="Small",
        ),
    ]
    if do_next:
        body += [
            _toggle_row("Do next", "What moves you closest to certification", "iso-next"),
            {"type": "Container", "id": "iso-next", "isVisible": True, "items": do_next},
        ]
    body += [
        _toggle_row("Management system", f"Clauses 4 to 10 · {clause_score}% ready", "iso-clauses"),
        {
            "type": "Container",
            "id": "iso-clauses",
            "isVisible": not do_next,
            "items": [
                _score_row(f"{ref.removeprefix('Cl. ')} {title}", "", p)
                for ref, title, p in clauses
            ],
        },
        _toggle_row("Annex A controls", "A.2 to A.10", "iso-annex"),
        {
            "type": "Container",
            "id": "iso-annex",
            "isVisible": False,
            "items": [_score_row(f"{ref} {title}", "", p) for ref, title, p in annex],
        },
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [
                {
                    **documents.open_action(
                        "📄 Statement of Applicability", state.get("tenant", ""), "soa"
                    ),
                    "style": "positive",
                },
                _go("📊 Compliance report", 25, state, keep_inputs=False),
            ],
        },
        _hint("This is an estimate from your evidence. Only an accredited body can certify you."),
        _notice(state),
        _error(error),
        _text("ⓘ Not legal advice", size="Small", isSubtle=True, separator=True, spacing="Large"),
    ]
    return _card(body, [])


def _upcoming(state, days):
    """(date, law name, milestone) for the organisation's laws in the next `days` days."""
    today = timezone.localdate()
    horizon = today + timedelta(days=days)
    return sorted(
        (day, law["name"], what)
        for law in regulations.laws_for(_org_regions(state))
        for day, what in law["key_dates"]
        if today.isoformat() <= day <= horizon.isoformat()
    )


def _pending_reviews(state):
    return [
        x
        for x in _saved(state).get("systems", [])
        if (x.get("review") or {}).get("status") == "pending"
    ]


def weekly_digest_card(state, error=None):
    """Screen 31 (design 28): the week in AI compliance."""
    report = _compliance(state)
    coming = _dates_ahead(state, DIGEST_DAYS_AHEAD)
    today = timezone.localdate()
    monday = today - timedelta(days=today.weekday())
    first = report["open"][0]["name"] if report["open"] else ""
    body = [
        _hero(
            "digest",
            "Your week in AI compliance",
            f"{state.get('org') or 'Your organisation'} · week of {_long_date(monday.isoformat())}",
        ),
        _score_box(
            report["percent"],
            "compliant",
            _level(report["percent"]),
            f"Best next step: {first}." if first else "Every control that applies has evidence.",
        ),
        _columns(
            [
                ("stretch", [_stat(len(report["open"]), "Open gaps")]),
                ("stretch", [_stat(len(_pending_reviews(state)), "To review")]),
                ("stretch", [_stat(len(coming), f"Due in {DIGEST_DAYS_AHEAD} days")]),
                ("stretch", [_stat(report["systems"], "AI systems")]),
            ],
            spacing="Medium",
        ),
        _lead("Coming up"),
        _text(
            "\n".join(
                f"📅 {_long_date(day)} – **{law['name']}**: {what}" for day, law, what in coming
            )
            or f"No deadlines in the next {DIGEST_DAYS_AHEAD} days.",
            size="Small",
            spacing="Small",
        ),
        _lead("Top actions"),
        _text(
            _action_lines(report["open"][:REPORT_ACTIONS_SHOWN], closes=False)
            or "🎉 No open actions. Everything is recorded.",
            size="Small",
            spacing="Small",
        ),
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [
                _go("📊 Compliance report", 25, state, primary=True, keep_inputs=False),
                _go("🎯 All gaps", 24, state, keep_inputs=False),
            ],
        },
        _notice(state),
        _error(error),
    ]
    return _card(body, [_go("⚙️ Digest settings", 12, {**state, "review": 14}, keep_inputs=False)])


def digest_for(tenant_id):
    """The weekly digest for an organisation, from what its setup saved."""
    return show(31, _rehydrate({"tenant": tenant_id}))


# --- people and roles, region reports (screens 32, 33, 39, 40) --------------------------
# Roles are kept in the team setup saved on screen 13 (team_setup): admins, compliance,
# owners (contributors) and viewers. Changing a person's role moves them between lists.

ROLE_GROUPS = [
    ("admin", "🔑 Admin", "admins"),
    ("compliance", "🛡️ Compliance", "compliance"),
    ("contributor", "🧑‍💻 Contributor", "owners"),
    ("viewer", "👀 Viewer", "viewers"),
]
ROLE_CHOICES = [
    ("compliance", "🛡️ Compliance"),
    ("contributor", "🧑‍💻 Contributor (AI system owner)"),
    ("viewer", "👀 Viewer"),
    ("admin", "🔑 Admin"),
]
ROLE_KEY = {role: key for role, _, key in ROLE_GROUPS}


def _team_setup(state):
    """The saved roles, or just the person setting up as admin before setup is finished."""
    saved = _saved(state).get("team_setup") or {}
    return {
        key: list(saved.get(key) or ([_person(state)] if key == "admins" else []))
        for _, _, key in ROLE_GROUPS
    } | {"default_role": saved.get("default_role", "contributor")}


def _roles_body(state, team_setup):
    body = []
    for _, label, key in ROLE_GROUPS:
        people = team_setup[key]
        body += [
            _text(f"**{label}** ({len(people)})", spacing="Medium"),
            _text(
                ", ".join(p.get("name") or "Someone" for p in people) or "Nobody yet",
                isSubtle=not people,
                spacing="None",
            ),
        ]
    body.append(
        _text(
            f"Everyone else who uses iso42001ready gets the **{team_setup['default_role']}** role.",
            size="Small",
            isSubtle=True,
            spacing="Large",
        )
    )
    return body


def _people_buttons(state):
    return [
        _go("➕ Add or change people", 39, state, primary=True, keep_inputs=False),
        _go("🔑 Access requests", 46, state, keep_inputs=False),
        _go("👋 Welcome message", 47, state, keep_inputs=False),
        _go("⬅️ Control panel", 14, state, keep_inputs=False),
    ]


def settings_card(state, error=None):
    """Screen 41: change what setup saved."""
    body = [
        _header(state),
        _title("⚙️ Settings"),
        _text("Change what you set up for iso42001ready.", isSubtle=True, spacing="Small"),
        _row("🏢", "Organisation", "Name, sector, size and headquarters"),
        _row("📜", "AI policy details", "Owner, approver, ISO/IEC 42001 target, approved tools"),
        _row("🔔", "Alerts and digest", "Deadline reminders, weekly digest day, privacy"),
        _row("👥", "People and roles", "Who is admin, compliance, contributor or viewer"),
    ]
    review = {**state, "review": True}
    return _plain_card(
        body,
        [
            _go("🏢 Organisation", 6, review, keep_inputs=False),
            _go("📜 AI policy details", 38, state, keep_inputs=False),
            _go("🔔 Alerts and digest", 12, review, keep_inputs=False),
            _go("👥 People and roles", 32, state, keep_inputs=False),
        ],
        error,
        state,
    )


def people_roles_card(state, error=None):
    """Screen 32: who has which role."""
    body = [_header(state), _title("👥 People and roles"), *_roles_body(state, _team_setup(state))]
    return _plain_card(body, _people_buttons(state), error, state)


def people_form_card(state, error=None):
    """Screen 39: give people a role."""
    members = _team_members(state)
    return _card(
        [
            _form_title("People"),
            _text(
                "👥 Pick people and the role they should have. iso42001ready adds them to the "
                "right channels.",
                spacing="Small",
            ),
            _members_note(),
            _label("👥 People"),
            _choice(
                "people",
                list(members.items()),
                state.get("people", []),
                multi=True,
                placeholder="Pick people from your team",
            ),
            _label("🔑 Give them this role"),
            _choice("role", ROLE_CHOICES, state.get("role", "compliance"), style="expanded"),
            {
                "type": "Input.Toggle",
                "id": "notify",
                "title": "👋 Send them a welcome message",
                "value": "true" if state.get("notify", True) else "false",
                "valueOn": "true",
                "valueOff": "false",
                "spacing": "Medium",
            },
            _error(error),
        ],
        [_go("Save ✅", 40, state, primary=True), *_member_buttons(state, 39)],
    )


def people_saved_card(state, error=None):
    """Screen 40: the roles after a change."""
    members = _team_members(state)
    names = ", ".join(f"**{members.get(uid, 'Someone')}**" for uid in state.get("people", []))
    verb = "now has" if len(state.get("people", [])) == 1 else "now have"
    body = [
        _header(state),
        _title("👥 People and roles"),
        _text(f"✓ {names} {verb} the **{state.get('role', '')}** role.", spacing="Small"),
        *_roles_body(state, _team_setup(state)),
    ]
    return _plain_card(body, _people_buttons(state), error, state)


def _people_change_error(state):
    """Why the role change on screen 39 can't be saved, if it can't."""
    if not state.get("people"):
        return "Pick at least one person."
    if state.get("role") != "admin":
        admins = {p["aad"] for p in _team_setup(state)["admins"]}
        if admins and admins <= set(state["people"]):
            return "Keep at least one admin."
    return None


def _save_people(tenant_id, state, service_url):
    """Move the picked people into the chosen role and save the team setup."""
    members = _team_members(state)
    team_setup = _team_setup(state)
    picked = set(state["people"])
    for _, _, key in ROLE_GROUPS:
        team_setup[key] = [p for p in team_setup[key] if p.get("aad") not in picked]
    team_setup[ROLE_KEY[state["role"]]] += [
        {"aad": uid, "name": members.get(uid, "")} for uid in state["people"]
    ]
    saved = _saved({"tenant": tenant_id}).get("team_setup") or {}
    _save(tenant_id, state, team_setup={**saved, **team_setup})
    if state.get("notify"):
        names = [members.get(uid, "") for uid in state["people"]]
        _in_background(_welcome_people, service_url, tenant_id, names)
        for uid in state["people"]:
            card = show(47, {**_portable(state), "person": uid})
            _in_background(_tell, service_url, tenant_id, uid, "", bot_api.card_activity(card))
        TeamMember.objects.filter(tenant_id=tenant_id, aad__in=state["people"]).update(
            welcomed_at=timezone.now()
        )


def _welcome_people(service_url, tenant_id, names):
    """Greet people given a role, in ISO42001 Dashboard."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not (workspace and workspace.dashboard_channel_id and service_url):
        return
    try:
        bot_api.post_to_channel(
            service_url,
            tenant_id,
            workspace.dashboard_channel_id,
            {"type": "message", "text": f"👋 Welcome to iso42001ready, {', '.join(names)}!"},
        )
    except Exception:
        logger.exception("Welcome message failed for %s", tenant_id)


REVIEW_WORDS = {"pending": "In review", "approved": "Approved", "changes": "Changes requested"}


def _can_decide(state):
    """Admins and the compliance team approve high-risk systems or ask for changes."""
    team = _team_setup(state)
    return state.get("aad") in {p.get("aad") for p in team["admins"] + team["compliance"]}


def _saved_system(state):
    return next(
        (x for x in _saved(state).get("systems", []) if x.get("id") == state.get("sys_id")), None
    )


def _tier_reason(tier, system):
    if tier == regulations.TIERS[0]:
        return "A banned use is selected"
    if tier == "High risk":
        decisions = [
            title for value, title in DECISIONS if value in (system.get("decisions") or [])
        ]
        return "Influences decisions about " + ", ".join(t.split(" ", 1)[1] for t in decisions)
    if tier == "Limited risk":
        return "Talks to people or generates content"
    return "No high-risk or transparency duties apply"


def review_card(state, error=None):
    """Screen 43 (design 29): approve a high-risk system, or say what needs to change."""
    if not state.get("sys_id") and _pending_reviews(state):
        state.update(_system_state(_pending_reviews(state)[0]))
    system = _saved_system(state)
    if not system:
        return _card(
            [
                _hero("review", "Review", "There is no AI system to review."),
                _error(error),
            ],
            [_go("🗂️ See all AI systems", 44, state, keep_inputs=False)],
        )
    evidence = _evidence(state)
    name = system.get("name") or "AI system"
    review = system.get("review") or {}
    status = review.get("status")
    percent, highest, system_state = _system_score(state, system, evidence)
    rows = [row for row in _requirements(system_state, evidence) if row[3]]
    waiting = [x for x in _pending_reviews(state) if x.get("id") != system.get("id")]
    owner = system.get("owner_name") or "The business owner"
    if status == "pending":
        heading = f"Review needed: {name}"
        about = (f"{len(waiting) + 1} systems are waiting. " if waiting else "") + (
            "Approve it, or say what needs to change."
        )
    elif status in ("approved", "changes"):
        heading = f"{name} is approved" if status == "approved" else f"Changes requested: {name}"
        about = f"Decided on {_long_date(review.get('at', '')[:10])}."
    else:
        heading, about = name, "This system does not need a review."
    body = [
        _hero("review", heading, about),
        _score_box(
            percent,
            "compliant",
            _level(percent),
            f"{_plural(len(rows) + 1, 'law')} and frameworks apply.",
            [highest],
        ),
    ]
    banned = _system_tier(system_state)[2]
    if banned and status == "pending":
        body.append(
            _box(
                _text(
                    "⛔ At least one law bans this use. Speak to legal before it is used.",
                    size="Small",
                ),
                style="attention",
                spacing="Medium",
            )
        )
    by = (review.get("by") or {}).get("name") or "the compliance team"
    if status == "approved":
        body.append(
            _box(_text(f"✅ Approved by {by}. {owner} has been told.", size="Small"), style="good")
        )
    elif status == "changes":
        body.append(
            _box(
                _text(f"✏️ Changes requested by {by}:", size="Small"),
                _text(f"“{review.get('note', '')}”", size="Small", isSubtle=True),
                style="warning",
            )
        )
    registered = (system.get("registered_by") or {}).get("name") or "Someone"
    facts = [("Registered by", registered), ("Business owner", owner)]
    if system.get("purpose"):
        facts.append(("What it does", system["purpose"]))
    body.append(
        {
            "type": "FactSet",
            "spacing": "Medium",
            "facts": [{"title": k, "value": v} for k, v in facts],
        }
    )
    body += [
        _toggle_row("Tier by law", "How each law sees this system", "review-tiers"),
        {
            "type": "Container",
            "id": "review-tiers",
            "isVisible": False,
            "items": [
                item
                for law_name, tier, _, _ in rows
                for item in (
                    _text(f"**{law_name}** · {tier}", size="Small", spacing="Small"),
                    _hint(_tier_reason(tier, system)),
                )
            ],
        },
    ]
    gaps = [a for a in _next_actions(system_state) if a["scope"] == "system"][:3]
    if gaps:
        body += [
            _toggle_row("Biggest gaps", "What is missing most", "review-gaps"),
            {
                "type": "Container",
                "id": "review-gaps",
                "isVisible": status == "pending",
                "items": [
                    _text(f"**{n}** {a['icon']} {a['name']}", size="Small", spacing="Small")
                    for n, a in enumerate(gaps, start=1)
                ],
            },
        ]
    allowed = _can_decide(state)
    if status == "pending" and allowed:
        body += [
            _form_label("Message to the owner"),
            _field(
                "owner_message",
                "",
                multiline=True,
                placeholder="Optional: anything they should know",
                max_length=1000,
            ),
            _hint(f"{owner} will get this note."),
            {
                "type": "ActionSet",
                "spacing": "Medium",
                "actions": [
                    _go("✅ Approve", "review_approve", system_state, primary=True, slim=True),
                    {
                        "type": "Action.ToggleVisibility",
                        "title": "✏️ Request changes",
                        "targetElements": ["request-changes"],
                    },
                ],
            },
            {
                "type": "Container",
                "id": "request-changes",
                "isVisible": bool(error),
                "items": [
                    _form_label("What needs to change? (required)"),
                    _field(
                        "review_note",
                        state.get("review_note", ""),
                        multiline=True,
                        placeholder="e.g. Add a human check before a candidate is rejected",
                        max_length=1000,
                    ),
                    {
                        "type": "ActionSet",
                        "actions": [
                            _go(
                                "📨 Send", "review_changes", system_state, slim=True, form="review"
                            ),
                            {
                                "type": "Action.ToggleVisibility",
                                "title": "Cancel",
                                "targetElements": ["request-changes"],
                            },
                        ],
                    },
                ],
            },
        ]
    elif status == "pending":
        body.append(_hint("Only an admin or the compliance team can approve or request changes."))
    elif status and allowed:
        nxt = (
            _go(
                "➡️ Review the next system",
                43,
                {**state, **_system_state(waiting[0])},
                keep_inputs=False,
                slim=True,
            )
            if waiting
            else _go("🗂️ See all AI systems", 44, state, keep_inputs=False)
        )
        body.append(
            {
                "type": "ActionSet",
                "spacing": "Medium",
                "actions": [
                    nxt,
                    _go(
                        "↺ Review again",
                        "review_reopen",
                        system_state,
                        keep_inputs=False,
                        slim=True,
                    ),
                ],
            }
        )
    body += [_notice(state), _error(error)]
    return _card(body, [_go("🔎 Open assessment", 20, system_state, keep_inputs=False, slim=True)])


def _decide(tenant_id, state, status, service_url=""):
    """Save a review decision (None: open the review again) and tell the owner."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not workspace:
        return
    systems = _saved({"tenant": tenant_id}).get("systems", [])
    system = next((x for x in systems if x.get("id") == state.get("sys_id")), None)
    if not system:
        return
    if status == "changes":
        note = (state.pop("review_note", "") or "").strip()
    elif status == "approved":
        note = (state.pop("owner_message", "") or "").strip()
    else:
        note = ""
    entry = {"status": status or "pending", "note": note, "by": _person(state), "at": _now()}
    system["review"] = {**(system.get("review") or {}), **entry}
    system["review_history"] = [*(system.get("review_history") or []), entry]
    _save(tenant_id, state, systems=systems)
    decided = sum(
        1 for x in systems for h in x.get("review_history") or [] if h["status"] != "pending"
    )
    _track(tenant_id, state, reviews_decided=decided, last_review_at=timezone.now())
    name, by = system.get("name") or "Your AI system", entry["by"].get("name") or "Someone"
    text = ""
    if status:
        text = (
            f"✅ **{name}** was approved by {by}." + (f" {note}" if note else "")
            if status == "approved"
            else f"✏️ {by} asked for changes to **{name}**: {note}"
        )
    AIReview.objects.create(
        tenant_id=tenant_id,
        system_id=system["id"],
        status=entry["status"],
        note=note,
        message=text,
        by=entry["by"],
    )
    if text and system.get("owner"):
        outcome = show(45, {**_portable(state), **_system_state(system)})
        _in_background(
            _tell, service_url, tenant_id, system["owner"], text, bot_api.card_activity(outcome)
        )


def _tell(service_url, tenant_id, aad_id, text, message=None):
    """A 1:1 Teams message (text, or a card) to one person; in the channel if that fails."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not (workspace and workspace.dashboard_channel_id and service_url):
        return
    message = message or {"type": "message", "text": text}
    try:
        bot_api.send_personal(
            service_url, tenant_id, workspace.dashboard_channel_id, aad_id, message
        )
    except Exception:
        logger.warning("1:1 message to %s failed, posting in the channel", aad_id, exc_info=True)
        try:
            bot_api.post_to_channel(service_url, tenant_id, workspace.dashboard_channel_id, message)
        except Exception:
            logger.exception("Posting the review note failed for %s", tenant_id)


REGISTER_FILTERS = [
    ("all", "All"),
    ("high", "High risk"),
    ("review", "In review"),
    ("changes", "Changes requested"),
]


def _register_rows(state):
    """[(system, percent, tier, review status, card state)] for every saved system."""
    evidence = _evidence(state)
    rows = []
    for system in _saved(state).get("systems", []):
        percent, tier, system_state = _system_score(state, system, evidence)
        rows.append(
            (system, percent, tier, (system.get("review") or {}).get("status"), system_state)
        )
    return rows


def _register_match(row, key):
    _, _, tier, review, _ = row
    return {
        "all": True,
        "high": tier in HIGH_TIERS,
        "review": review == "pending",
        "changes": review == "changes",
    }[key]


def systems_register_card(state, error=None):
    """Screen 44 (design 30): every registered AI system, with filters and search."""
    rows = _register_rows(state)
    pick = state.get("sys_filter") if state.get("sys_filter") in dict(REGISTER_FILTERS) else "all"
    words = (state.get("sys_find") or "").lower().split()
    high = sum(_register_match(r, "high") for r in rows)
    body = [
        _hero(
            "register",
            "Your AI systems",
            f"{_plural(len(rows), 'system')} in the register, {high} high risk."
            if rows
            else "Everything you register is listed here.",
        ),
    ]
    if not rows:
        body.append(
            _box(
                _text("**No AI systems yet**"),
                _hint(
                    "Register the first one in about two minutes. We match it to every AI law "
                    "that applies."
                ),
                {
                    "type": "ActionSet",
                    "actions": [
                        _go("➕ Register AI system", 19, state, primary=True, keep_inputs=False)
                    ],
                },
                spacing="Medium",
            )
        )
    else:
        body += [
            {
                "type": "ActionSet",
                "spacing": "Medium",
                "actions": [
                    _go(
                        f"{'● ' if key == pick else ''}{label} "
                        f"({sum(_register_match(r, key) for r in rows)})",
                        44,
                        state,
                        keep_inputs=False,
                        slim=True,
                        sys_filter=key,
                    )
                    for key, label in REGISTER_FILTERS
                ],
            },
            _columns(
                [
                    (
                        "stretch",
                        [
                            _field(
                                "sys_find",
                                state.get("sys_find", ""),
                                placeholder="Search by name, owner or law",
                                max_length=100,
                            )
                        ],
                    ),
                    (
                        "auto",
                        [
                            {
                                "type": "ActionSet",
                                "actions": [_go("🔎 Search", 44, state, slim=True, form="systems")],
                            }
                        ],
                    ),
                ],
                spacing="Small",
            ),
        ]
        shown = 0
        for system, percent, tier, review, system_state in rows:
            laws = regulations.laws_for(system.get("regions") or [])
            text = " ".join(
                [
                    system.get("name") or "",
                    system.get("owner_name") or "",
                    system.get("purpose") or "",
                    *(law["name"] for law in laws),
                ]
            ).lower()
            if not (_register_match((system, percent, tier, review, None), pick)) or not all(
                w in text for w in words
            ):
                continue
            shown += 1
            tags = [tier] + ([REVIEW_WORDS[review]] if review in REVIEW_WORDS else [])
            body.append(
                _box(
                    _columns(
                        [
                            ("auto", [_text(f"{percent}%", weight="Bolder")]),
                            (
                                "stretch",
                                [
                                    _text(f"**{system.get('name') or 'AI system'}**", size="Small"),
                                    _hint(
                                        f"Owner: {system.get('owner_name') or 'You'} · "
                                        f"{_plural(len(laws) + 1, 'law')} and frameworks"
                                    ),
                                    _text(
                                        " · ".join(tags),
                                        size="Small",
                                        weight="Bolder",
                                        spacing="None",
                                    ),
                                ],
                            ),
                        ]
                    ),
                    selectAction=_go(
                        f"🔎 {system.get('name')}",
                        43 if review == "pending" else 20,
                        system_state,
                        keep_inputs=False,
                        slim=True,
                    ),
                    spacing="Small",
                )
            )
        if not shown:
            body.append(_text("No AI system matches.", spacing="Medium"))
        body.append(
            {
                "type": "ActionSet",
                "spacing": "Medium",
                "actions": [
                    _go("➕ Register AI system", 19, state, keep_inputs=False),
                    documents.open_action(
                        "⬇️ Download the register", state.get("tenant", ""), "register"
                    ),
                ],
            }
        )
    body += [_notice(state), _error(error)]
    return _card(body, [_go("📊 Compliance report", 25, state, keep_inputs=False)])


# --- the daily job: deadline reminders and the weekly digest --------------------------------
# Run once a day (GitHub Actions calls views.cron_daily). Each reminder and digest is
# posted once: what was sent is kept on the workspace.

JOB = {"name": "iso42001ready", "aad": ""}


def run_daily(today=None):
    """Post the reminders and digests due today. Returns how many were posted."""
    _forget()
    today = today or timezone.localdate()
    posted = {"reminders": 0, "digests": 0, "law_updates": 0}
    changed = _law_changes()
    for workspace in TeamsWorkspace.objects.filter(status=TeamsWorkspace.Status.READY).exclude(
        dashboard_channel_id=""
    ):
        try:
            _daily_for(workspace, today, posted, changed)
        except Exception:
            logger.exception("Daily job failed for %s", workspace.tenant_id)
    return posted


def _daily_for(workspace, today, posted, changed=None):
    saved = workspace.onboarding
    service_url = saved.get("service_url")
    if not service_url:
        return
    tenant = workspace.tenant_id
    state = _rehydrate({"tenant": tenant, **JOB})
    team = saved.get("team_setup") or {}
    sent = list(saved.get("reminders_sent") or [])

    def post(card):
        bot_api.post_to_channel(
            service_url, tenant, workspace.dashboard_channel_id, bot_api.card_activity(card)
        )

    for days in team.get("reminders") or []:
        due = (today + timedelta(days=int(days))).isoformat()
        for day, law, _ in _law_dates(state):
            key = f"{law['code']}|{day}|{days}"
            if day == due and key not in sent:
                post(show(42, {**state, "law": law["code"], "rdate": day}))
                sent.append(key)
                posted["reminders"] += 1
                _track(tenant, JOB, last_reminder_at=timezone.now())
    digests = list(saved.get("digests_sent") or [])
    day_name = today.strftime("%A").lower()
    if team.get("digest") == day_name and today.isoformat() not in digests:
        post(show(31, dict(state)))
        digests = [*digests, today.isoformat()][-20:]
        posted["digests"] += 1
        _track(tenant, JOB, last_digest_at=timezone.now())
    _save(tenant, JOB, reminders_sent=sent[-200:], digests_sent=digests)
    if changed:
        posted["law_updates"] += _post_law_updates(workspace, state, changed, post)


def _remember_service_url(tenant_id, service_url):
    """Keep where to post for the organisation (the daily job posts without an activity)."""
    if not (tenant_id and service_url):
        return
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if workspace and workspace.onboarding.get("service_url") != service_url:
        _save(tenant_id, JOB, service_url=service_url)


# --- roles and plans: who may do what ------------------------------------------------------
# Viewers read; contributors (AI system owners) also register systems and record their
# evidence; the compliance team also reviews and records organisation-wide evidence;
# admins also change settings, people and plans. The Free plan has the AI policy only.

RANK = {"viewers": 1, "owners": 2, "compliance": 3, "admins": 4}
ROLE_NAME = {
    "admins": "Admin",
    "compliance": "Compliance",
    "owners": "Contributor",
    "viewers": "Viewer",
}
ROLE_DOES = {
    "owners": "Registers AI systems and records their evidence",
    "compliance": "Reviews high-risk systems, records organisation-wide evidence, sees everything",
    "admins": "Also changes settings, people, regions and the plan",
}
# Things a lower role asks for (screen 50): what it is, the role it needs, where it opens.
LOCKED = {
    "register": ("Register an AI system", "owners", 19),
    "evidence": ("Record evidence", "owners", 21),
    "org-evidence": ("Record evidence for the whole organisation", "compliance", 21),
    "review": ("Review high-risk AI systems", "compliance", 43),
    "panel": ("Open the control panel", "compliance", 48),
    "people": ("Change people and roles", "admins", 32),
    "settings": ("Change the settings", "admins", 41),
    "policy": ("Change the AI policy", "admins", 36),
    "plan": ("Start the Pro trial", "admins", 10),
}
# What each screen (or button) needs, by role.
NEEDS = {
    19: "register",
    21: "evidence",
    22: "evidence",
    "na": "evidence",
    "undo": "evidence",
    "reset": "evidence",
    48: "panel",
    46: "people",
    32: "people",
    39: "people",
    40: "people",
    41: "settings",
    36: "policy",
    37: "policy",
    38: "policy",
    "approve": "policy",
    "policy_save": "policy",
    "trial": "plan",
    "review_approve": "review",
    "review_changes": "review",
    "review_reopen": "review",
    "grant": "people",
    "decline": "people",
    "undo_access": "people",
}
# What the Pro plan adds (screens 51 and 52): name, what it does, more, where it opens.
PRO = {
    "register": (
        "The AI system register",
        "Every system mapped to the laws in your regions",
        "Register a system with one short form. It is matched to every law and risk tier, and "
        "the register stays live.",
        44,
    ),
    "iso": (
        "ISO 42001 readiness",
        "A live score and your Statement of Applicability",
        "See how close you are to certification, clause by clause, with a Statement of "
        "Applicability to share.",
        26,
    ),
    "report": (
        "The compliance report",
        "On demand, by law, region and system",
        "A report for your board or auditor whenever you need one, by law, region and system.",
        25,
    ),
    "team": (
        "Reviews, tasks and reminders",
        "Approvals, evidence and legal dates for your whole team",
        "High-risk systems go to the right person to approve, owners get their tasks, and legal "
        "dates are never missed.",
        23,
    ),
}
PRO_NEEDS = {
    19: "register",
    20: "register",
    44: "register",
    54: "register",
    25: "report",
    33: "report",
    26: "iso",
    21: "team",
    22: "team",
    23: "team",
    24: "team",
    30: "team",
    31: "team",
    42: "team",
    43: "team",
    45: "team",
    53: "team",
    "na": "team",
    "undo": "team",
    "reset": "team",
}


def _role_of(state, aad=None):
    """The role (team setup list) of a person; whoever sets things up is an admin."""
    aad = aad if aad is not None else state.get("aad")
    team = _saved(state).get("team_setup") or {}
    if not any(team.get(key) for key in RANK):
        return "admins"
    for key in ("admins", "compliance", "owners", "viewers"):
        if aad and aad in {p.get("aad") for p in team.get(key) or []}:
            return key
    return {"viewer": "viewers"}.get(team.get("default_role"), "owners")


def _setup_finished(state):
    return bool((_saved(state).get("team_setup") or {}).get("finished_at"))


def _is_free(state):
    """On the Free plan: chose Free and has no Pro trial running."""
    saved = _saved(state)
    trial = saved.get("pro_trial")
    if trial:
        return (trial.get("ends_on") or "9999") < timezone.localdate().isoformat()
    return (saved.get("signup") or {}).get("plan") == "free"


def _needs(target, data, state):
    """("role", key) or ("plan", key) when the presser may not do this; else None."""
    key = NEEDS.get(target)
    if key == "evidence" and (data.get("scope") or state.get("ev_scope")) == "organisation":
        key = "org-evidence"
    if key and _setup_finished(state):
        need = LOCKED[key][1]
        if RANK[_role_of(state)] < RANK[need]:
            return "role", key
    feature = PRO_NEEDS.get(target)
    if feature and _is_free(state):
        return "plan", feature
    return None


def _people_list(state):
    """[(aad, name, role)] for everyone with a role."""
    team = _saved(state).get("team_setup") or {}
    return [
        (p.get("aad"), p.get("name") or "Someone", key)
        for key in ("admins", "compliance", "owners", "viewers")
        for p in team.get(key) or []
        if p.get("aad")
    ]


def _set_role(tenant_id, state, aad, name, role):
    """Move one person to a role list of the saved team setup (None: off every list)."""
    team = dict(_saved({"tenant": tenant_id}).get("team_setup") or {})
    for key in ("admins", "compliance", "owners", "viewers"):
        team[key] = [p for p in team.get(key) or [] if p.get("aad") != aad]
    if role:
        team[role] = [*team.get(role, []), {"aad": aad, "name": name}]
    _save(tenant_id, state, team_setup=team)


# --- screen 50: access needed -----------------------------------------------------------------


def _pending_request(state, aad=None):
    return (
        AccessRequest.objects.filter(
            tenant_id=state.get("tenant", ""),
            aad=aad or state.get("aad", ""),
            status=AccessRequest.Status.PENDING,
        )
        .order_by("-created_at")
        .first()
    )


def access_needed_card(state, error=None):
    """Screen 50 (design 37): that needs a higher role; ask an admin with one press."""
    key = state.get("want") if state.get("want") in LOCKED else "register"
    name, need, opens = LOCKED[key]
    role = _role_of(state)
    can = RANK[role] >= RANK[need]
    sent = _pending_request(state)
    last = (
        AccessRequest.objects.filter(tenant_id=state.get("tenant", ""), aad=state.get("aad", ""))
        .order_by("-created_at")
        .first()
    )
    declined = not can and not sent and last and last.status == AccessRequest.Status.DECLINED
    admins = [n for _, n, r in _people_list(state) if r == "admins"]
    if can:
        heading, about = "You have access", f"{name} is open to you."
    elif sent:
        heading, about = "Your request was sent", "You will get a message when it is granted."
    else:
        heading = f"That needs the {ROLE_NAME[need]} role"
        about = "An admin can give it to you. Ask with one press."
    step = 3 if can else 1 if sent else 0
    body = [
        _hero("access", heading, about),
        _box(
            _text(f"**{name}**"),
            _hint(f"{state.get('name') or 'You'} · {ROLE_NAME[role]} today"),
            spacing="Medium",
        ),
        {
            "type": "FactSet",
            "spacing": "Medium",
            "facts": [
                {"title": "Role needed", "value": ROLE_NAME[need]},
                {"title": "What it adds", "value": ROLE_DOES.get(need, "")},
                {"title": "Who decides", "value": ", ".join(admins) or "Your admins"},
            ],
        },
        _text(
            "  →  ".join(
                f"{'●' if i < step else '○'} {s_}"
                for i, s_ in enumerate(["Ask for access", "An admin decides", "You get a message"])
            ),
            size="Small",
            spacing="Medium",
        ),
    ]
    if declined:
        body.append(
            _box(
                _text(
                    "An admin declined this request on "
                    f"{_long_date(last.decided_at.date().isoformat())}.",
                    size="Small",
                ),
                style="warning",
            )
        )
    if can:
        actions = [_go(f"Open: {name}", opens, state, primary=True, keep_inputs=False)]
    elif sent:
        actions = [_go("🏠 Your home", 49, state, keep_inputs=False)]
    else:
        actions = [
            _go(
                "Ask again" if declined else "🙋 Request access",
                "ask_access",
                state,
                primary=True,
                keep_inputs=False,
                slim=True,
            ),
            _go("🏠 Your home", 49, state, keep_inputs=False),
        ]
    body += [
        {"type": "ActionSet", "spacing": "Medium", "actions": actions},
        _notice(state),
        _error(error),
    ]
    return _card(body, [])


def _ask_access(tenant_id, state, service_url):
    key = state.get("want") if state.get("want") in LOCKED else "register"
    need = LOCKED[key][1]
    if _pending_request(state) or RANK[_role_of(state)] >= RANK[need]:
        return
    AccessRequest.objects.create(
        tenant_id=tenant_id,
        aad=state.get("aad", ""),
        name=state.get("name", ""),
        need=need,
        wanted=key,
    )
    text = (
        f"🔑 {state.get('name') or 'Someone'} asked for {ROLE_NAME[need]} access "
        f"({LOCKED[key][0].lower()}). Open Access requests in iso42001ready to answer."
    )
    for aad, _, role in _people_list(state):
        if role == "admins" and aad != state.get("aad"):
            _in_background(_tell, service_url, tenant_id, aad, text)
    state["notice"] = "Your admins have been asked."


# --- screen 46: access requests ----------------------------------------------------------------


def access_requests_card(state, error=None):
    """Screen 46 (design 33): requests for a higher role, for admins to answer."""
    rows = list(
        AccessRequest.objects.filter(tenant_id=state.get("tenant", "")).order_by("-created_at")
    )
    waiting = [r for r in rows if r.status == AccessRequest.Status.PENDING]
    answered = [r for r in rows if r.status != AccessRequest.Status.PENDING][:10]
    body = [
        _hero(
            "access",
            "Access requests",
            (
                f"{'One person is' if len(waiting) == 1 else f'{len(waiting)} people are'} "
                "waiting for your answer."
            )
            if waiting
            else "Nobody is waiting for an answer.",
        ),
    ]
    undo = state.pop("undo_access", None)
    if undo:
        body.append(
            _box(
                _columns(
                    [
                        ("stretch", [_text(undo["said"], size="Small")]),
                        (
                            "auto",
                            [
                                {
                                    "type": "ActionSet",
                                    "actions": [
                                        _go(
                                            "↩️ Undo",
                                            "undo_access",
                                            {**state, "undo_access": undo},
                                            keep_inputs=False,
                                        )
                                    ],
                                }
                            ],
                        ),
                    ]
                ),
                style="accent",
                spacing="Medium",
            )
        )
    if not waiting:
        body.append(
            _box(
                _text("**No requests waiting**"),
                _hint(
                    "When someone needs a higher role, they press Request access and it arrives "
                    "here."
                ),
                spacing="Medium",
            )
        )
    for req in waiting:
        now = ROLE_NAME[_role_of(state, req.aad)]
        body.append(
            _box(
                _text(f"**{req.name or 'Someone'} asked for {ROLE_NAME[req.need]} access**"),
                _hint(f"{now} today · asked {_long_date(req.created_at.date().isoformat())}"),
                {
                    "type": "ActionSet",
                    "actions": [
                        _go(
                            f"✅ Give {ROLE_NAME[req.need]}",
                            "grant",
                            state,
                            primary=True,
                            keep_inputs=False,
                            slim=True,
                            request=str(req.pk),
                        ),
                        _go(
                            "Decline",
                            "decline",
                            state,
                            keep_inputs=False,
                            slim=True,
                            request=str(req.pk),
                        ),
                    ],
                },
                spacing="Small",
            )
        )
    if answered:
        body += [
            _toggle_row("Answered", _plural(len(answered), "request"), "answered"),
            {
                "type": "Container",
                "id": "answered",
                "isVisible": False,
                "items": [
                    _text(
                        f"{'✅' if r.status == AccessRequest.Status.GRANTED else '➖'} "
                        f"{r.name or 'Someone'} · {ROLE_NAME[r.need]} · {r.get_status_display()}",
                        size="Small",
                        spacing="Small",
                    )
                    for r in answered
                ],
            },
        ]
    body += [_notice(state), _error(error)]
    return _card(body, [_go("👥 People and roles", 32, state, keep_inputs=False)])


def _decide_request(tenant_id, state, request_id, grant, service_url):
    """Grant or decline an access request; the person is told."""
    req = next(
        (
            r
            for r in AccessRequest.objects.filter(
                tenant_id=tenant_id, status=AccessRequest.Status.PENDING
            )
            if str(r.pk) == str(request_id)
        ),
        None,
    )
    if not req:
        return
    before = _role_of({"tenant": tenant_id}, req.aad)
    listed = any(a == req.aad for a, _, _ in _people_list({"tenant": tenant_id}))
    req.status = AccessRequest.Status.GRANTED if grant else AccessRequest.Status.DECLINED
    req.decided_by = _person(state)
    req.decided_at = timezone.now()
    req.save()
    if grant:
        _set_role(tenant_id, state, req.aad, req.name, req.need)
        text = f"✅ You now have the {ROLE_NAME[req.need]} role in iso42001ready."
        said = f"{req.name} now has the {ROLE_NAME[req.need]} role and has been told."
    else:
        text = f"Your request for the {ROLE_NAME[req.need]} role was declined."
        said = f"Declined. {req.name} stays a {ROLE_NAME[before]}."
    _in_background(_tell, service_url, tenant_id, req.aad, text)
    # Undo puts back the role they had: a list, or none (the role for everyone else).
    state["undo_access"] = {"id": str(req.pk), "role": before if listed else None, "said": said}


def _undo_request(tenant_id, state):
    undo = state.pop("undo_access", None)
    req = next(
        (
            r
            for r in AccessRequest.objects.filter(tenant_id=tenant_id)
            if undo and str(r.pk) == undo["id"]
        ),
        None,
    )
    if not req:
        return
    if req.status == AccessRequest.Status.GRANTED:
        _set_role(tenant_id, state, req.aad, req.name, undo["role"])
    req.status = AccessRequest.Status.PENDING
    req.decided_by, req.decided_at = {}, None
    req.save()


# --- screen 47: the welcome message --------------------------------------------------------

CAN_DO = [
    ("Open the compliance report", "viewers"),
    ("Browse the regulation library", "viewers"),
    ("Register AI systems and record evidence", "owners"),
    ("Review high-risk AI systems", "compliance"),
    ("Record evidence for the whole organisation", "compliance"),
    ("Change settings, people and regions", "admins"),
]
ROLE_INTRO = {
    "admins": "You can change settings, people and regions, and approve high-risk AI systems.",
    "compliance": "You review high-risk AI systems, record organisation-wide evidence and share "
    "reports.",
    "owners": "Register each AI system you own. You will see which laws apply and exactly what "
    "to do next.",
    "viewers": "You can see the compliance level and open the full report at any time.",
}
ROLE_PHRASE = {
    "admins": "an Admin",
    "compliance": "on the Compliance team",
    "owners": "a Contributor",
    "viewers": "a Viewer",
}


def _role_buttons(role, state):
    if role in ("admins", "compliance"):
        first = [_go("🧭 Open control panel", 48, state, primary=True, keep_inputs=False)]
        second = (
            _go("🗺️ Region briefing", 18, state, keep_inputs=False)
            if role == "admins"
            else _go("📊 Compliance report", 25, state, keep_inputs=False)
        )
        return [*first, second]
    if role == "owners":
        return [
            _go("➕ Register AI system", 19, state, primary=True, keep_inputs=False),
            _go("🏠 Your home", 49, state, keep_inputs=False),
        ]
    return [
        _go("📊 Compliance report", 25, state, primary=True, keep_inputs=False),
        _go("🏠 Your home", 49, state, keep_inputs=False),
    ]


def welcome_card(state, error=None):
    """Screen 47 (design 34): the welcome message, for one person's role."""
    people = _people_list(state)
    person = next((p for p in people if p[0] == state.get("person")), None)
    if not person:
        person = (state.get("aad"), state.get("name") or "there", _role_of(state))
    aad, name, role = person
    org = state.get("org") or "your organisation"
    laws = len(_tracked_laws(state))
    body = [
        _hero(
            "welcome",
            f"Welcome to {org}'s AI compliance hub",
            "Nothing to install or learn: press a button, fill in a short form.",
        ),
        _box(
            _text(f"**Hi {name}, you are {ROLE_PHRASE[role]}**"),
            _text(ROLE_INTRO[role], size="Small", spacing="Small"),
            _hint(
                f"{', '.join(_region_label(r)[1] for r in _org_regions(state)) or 'Your regions'} "
                f"· {_plural(laws, 'law')} tracked"
            ),
            spacing="Medium",
        ),
        _lead("What you can do"),
        *(
            _text(
                f"{'✅' if RANK[role] >= RANK[need] else '🔒'} {text_}"
                + ("" if RANK[role] >= RANK[need] else " · needs a higher role"),
                size="Small",
                spacing="Small",
            )
            for text_, need in CAN_DO
        ),
    ]
    if _pending_request(state, aad):
        body.append(
            _hint("Your admins have been asked. You will get a message when it is granted.")
        )
    body.append({"type": "ActionSet", "spacing": "Medium", "actions": _role_buttons(role, state)})
    if _role_of(state) == "admins" and len(people) > 1:
        body += [
            _form_label("Preview another person"),
            _hint("Everyone gets the message for their own role"),
            _columns(
                [
                    (
                        "stretch",
                        [
                            _choice(
                                "person",
                                [(a, f"{n} · {ROLE_NAME[r]}") for a, n, r in people],
                                aad,
                            )
                        ],
                    ),
                    (
                        "auto",
                        [
                            {
                                "type": "ActionSet",
                                "actions": [
                                    _go("👀 Preview", 47, state, slim=True, form="preview")
                                ],
                            }
                        ],
                    ),
                ]
            ),
        ]
    body += [_notice(state), _error(error)]
    return _card(body, [_go("👥 People and roles", 32, state, keep_inputs=False)])


# --- screen 48: the control panel ------------------------------------------------------------


def control_card(state, error=None):
    """Screen 48 (design 35): the control panel for admins and the compliance team."""
    saved = _saved(state)
    role = _role_of(state)
    systems = saved.get("systems", [])
    waiting = len(_pending_reviews(state))
    if role == "admins":
        waiting += AccessRequest.objects.filter(
            tenant_id=state.get("tenant", ""), status=AccessRequest.Status.PENDING
        ).count()
    ahead = _dates_ahead(state, 730)
    next_date = f"{date.fromisoformat(ahead[0][0]):%d %b}" if ahead else "None"
    body = [
        _hero(
            "admin",
            "Control panel",
            f"{state.get('org') or 'Your organisation'} · {ROLE_NAME[role]}",
        )
    ]
    if not _setup_finished(state):
        body.append(
            _box(
                _columns(
                    [
                        (
                            "stretch",
                            [
                                _text(
                                    "Team setup is not finished. It takes about two minutes.",
                                    size="Small",
                                )
                            ],
                        ),
                        (
                            "auto",
                            [
                                {
                                    "type": "ActionSet",
                                    "actions": [
                                        _go(
                                            "Finish setup",
                                            11,
                                            state,
                                            primary=True,
                                            keep_inputs=False,
                                        )
                                    ],
                                }
                            ],
                        ),
                    ]
                ),
                style="warning",
                spacing="Medium",
            )
        )
    body += [
        _columns(
            [
                ("stretch", [_stat(len(systems), "AI systems")]),
                ("stretch", [_stat(waiting, "Waiting for you")]),
                ("stretch", [_stat(len(_people_list(state)), "People")]),
                ("stretch", [_stat(next_date, "Next key date")]),
            ],
            spacing="Medium",
        ),
        _lead("Manage"),
    ]
    for label, detail, target in (
        ("People and roles", "Who can do what", 32),
        ("AI systems", "The register, reviews and downloads", 44),
        ("Compliance report", "By law, region and system", 25),
        ("ISO 42001 readiness", "Your score and Statement of Applicability", 26),
        ("My tasks", "What to do next", 23),
        ("Deadlines", "Key legal dates", 30),
        ("AI policy", "Open, download or edit", 8),
        ("Region briefing", "What applies where you operate", 18),
    ):
        body.append(_link_row(label, detail, _go(f"🧭 {label}", target, state, keep_inputs=False)))
    body += [
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [
                _go("➕ Register AI system", 19, state, primary=True, keep_inputs=False),
                _go("🗞️ Weekly digest", 31, state, keep_inputs=False),
            ],
        },
        _notice(state),
        _error(error),
        _text(
            f"You are {ROLE_PHRASE[role]} · ⓘ Not legal advice",
            size="Small",
            isSubtle=True,
            separator=True,
            spacing="Large",
        ),
    ]
    return _card(body, [])


# --- screen 49: your home, for contributors and viewers --------------------------------------


def home_card(state, error=None):
    """Screen 49 (design 36): a contributor's or viewer's own home."""
    people = _people_list(state)
    asked = next((p for p in people if p[0] == state.get("person")), None)
    aad, name, role = asked or (state.get("aad"), state.get("name") or "there", _role_of(state))
    report = _compliance(state)
    evidence = _evidence(state)
    mine = [x for x in _saved(state).get("systems", []) if x.get("owner") == aad]
    tasks = []
    for system in mine:
        tasks += [
            a for a in _next_actions({**state, **_system_state(system)}) if a["scope"] == "system"
        ]
    ahead = _dates_ahead(state, 730)
    body = [
        _hero(
            "home",
            f"Hi {name}",
            f"{state.get('org') or 'Your organisation'} · You are a {ROLE_NAME[role]}",
        ),
    ]
    if role in ("admins", "compliance") and not asked:
        body.append(
            _box(
                _text("**This home is for Contributors and Viewers**", size="Small"),
                _hint("You are on the Compliance team or an Admin: you get the control panel."),
                {
                    "type": "ActionSet",
                    "actions": [
                        _go("🧭 Open control panel", 48, state, primary=True, keep_inputs=False)
                    ],
                },
                spacing="Medium",
            )
        )
    body.append(
        _score_box(
            report["percent"],
            "compliant",
            _level(report["percent"]),
            f"{state.get('org') or 'Your organisation'} as a whole.",
        )
    )
    if _pending_request(state, aad):
        body.append(_hint("Your admins have been asked for more access."))
    stats = (
        [(report["systems"], "In the register"), (len(_tracked_laws(state)), "Laws tracked")]
        if role == "viewers"
        else [(len(mine), "Your AI systems"), (len(tasks), "Your tasks")]
    )
    stats.append((f"{date.fromisoformat(ahead[0][0]):%d %b}" if ahead else "None", "Next key date"))
    body.append(_columns([("stretch", [_stat(n, w)]) for n, w in stats], spacing="Medium"))
    if role != "viewers":
        body.append(_lead("Your AI systems"))
        if not mine:
            body.append(
                _hint("You have no AI systems yet. Register the first one in about two minutes.")
            )
        for system in mine:
            percent, tier, system_state = _system_score(state, system, evidence)
            review = (system.get("review") or {}).get("status")
            body.append(
                _score_row(
                    system.get("name") or "AI system",
                    " · ".join([tier] + ([REVIEW_WORDS[review]] if review in REVIEW_WORDS else [])),
                    percent,
                    _go(
                        f"🔎 {system.get('name')}",
                        45 if review in ("approved", "changes") else 20,
                        system_state,
                        keep_inputs=False,
                        slim=True,
                    ),
                )
            )
        if tasks:
            body.append(_lead("Do this next"))
            body += [
                _text(
                    f"**{n}** {a['icon']} {a['name']} · {a['applies']}",
                    size="Small",
                    spacing="Small",
                )
                for n, a in enumerate(tasks[:3], start=1)
            ]
    locked = [
        (k, v)
        for k, v in LOCKED.items()
        if RANK[role] < RANK[v[1]] and k in ("register", "review", "panel", "people")
    ]
    if locked:
        body.append(_lead("Needs a higher role"))
        body += [
            _link_row(
                v[0],
                f"Needs the {ROLE_NAME[v[1]]} role",
                _go(f"🔒 {v[0]}", 50, state, keep_inputs=False, slim=True, want=k),
            )
            for k, v in locked
        ]
    actions = [_go("⏰ Deadlines", 30, state, keep_inputs=False)]
    if role != "viewers":
        actions.insert(0, _go("➕ Register AI system", 19, state, primary=True, keep_inputs=False))
    body += [{"type": "ActionSet", "spacing": "Medium", "actions": actions}]
    members = [(a, n, r) for a, n, r in people if r in ("owners", "viewers")]
    if _role_of(state) == "admins" and members:
        body += [
            _form_label("Preview another person"),
            _hint("Contributors and Viewers each see their own home"),
            _columns(
                [
                    (
                        "stretch",
                        [
                            _choice(
                                "person", [(a, f"{n} · {ROLE_NAME[r]}") for a, n, r in members], aad
                            )
                        ],
                    ),
                    (
                        "auto",
                        [
                            {
                                "type": "ActionSet",
                                "actions": [
                                    _go("👀 Preview", 49, state, slim=True, form="preview")
                                ],
                            }
                        ],
                    ),
                ]
            ),
        ]
    body += [_notice(state), _error(error)]
    return _card(body, [])


# --- screen 45: the review outcome ----------------------------------------------------------


def outcome_card(state, error=None):
    """Screen 45 (design 31): what was decided about a system, and what to do next."""
    system = _saved_system(state)
    if not system:
        decided = [
            x
            for x in _saved(state).get("systems", [])
            if (x.get("review") or {}).get("status") in ("approved", "changes")
        ]
        system = max(decided, key=lambda x: x["review"].get("at", ""), default=None)
    if not system:
        return _card(
            [_hero("outcome", "Review outcome", "Nothing has been decided yet."), _error(error)],
            [_go("🗂️ See all AI systems", 44, state, keep_inputs=False)],
        )
    evidence = _evidence(state)
    name = system.get("name") or "AI system"
    review = system.get("review") or {}
    status = review.get("status") or "none"
    owner = system.get("owner_name") or "the business owner"
    percent, highest, system_state = _system_score(state, system, evidence)
    heading = {
        "approved": f"{name} was approved",
        "changes": f"{name} needs changes",
        "pending": f"{name} is in review",
    }.get(status, name)
    about = {
        "approved": f"Sent to {owner}, the business owner.",
        "changes": f"Returned to {owner}, the business owner.",
        "pending": "The owner gets this message when a decision is made.",
    }.get(status, "This system does not need a review.")
    gaps = [a for a in _next_actions(system_state) if a["scope"] == "system"][:3]
    body = [
        _hero("outcome", heading, about),
        _score_box(
            percent,
            "compliant",
            {
                "approved": "Approved",
                "changes": "Changes requested",
                "pending": "Waiting for a decision",
            }.get(status, "No review needed"),
            f"{_level(percent)}. "
            + (
                "Evidence is still needed."
                if gaps
                else "Every control for this system has evidence."
            ),
            [highest],
        ),
    ]
    facts = [("Business owner", owner)]
    if review.get("at") and status != "pending":
        facts += [
            ("Reviewed by", (review.get("by") or {}).get("name") or "The compliance team"),
            ("Decided on", _long_date(review["at"][:10])),
        ]
    body.append(
        {
            "type": "FactSet",
            "spacing": "Medium",
            "facts": [{"title": k, "value": v} for k, v in facts],
        }
    )
    if review.get("note") and status != "pending":
        body += [
            _lead("What needs to change" if status == "changes" else "Message from the reviewer"),
            _text(f"“{review['note']}”", size="Small", isSubtle=True),
        ]
    if gaps:
        body.append(_lead("What to do next"))
        body += [
            _box(
                _columns(
                    [
                        ("auto", [_text(f"**{n}**", size="Small")]),
                        (
                            "stretch",
                            [
                                _text(f"{a['icon']} **{a['name']}**", size="Small"),
                                _hint(
                                    f"Counts towards {_plural(a['closes'], 'requirement')} in "
                                    f"{', '.join(a['laws'])}"
                                ),
                            ],
                        ),
                    ]
                ),
                selectAction=_go(
                    f"🧾 {a['name']}",
                    21,
                    system_state,
                    keep_inputs=False,
                    slim=True,
                    control=a["code"],
                    scope="system",
                ),
                spacing="Small",
            )
            for n, a in enumerate(gaps, start=1)
        ]
    actions = [_go("🔎 Open assessment", 20, system_state, keep_inputs=False, slim=True)]
    if status == "changes":
        actions.insert(
            0,
            _go(
                "📨 Send for review again",
                "review_resubmit",
                system_state,
                primary=True,
                keep_inputs=False,
                slim=True,
            ),
        )
    body += [
        {"type": "ActionSet", "spacing": "Medium", "actions": actions},
        _notice(state),
        _error(error),
    ]
    return _card(body, [_go("📋 My tasks", 23, state, keep_inputs=False)])


# --- screens 51 and 52: the Free plan ----------------------------------------------------------


def free_plan_card(state, error=None):
    """Screen 51 (design 38): the home of an organisation on the Free plan."""
    saved = _saved(state)
    ready = bool(saved.get("policy_created"))
    tenant = state.get("tenant", "")
    body = [
        _hero(
            "free",
            "Your Free plan",
            f"{state.get('org') or 'Your organisation'} · "
            f"{', '.join(_region_label(r)[1] for r in _org_regions(state)) or 'your regions'}",
        ),
    ]
    if not _is_free(state):
        body.append(
            _box(
                _text(
                    "You are on Pro now. This is the home people on the Free plan see.",
                    size="Small",
                ),
                {
                    "type": "ActionSet",
                    "actions": [_go("🧭 Open control panel", 48, state, keep_inputs=False)],
                },
                style="accent",
                spacing="Medium",
            )
        )
    body.append(
        _box(
            _text(f"**{'Your AI policy is ready' if ready else 'Create your AI policy'}**"),
            _hint(
                "13 sections and 3 annexes, aligned to ISO/IEC 42001."
                if ready
                else "Answer two short forms and we write it for you."
            ),
            {
                "type": "ActionSet",
                "actions": [
                    _go("📜 Open my AI policy", 8, state, primary=True, keep_inputs=False)
                    if ready
                    else _go("📜 Create my AI policy", 6, state, primary=True, keep_inputs=False),
                    *(
                        [documents.open_action("📝 Download Word", tenant, "policy-docx")]
                        if ready
                        else []
                    ),
                ],
            },
            spacing="Medium",
        )
    )
    if ready:
        body.append(
            _link_row(
                "Change policy details",
                "Owner, approver, laws and approved AI tools",
                _go("⚙️ Change policy details", 7, state, keep_inputs=False),
            )
        )
    body.append(_lead("Put your policy to work"))
    body += [
        _link_row(
            name, does, _go(f"🔒 {name}", 52, state, keep_inputs=False, slim=True, feature=key)
        )
        for key, (name, does, _, _) in PRO.items()
    ]
    body += [_notice(state), _error(error)]
    return _card(body, [_go("⭐ Compare plans", 9, state, keep_inputs=False)])


def part_of_pro_card(state, error=None):
    """Screen 52 (design 39): a Pro feature, from the Free plan."""
    key = state.get("feature") if state.get("feature") in PRO else "register"
    name, does, more, opens = PRO[key]
    free = _is_free(state)
    trial = _saved(state).get("pro_trial") or {}
    plural = key == "team"
    if free:
        heading = f"{name} {'are' if plural else 'is'} part of Pro"
        about = "Your Free plan includes your tailored AI policy."
    else:
        heading = f"{name} {'are' if plural else 'is'} unlocked"
        about = (
            f"Your Pro trial runs until {_long_date(trial['ends_on'])}."
            if trial.get("ends_on")
            else "It is part of your plan."
        )
    body = [
        _hero("free", heading, about),
        _box(_text(f"**{name}**"), _text(more, size="Small", spacing="Small"), spacing="Medium"),
        _lead("Pro also gives you" if free else "Also in your plan"),
        *(
            _text(f"⭐ **{n}** · {d}", size="Small", spacing="Small")
            for k, (n, d, _, _) in PRO.items()
            if k != key
        ),
    ]
    if free:
        body.append(_hint("Only an admin can start the trial. No card details needed."))
        actions = [
            _go("🚀 Start 14-day Pro trial", "trial", state, primary=True, keep_inputs=False),
            _go("⭐ Compare plans", 9, state, keep_inputs=False),
        ]
    else:
        actions = [
            _go("Open it", opens, state, primary=True, keep_inputs=False),
            _go("📜 My AI policy", 8, state, keep_inputs=False),
        ]
    body += [
        {"type": "ActionSet", "spacing": "Medium", "actions": actions},
        _notice(state),
        _error(error),
    ]
    return _card(body, [])


# --- screen 53: a law was updated -------------------------------------------------------------


def _fingerprint(law):
    return hashlib.sha256(json.dumps(law, sort_keys=True, default=str).encode()).hexdigest()


def law_update_card(state, error=None):
    """Screen 53 (design 40): one of the laws you track was updated in the library."""
    laws = _tracked_laws(state)
    law = regulations.BY_CODE.get(state.get("law"))
    law = law if law in laws else (laws[0] if laws else None)
    if not law:
        return _card(
            [
                _hero("law", "Law update", "You are not tracking any law yet."),
                _box(
                    _text("**No update to show**"),
                    _hint("Choose the laws you want to follow and updates are posted here."),
                    {
                        "type": "ActionSet",
                        "actions": [_go("⚖️ Choose laws", 7, state, keep_inputs=False)],
                    },
                    spacing="Medium",
                ),
                _error(error),
            ],
            [_go("⏰ All deadlines", 30, state, keep_inputs=False)],
        )
    evidence = _evidence(state)
    icon, word = regulations.STATUS[law["status"]]
    seen = (
        LawUpdate.objects.filter(law_code=law["code"], tenant_id=state.get("tenant", ""))
        .order_by("-created_at")
        .first()
    )
    changes = state.get("changes") or (seen.changes if seen else [])
    ahead = [x for x in _dates_ahead(state, 3650) if x[1] is law]
    reviewed = (seen.created_at.date() if seen else timezone.localdate()).isoformat()
    body = [
        _hero(
            "law",
            f"{law['name']} was updated",
            f"Reviewed in the library on {_long_date(reviewed)}.",
        ),
        _box(
            _text(law["summary"], size="Small"),
            _text(f"{icon} {word}", size="Small", weight="Bolder", spacing="Small"),
            spacing="Medium",
        ),
        {
            "type": "FactSet",
            "spacing": "Medium",
            "facts": [
                {"title": "Regulator", "value": law["regulator"]},
                {
                    "title": "Next date",
                    "value": f"{_long_date(ahead[0][0])}: {ahead[0][2]}"
                    if ahead
                    else "None scheduled",
                },
                {"title": "Asks for", "value": _plural(law["obligation_count"], "requirement")},
                *([{"title": "What changed", "value": ", ".join(changes)}] if changes else []),
            ],
        },
    ]
    hit = _affected(state, law["code"])
    body.append(
        _lead(
            f"Affects {_plural(len(hit), 'AI system')}"
            if hit
            else "No AI system registered under this law yet"
        )
    )
    for system in hit:
        percent, tier = _law_score(state, system, law["code"], evidence)
        body.append(
            _score_row(
                system.get("name") or "AI system",
                "This use is banned"
                if tier == regulations.TIERS[0]
                else f"{tier} · {percent}% compliant",
                percent,
                _go(
                    f"🔎 {system.get('name')}",
                    20,
                    {**state, **_system_state(system)},
                    keep_inputs=False,
                    slim=True,
                ),
            )
        )
    body.append(_hint("Updates are posted when the library entry of a law you track changes."))
    others = [x for x in laws if x is not law][:4]
    if others:
        body += [
            _toggle_row("Other laws you track", _plural(len(others), "law"), "other-laws"),
            {
                "type": "Container",
                "id": "other-laws",
                "isVisible": False,
                "items": [
                    _link_row(
                        x["name"],
                        " ".join(regulations.STATUS[x["status"]]),
                        _go(
                            f"⚖️ {x['name']}", 53, state, keep_inputs=False, slim=True, law=x["code"]
                        ),
                    )
                    for x in others
                ],
            },
        ]
    body += [
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [_go("⏰ All deadlines", 30, state, keep_inputs=False)],
        },
        _notice(state),
        _error(error),
    ]
    return _card(
        body, [_go("📚 About this law", 28, state, keep_inputs=False, slim=True, law=law["code"])]
    )


LAW_FIELDS = {
    "status": "status",
    "key_dates": "key dates",
    "obligations": "requirements",
    "penalties": "penalties",
    "summary": "summary",
    "regulator": "regulator",
}


def _law_changes():
    """
    {law code: what changed} for library entries changed since they were last seen. The
    library's own rows (tenant "") keep a copy of the entry to compare with.
    """
    changed = {}
    for law in regulations.REGULATIONS:
        mark = _fingerprint(law)
        last = (
            LawUpdate.objects.filter(tenant_id="", law_code=law["code"])
            .order_by("-created_at")
            .first()
        )
        if last and last.fingerprint == mark:
            continue
        before = last.changes[0] if last and last.changes else {}
        copy = json.loads(json.dumps(law, default=str))  # as stored: tuples become lists
        words = [w for key, w in LAW_FIELDS.items() if before and before.get(key) != copy.get(key)]
        LawUpdate.objects.create(
            tenant_id="", law_code=law["code"], fingerprint=mark, changes=[copy]
        )
        if last:  # the first time a law is seen is not an update
            changed[law["code"]] = words or ["library entry"]
    return changed


def _post_law_updates(workspace, state, changed, post):
    posted = 0
    for law in _tracked_laws(state):
        if law["code"] not in changed:
            continue
        mark = _fingerprint(law)
        if LawUpdate.objects.filter(
            tenant_id=workspace.tenant_id, law_code=law["code"], fingerprint=mark
        ).exists():
            continue
        post(show(53, {**state, "law": law["code"], "changes": changed[law["code"]]}))
        LawUpdate.objects.create(
            tenant_id=workspace.tenant_id,
            law_code=law["code"],
            fingerprint=mark,
            changes=changed[law["code"]],
        )
        posted += 1
    return posted


# --- screen 54: the control catalogue ---------------------------------------------------------

CONTROL_FILTERS = [
    ("all", "All"),
    ("need", "Needs evidence"),
    ("done", "In place"),
    ("later", "Not needed now"),
]


def controls_card(state, error=None):
    """Screen 54 (design 41): every control, what it closes and whether it is in place."""
    _with_latest_system(state)
    report = _compliance(state)
    open_codes = {a["code"] for a in report["open"]}
    evidence = _evidence(state)
    done_codes = {code for (code, _), r in evidence.items() if r.get("status") in DONE_STATUS}
    pick = state.get("ctl_filter") if state.get("ctl_filter") in dict(CONTROL_FILTERS) else "all"
    words = (state.get("ctl_find") or "").lower().split()

    def status_of(code):
        if code in open_codes:
            return "need"
        return "done" if code in done_codes else "later"

    asked_by = {
        code: [
            law
            for law in regulations.REGULATIONS
            if any(regulations.ISO_TO_CONTROL.get(o[2]) == code for o in law["obligations"])
        ]
        for code, *_ in regulations.CONTROLS
    }
    counts = {
        key: sum(status_of(c) == key for c, *_ in regulations.CONTROLS)
        for key in ("need", "done", "later")
    }
    body = [
        _hero(
            "controls",
            "Control catalogue",
            f"{len(regulations.CONTROLS)} controls that cover every law at once.",
        ),
        _columns(
            [
                ("stretch", [_stat(counts["need"], "Need evidence")]),
                ("stretch", [_stat(counts["done"], "In place")]),
                ("stretch", [_stat(len(regulations.CONTROLS), "In the catalogue")]),
            ],
            spacing="Medium",
        ),
        {
            "type": "ActionSet",
            "spacing": "Medium",
            "actions": [
                _go(
                    f"{'● ' if key == pick else ''}{label}",
                    54,
                    state,
                    keep_inputs=False,
                    slim=True,
                    ctl_filter=key,
                )
                for key, label in CONTROL_FILTERS
            ],
        },
        _columns(
            [
                (
                    "stretch",
                    [
                        _field(
                            "ctl_find",
                            state.get("ctl_find", ""),
                            placeholder="Search controls",
                            max_length=100,
                        )
                    ],
                ),
                (
                    "auto",
                    [
                        {
                            "type": "ActionSet",
                            "actions": [_go("🔎 Search", 54, state, slim=True, form="controls")],
                        }
                    ],
                ),
            ],
            spacing="Small",
        ),
    ]
    shown = 0
    words_of = {"need": "Needs evidence", "done": "In place", "later": "Not needed now"}
    for area, prefixes in regulations.AREAS:
        group = []
        for code, icon, name in regulations.CONTROLS:
            if not code.startswith(prefixes):
                continue
            state_ = status_of(code)
            text = " ".join([code, name, area, *(law["name"] for law in asked_by[code])]).lower()
            if (pick != "all" and state_ != pick) or not all(w in text for w in words):
                continue
            group.append(
                _link_row(
                    f"{icon} {name}",
                    f"{code} · {words_of[state_]}",
                    _go(f"🧩 {name}", 54, state, keep_inputs=False, slim=True, control_open=code),
                )
            )
            if state.get("control_open") == code:
                refs = regulations.ISO_REFS.get(code, [])
                scope = "organisation" if code in regulations.ORGANISATION_CONTROLS else "system"
                group.append(
                    {
                        "type": "Container",
                        "items": [
                            {
                                "type": "FactSet",
                                "facts": [
                                    {"title": "ISO 42001", "value": ", ".join(refs) or "–"},
                                    {
                                        "title": "Asked by",
                                        "value": ", ".join(law["name"] for law in asked_by[code])
                                        or "ISO/IEC 42001 only",
                                    },
                                    {
                                        "title": "Done once for",
                                        "value": "the whole organisation"
                                        if scope == "organisation"
                                        else "each AI system",
                                    },
                                ],
                            },
                            {
                                "type": "ActionSet",
                                "actions": [
                                    _go(
                                        "Update evidence"
                                        if state_ == "done"
                                        else "Record evidence",
                                        21,
                                        state,
                                        keep_inputs=False,
                                        slim=True,
                                        control=code,
                                        scope=scope
                                        if (scope == "organisation" or state.get("sys_id"))
                                        else "organisation",
                                    )
                                ],
                            },
                        ],
                    }
                )
        if group:
            shown += 1
            body += [_lead(area), *group]
    if not shown:
        body.append(_text("No control matches.", spacing="Medium"))
    body += [_notice(state), _error(error)]
    return _card(body, [_go("🎯 Open gaps", 24, state, keep_inputs=False)])


def region_reports_card(state, error=None):
    """Screen 33: compliance by region, each scored against its own laws only."""
    regions = [r for r in _org_regions(state) if regulations.laws_for([r])]
    body = [
        _header(state, "Compliance by region"),
        _text(
            f"{state.get('org') or 'Your organisation'} · {timezone.localdate():%d %b %Y}",
            size="Small",
            isSubtle=True,
            horizontalAlignment="Right",
            spacing="Small",
        ),
        _title("Compliance by region"),
        _text("Each region is scored only against its own laws.", isSubtle=True, spacing="Small"),
    ]
    for region in regions:
        report = _compliance(state, region)
        systems = report["systems"]
        body.append(
            {
                "type": "ColumnSet",
                "spacing": "Medium",
                "separator": True,
                "columns": [
                    {
                        "type": "Column",
                        "width": "auto",
                        "items": [
                            _text(
                                f"{report['percent']}%",
                                size="ExtraLarge",
                                weight="Bolder",
                                color="Accent",
                            )
                        ],
                    },
                    {
                        "type": "Column",
                        "width": "stretch",
                        "verticalContentAlignment": "Center",
                        "items": [
                            _text(f"**{' '.join(_region_label(region))}**"),
                            _text(
                                f"{systems} AI system{'s' if systems != 1 else ''} · "
                                f"{_level(report['percent'])[2:]}",
                                size="Small",
                                isSubtle=True,
                                spacing="None",
                            ),
                        ],
                    },
                ],
            }
        )
    if not regions:
        body.append(_text("No laws for your regions yet.", spacing="Medium"))
    return _plain_card(
        body,
        [
            _go(
                f"📊 {_region_label(region)[0]} report",
                25,
                state,
                keep_inputs=False,
                region=region,
            )
            for region in regions
        ],
        error,
        state,
    )


# --- the AI policy (screens 34, 36, 37, 38) ---------------------------------------------
# The policy is built from the setup answers (policy.py); sections edited on screen 37 are
# saved as `policy_edits`, approval as `policy_approved`. Open and Download use signed
# links to the documents (documents.py).

POLICY_FIELDS = ("owner", "approver", "report_to", "chair", "effective", "iso_months")
POLICY_FIELDS += ("entities", "tools", "other_tools")
FIELD_TABLE = ["Field", "Value"]
EDIT_MAX = 5000


def _policy_details(state):
    """The setup answers the policy is written from: saved ones, then this card's."""
    saved = _saved(state)
    details = {**(saved.get("setup") or {})}
    details.update({k: state[k] for k in SETUP_FIELDS if state.get(k) not in (None, "", [])})
    return details


def _policy(state):
    saved = _saved(state)
    return policy.build(_policy_details(state), saved.get("systems", []), saved.get("policy_edits"))


def _section(state):
    sections = _policy(state)
    return next((s for s in sections if s["id"] == state.get("section")), sections[0])


def ai_policy_card(state, error=None):
    """Screen 34: the organisation's AI governance policy."""
    _with_defaults(state)
    sections = _policy(state)
    approved = _saved(state).get("policy_approved")
    org = state.get("org") or "your organisation"
    status = (
        f"✓ Approved by {approved['approver']} on {approved['at'][:10]}"
        if approved
        else "✓ Ready · draft for approval"
    )
    lines = []
    for section in sections:
        number, name = policy.number_and_name(section)
        edited = " ✏️" if section["edited"] else ""
        lines.append(f"**{number}** {name}{edited} · ISO 42001 {section['iso']}")
    regions = " · ".join(" ".join(_region_label(r)) for r in _org_regions(state))
    body = [
        _header(state, "AI governance policy"),
        _text(
            f"{state.get('org') or 'Your organisation'} · {timezone.localdate():%d %b %Y}",
            size="Small",
            isSubtle=True,
            horizontalAlignment="Right",
            spacing="Small",
        ),
        _text(status, color="Good", weight="Bolder", spacing="Medium"),
        _title("Your AI governance policy"),
        _text(
            f"13 sections and 3 annexes tailored to {org}, each mapped to ISO/IEC 42001.",
            spacing="Small",
        ),
        _text(regions, isSubtle=True, spacing="Small"),
        _text("\n\n".join(lines), spacing="Medium"),
    ]
    tenant = state.get("tenant", "")
    actions = [
        documents.open_action("📄 Open the policy", tenant, "policy"),
        documents.open_action("📝 Download Word", tenant, "policy-docx"),
        _go("✏️ Edit a section", 36, state, keep_inputs=False),
        _go("⚙️ Change policy details", 38, state, keep_inputs=False),
    ]
    if not approved:
        actions.append(_go("🧾 Mark the policy as approved", "approve", state, keep_inputs=False))
    return _plain_card(body, actions, error, state)


def policy_edit_card(state, error=None):
    """Screen 36 (design 8a): pick the part of the policy to change."""
    sections = _policy(state)
    choices = [(s["id"], " ".join(policy.number_and_name(s))) for s in sections]
    return _card(
        [
            _hero(
                "edit-1",
                "Which part do you want to change?",
                "You can edit all 13 sections and 3 annexes.",
            ),
            _form_label("📑 Section (required)"),
            _choice(
                "section",
                choices,
                state.get("section"),
                placeholder="Select a section",
                required="Select a section.",
            ),
            _error(error),
        ],
        [_go("Next ➡️", 37, state, primary=True, form="section")],
    )


def _block_inputs(index, block):
    """The inputs that edit one block of a policy section."""
    kind = block[0]
    key = f"b{index}"
    if kind == "table" and block[1] == FIELD_TABLE:
        return [
            item
            for number, (field, value) in enumerate(block[2])
            for item in (_label(f"🗂️ {field}"), _field(f"{key}_{number}", value, max_length=500))
        ]
    if kind == "table":
        rows = "\n".join(" | ".join(row) for row in block[2])
        label = f"📊 Table: {' | '.join(block[1])} (one row per line, columns separated by |)"
        return [_label(label), _field(key, rows, multiline=True, max_length=EDIT_MAX)]
    if kind in ("ul", "ol", "levels"):
        label = "🏛️ Levels (one per line)" if kind == "levels" else "📋 List (one item per line)"
        return [
            _label(label),
            _field(key, "\n".join(block[1]), multiline=True, max_length=EDIT_MAX),
        ]
    label = {"h3": "🔠 Heading", "note": "📝 Note"}.get(kind, f"✏️ Paragraph {index + 1}")
    return [_label(label), _field(key, block[1], multiline=kind == "p", max_length=EDIT_MAX)]


def policy_section_card(state, error=None):
    """Screen 37: edit one section of the policy."""
    section = _section(state)
    state["section"] = section["id"]
    body = [
        _hero("edit-2", "Edit a section", "Change any text below, then save."),
        _text(
            f"✏️ **{section['title']}**. The policy is rewritten as soon as you save. "
            "Use **double asterisks** for bold.",
            size="Small",
            spacing="Medium",
        ),
        _label("🔤 Section title"),
        _field("sec_title", section["title"], max_length=200),
    ]
    for index, block in enumerate(section["blocks"]):
        body += _block_inputs(index, block)
    body += [
        {
            "type": "Input.Toggle",
            "id": "restore",
            "title": "↩️ Restore this section to the iso42001ready text",
            "value": "false",
            "valueOn": "true",
            "valueOff": "false",
            "spacing": "Large",
        },
        _error(error),
    ]
    return _card(body, [_go("Save and update", "policy_save", state, primary=True)])


def _edited_blocks(section, data):
    """The section's blocks with the text sent from screen 37."""
    blocks = []
    for index, block in enumerate(section["blocks"]):
        kind, key = block[0], f"b{index}"
        if kind == "table" and block[1] == FIELD_TABLE:
            rows = [
                [field, str(data.get(f"{key}_{n}", value)).strip()[:500]]
                for n, (field, value) in enumerate(block[2])
            ]
            blocks.append([kind, block[1], rows])
            continue
        if key not in data:
            blocks.append(list(block))
            continue
        value = str(data[key])[:EDIT_MAX]
        lines = [line.strip() for line in value.splitlines() if line.strip()]
        if kind == "table":
            width = len(block[1])
            rows = [([c.strip() for c in line.split("|")] + [""] * width)[:width] for line in lines]
            blocks.append([kind, block[1], rows])
        elif kind in ("ul", "ol", "levels"):
            blocks.append([kind, lines])
        else:
            blocks.append([kind, value.strip()])
    return blocks


def _save_policy_section(tenant_id, state, data):
    """Save (or, with Restore, drop) the edit of the section on screen 37."""
    section = _section(state)
    edits = dict(_saved(state).get("policy_edits") or {})
    if data.get("restore") == "true":
        edits.pop(section["id"], None)
        state["notice"] = f"↩️ {section['title']} is back to the iso42001ready text."
    else:
        title_text = str(data.get("sec_title", section["title"])).strip()[:200]
        edits[section["id"]] = {
            "title": title_text or section["title"],
            "blocks": _edited_blocks(section, data),
            "by": _person(state),
            "at": _now(),
        }
        state["notice"] = f"✅ {title_text or section['title']} is updated."
    _save(tenant_id, state, policy_edits=edits)


def policy_details_card(state, error=None):
    """Screen 38: the details the policy is written from."""
    _with_defaults(state)
    return _card(
        [
            _form_title("Your AI policy details"),
            _text(
                "📜 A few details for your AI governance policy. Everything is pre-filled; "
                "change what is different for you.",
                spacing="Small",
            ),
            _label("👤 Policy owner (role or name and role)"),
            _field("owner", state["owner"]),
            _label("🏛️ Who approves the policy and owns AI risk?"),
            _choice("approver", APPROVERS, state["approver"]),
            _label("📊 Where the AI risk report goes twice a year"),
            _field("report_to", state["report_to"]),
            _label("🪑 Chair of the AI Governance Committee"),
            _field("chair", state["chair"]),
            _label("📅 Effective date"),
            _field("effective", state["effective"]),
            _label("🏅 Align with ISO/IEC 42001 within"),
            _choice("iso_months", [(m, f"{m} months") for m in ISO_MONTHS], state["iso_months"]),
            _label("🏢 Subsidiaries or legal entities (one per line: name, country, what it does)"),
            _field(
                "entities",
                state["entities"],
                multiline=True,
                placeholder="Acme Arabia, Saudi Arabia, manufacturing of switchgear",
                max_length=2000,
            ),
            _label("🧰 AI tools you have approved (they go in the Approved AI Tools List)"),
            _choice("tools", AI_TOOLS, state["tools"], multi=True, style="expanded"),
            _label("➕ Other approved AI tools (comma separated)"),
            _field("other_tools", state["other_tools"], max_length=500),
            _error(error),
        ],
        [_go("Create my policy 📜", 34, state, primary=True, form="details")],
    )


SCREENS = {
    1: permissions_card,
    2: regions_plan_card,
    3: signup_card,
    4: consent_card,
    5: installed_card,
    6: organisation_card,
    7: policy_card,
    8: policy_written_card,
    9: compare_plans_card,
    10: trial_started_card,
    11: people_card,
    12: alerts_card,
    13: summary_card,
    14: control_panel_card,
    15: governance_welcome_card,
    16: alerts_welcome_card,
    17: reports_welcome_card,
    18: region_briefing_card,
    19: register_system_card,
    20: system_assessment_card,
    21: record_evidence_card,
    22: evidence_saved_card,
    23: my_tasks_card,
    24: next_actions_card,
    25: compliance_report_card,
    26: iso_readiness_card,
    27: starter_checklist_card,
    28: regulation_library_card,
    29: regulation_detail_card,
    30: deadlines_card,
    31: weekly_digest_card,
    32: people_roles_card,
    33: region_reports_card,
    34: ai_policy_card,
    35: evidence_saved_card,
    36: policy_edit_card,
    37: policy_section_card,
    38: policy_details_card,
    39: people_form_card,
    40: people_saved_card,
    41: settings_card,
    42: deadline_reminder_card,
    43: review_card,
    44: systems_register_card,
    45: outcome_card,
    46: access_requests_card,
    47: welcome_card,
    48: control_card,
    49: home_card,
    50: access_needed_card,
    51: free_plan_card,
    52: part_of_pro_card,
    53: law_update_card,
    54: controls_card,
}
# Screens whose "coming soon" buttons re-show the same card with a note.
SOON_SCREENS = {10, 14, 15, 16, 17, 18, 20, 24}


def first_card():
    return permissions_card({})


# --- button presses ---------------------------------------------------------------------


# Multi-select inputs and the values each may hold; anything else is dropped.
MULTI_INPUTS = {
    "regions": set(REGION_NAMES),
    "laws": set(REGION_NAMES),
    "standards": {value for value, _ in STANDARDS},
    "tools": {value for value, _ in AI_TOOLS},
    "reminders": {value for value, _ in REMINDERS},
    "sys_regions": {value for value, _ in SYSTEM_REGIONS},
    "sys_decisions": {value for value, _ in DECISIONS},
    "sys_traits": {value for value, _ in TRAITS},
    "sys_banned": PROHIBITED,
}
# People pickers: values must be members of the organisation's team.
PEOPLE_INPUTS = {key for key, *_ in PEOPLE_GROUPS}
# Single-choice inputs and their allowed values.
CHOICE_INPUTS = {
    "plan": {"free", "pro"},
    "sector": {value for value, _ in SECTORS},
    "size": {value for value, _ in SIZES},
    "hq": set(REGION_NAMES),
    "approver": {value for value, _ in APPROVERS},
    "iso_months": set(ISO_MONTHS),
    "default_role": {value for value, _ in ROLES},
    "digest": {value for value, _ in DIGEST_DAYS},
    "privacy": {value for value, _ in PRIVACY},
    "sys_role": {value for value, _ in SYSTEM_ROLES},
    "sys_size": {value for value, _ in SYSTEM_SIZES},
    "ev_control": set(regulations.CONTROL),
    "ev_status": {value for value, *_ in EVIDENCE_STATUS},
    "role": {value for value, _ in ROLE_CHOICES},
    "remind": {value for value, _ in REMINDER_CHOICES},
    "section": set(policy.SECTION_IDS),
}
TEXT_INPUTS = {
    "find": 100,
    "ctl_find": 100,
    "owner_message": 1000,
    "sys_find": 100,
    "review_note": 1000,
    "email": 200,
    "org": 60,
    "sector_other": 60,
    "owner": 200,
    "report_to": 200,
    "chair": 200,
    "effective": 200,
    "entities": 2000,
    "other_tools": 500,
    "sys_name": 80,
    "sys_purpose": 1000,
    "ev_link": 500,
    "ev_note": 1000,
}
# Saved on the workspace: what each part of onboarding produced.
SIGNUP_FIELDS = ("regions", "plan", "email", "org")
SETUP_FIELDS = (
    "org",
    "sector",
    "sector_other",
    "size",
    "hq",
    "regions",
    *SETUP_DEFAULTS,
    "laws",
)


def _merge_inputs(state, data):
    """Apply the inputs submitted with this button press to the answers so far."""
    for key, value in data.items():
        if key in MULTI_INPUTS:
            state[key] = [v for v in str(value).split(",") if v in MULTI_INPUTS[key]]
        elif key in PEOPLE_INPUTS or key == "people":
            members = _team_members(state)
            state[key] = [v for v in str(value).split(",") if v in members]
        elif key in CHOICE_INPUTS:
            if value in CHOICE_INPUTS[key]:
                state[key] = value
        elif key in TEXT_INPUTS:
            state[key] = str(value).strip()[: TEXT_INPUTS[key]]
        elif key == "sys_owner":
            if value in _team_members(state):
                state[key] = value
        elif key in ("agree", "welcome", "sys_public", "notify"):
            state[key] = value == "true"
    if state.get("remind"):
        state["reminders"] = state.pop("remind").split(",")
    if "regions" in data:
        # Laws follow the regions: drop laws for regions no longer picked.
        state["laws"] = [r for r in state.get("laws", state["regions"]) if r in state["regions"]]
    return state


# Forms whose main button names them ("form" in the button data): Teams leaves empty
# inputs out, so the inputs alone can't always tell these apart.
FORMS = {
    "regions": 2,
    "signup": 3,
    "organisation": 6,
    "policy": 7,
    "people": 11,
    "alerts": 12,
    "system": 19,
    "evidence": 21,
    "library": 28,
    "systems": 44,
    "review": 43,
    "controls": 54,
    "preview": 47,
    "finish": 13,
    "checklist": 14,
    "section": 36,
    "details": 38,
}
# A form's inputs that Teams leaves out when they are empty (a cleared text box or
# multi-select): a press of the form's main button sends them as empty.
FORM_INPUTS = {
    "regions": ("regions", "email"),
    "signup": ("org",),
    "organisation": ("org", "sector_other"),
    "policy": (
        "laws",
        "standards",
        "tools",
        "owner",
        "report_to",
        "chair",
        "effective",
        "entities",
        "other_tools",
    ),
    "people": ("compliance", "owners", "viewers"),
    "system": ("sys_purpose", "sys_regions", "sys_decisions", "sys_traits", "sys_banned"),
    "library": ("find",),
    "systems": ("sys_find",),
    "review": ("review_note",),
    "controls": ("ctl_find",),
    "evidence": ("ev_link", "ev_note"),
}


def _source_screen(data):
    """Which form a button press came from, told apart by the inputs it sent."""
    if data.get("form") in FORMS:
        return FORMS[data["form"]]
    if "role" in data:
        return 39
    if "ev_status" in data:
        return 21
    if "sys_name" in data:
        return 19
    if "sector" in data:  # screen 6 also sends regions and org
        return 6
    if "owner" in data:
        return 7
    if "regions" in data:
        return 2
    if "org" in data:
        return 3
    return None


def _role_clash(state):
    """Whether someone is picked for more than one role on screen 11."""
    picked = [user_id for key, *_ in PEOPLE_GROUPS for user_id in state.get(key) or []]
    return len(picked) != len(set(picked))


def _validate(state, data):
    """(error message, screen to show it on) if the form being left is incomplete."""
    source = _source_screen(data)
    if source is None and state.get("at") in (2, 3):
        # Teams leaves out inputs that are empty, so a blank form sends no fields at all.
        source = state["at"]
    if source == 3 and not state.get("regions"):
        return "Pick at least one region.", 2  # screen 3 has no region picker
    checks = {
        2: [
            (not state.get("regions"), "Pick at least one region."),
            (bool(state.get("email")) and not _is_email(state["email"]), "Enter a valid email."),
            (not state.get("agree"), "Please accept the terms to continue."),
        ],
        3: [
            (not state.get("org"), "Enter your organisation name."),
            (not state.get("agree"), "Please accept the terms to continue."),
        ],
        6: [
            (not state.get("org"), "Enter your organisation name."),
            (not state.get("sector"), "Select your sector."),
            (
                state.get("sector") == "other" and not state.get("sector_other"),
                "Enter your sector.",
            ),
            (not state.get("size"), "Select your size."),
            (not state.get("hq"), "Select your headquarters."),
        ],
        36: [(not state.get("section"), "Select a section.")],
        11: [
            (not state.get("default_role"), "Select a role."),
            (_role_clash(state), "Each person can have only one role."),
        ],
        12: [
            (not state.get("reminders"), "Select when to remind you."),
            (not state.get("digest"), "Select a day for the weekly digest."),
            (not state.get("privacy"), "Select who can see ISO42001 Dashboard."),
        ],
        38: [(not state.get("owner"), "Enter the policy owner.")],
        19: [
            (not state.get("sys_name"), "Enter the system name."),
            (not state.get("sys_regions"), "Pick at least one region."),
            (not state.get("sys_role"), "Select your role for this system."),
        ],
        21: [
            (state.get("ev_control") not in regulations.CONTROL, "Select a control."),
            (state.get("ev_status") not in dict(EVIDENCE_STATUS_TITLES), "Select a status."),
            (
                bool(state.get("ev_link"))
                and not state["ev_link"].startswith(("https://", "http://")),
                "The link must start with https://",
            ),
            (
                state.get("ev_status") in ("implemented", "partial")
                and not (state.get("ev_link") or state.get("ev_note")),
                "Add a link to the proof or a note.",
            ),
        ],
        7: [
            (
                not state.get("laws") and not state.get("standards"),
                "Pick at least one law or standard for your policy.",
            ),
            (not state.get("owner"), "Enter the policy owner."),
            (not state.get("approver"), "Select who approves the policy."),
            (not state.get("iso_months"), "Select your ISO/IEC 42001 time frame."),
        ],
    }
    if source == 39:
        message = _people_change_error(state)
        return (message, source) if message else (None, None)
    for failed, message in checks.get(source, []):
        if failed:
            return message, source
    return None, None


def _save(tenant_id, state, **extra):
    """Merge this part of onboarding into what the workspace has saved."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not workspace:
        logger.warning("Onboarding answers for unknown tenant %s", tenant_id)
        return
    workspace.onboarding = store.save(tenant_id, workspace.onboarding, extra, _person(state))
    workspace.save(update_fields=["onboarding", "updated_at"])
    _forget()


def _now():
    return timezone.now().isoformat()


def _person(state):
    return {"name": state.get("name", ""), "aad": state.get("aad", "")}


# --- ← Back ----------------------------------------------------------------------------
# Every card from screen 2 on has a Back button. The card state remembers the screens
# visited ("trail"); Back returns to the last one. A card with no trail (a new post in
# ISO42001 Dashboard) goes back to the previous setup screen, or to the control panel.

TRAIL_LENGTH = 8
SETUP_LAST = 14


def _arrive(state, screen):
    """Record that `screen` is shown next, remembering where the user came from."""
    previous = state.get("at")
    trail = state.get("trail", [])
    if screen in trail:
        # Back on a screen seen before (e.g. tasks → evidence → saved → tasks): drop the
        # loop, so Back leads out of it instead of round it.
        state["trail"] = trail[: trail.index(screen)]
    elif previous and previous != screen:
        state["trail"] = [*trail, previous][-TRAIL_LENGTH:]
    state["at"] = screen
    return screen


def _back_screen(state):
    trail = list(state.get("trail", []))
    screen = trail.pop() if trail else None
    if screen not in SCREENS:
        at = state.get("at") or SETUP_LAST
        screen = at - 1 if 1 < at <= SETUP_LAST else SETUP_LAST
    state["trail"] = trail
    state["at"] = screen
    return screen


def _with_back(card, state):
    """Put ← Back first on every card after screen 1."""
    if (state.get("at") or 1) > 1:
        card["actions"] = [_go("← Back", "back", state, keep_inputs=False), *card["actions"]]
    return card


def show(screen, state):
    """A card to post on its own (welcome posts, digest): it has no trail yet."""
    state.pop("trail", None)
    state["at"] = screen
    return _with_back(SCREENS[screen](state), state)


def _signed_in_email(activity, state):
    """(email, "login" or "teams") of the person pressing the button, or ("", "")."""
    if state.get("aad"):
        user = (
            get_user_model()
            .objects.filter(ms_oid=state["aad"], ms_tenant_id=state.get("tenant", ""))
            .exclude(email="")
            .first()
        )
        if user:
            return user.email, "login"
    sender, conversation = activity.get("from") or {}, activity.get("conversation") or {}
    if not (activity.get("serviceUrl") and sender.get("id") and conversation.get("id")):
        return "", ""
    try:
        member = bot_api.member(activity["serviceUrl"], conversation["id"], sender["id"])
    except Exception:
        logger.warning("Could not look up the email of %s", sender.get("id"), exc_info=True)
        return "", ""
    email = (member.get("email") or member.get("userPrincipalName") or "")[:200]
    return email, "teams" if email else ""


def _rehydrate(state):
    """Fill a slim button's state back in from what the organisation saved."""
    saved = _saved(state)
    for answers in (saved.get("setup") or {}, saved.get("signup") or {}):
        for key, value in answers.items():
            if value is not None:
                state.setdefault(key, value)
    team = saved.get("team_setup") or {}
    for key, *_ in PEOPLE_GROUPS:
        state.setdefault(key, [p["aad"] for p in team.get(key, []) if p.get("aad")])
    for key in ("default_role", "reminders", "digest", "privacy", "welcome"):
        if key in team:
            state.setdefault(key, team[key])
    if saved.get("pro_trial"):
        state.setdefault("trial_ends", saved["pro_trial"].get("ends_on"))
    system = next(
        (
            x
            for x in saved.get("systems", [])
            if state.get("sys_id") and x.get("id") == state["sys_id"]
        ),
        None,
    )
    if system:
        state.update(_system_state(system))
    return state


def handle_submit(activity):
    """The card that replaces the one whose Action.Submit button was pressed."""
    data = activity.get("value") or {}
    invoke = {**activity, "value": {"action": {"verb": data.get("verb"), "data": data}}}
    return handle_action(invoke)["value"]


def handle_action(activity):
    """Answer an adaptiveCard/action invoke with the next screen (invoke response body)."""
    _forget()
    action = (activity.get("value") or {}).get("action") or {}
    data = action.get("data") or {}
    try:
        state = json.loads(data.get("s") or "{}")
    except ValueError:
        state = {}
    sender = activity.get("from") or {}
    # The person pressing is who Teams says it is, never who the card was made for:
    # cards in a channel are shared, and roles decide what each person may do.
    if sender.get("aadObjectId"):
        state["aad"] = sender["aadObjectId"]
        state["name"] = sender.get("name") or state.get("name", "")
    state.setdefault("name", sender.get("name", ""))
    state.setdefault("aad", sender.get("aadObjectId", ""))
    tenant_id = ((activity.get("channelData") or {}).get("tenant") or {}).get("id", "")
    state["tenant"] = tenant_id  # people pickers look up this organisation's team
    if state.pop("slim", None):
        _rehydrate(state)
    _remember_service_url(tenant_id, activity.get("serviceUrl"))

    state.pop("agree", None)  # terms must be accepted on each screen that asks for them
    data = {**{key: "" for key in FORM_INPUTS.get(data.get("form"), ())}, **data}
    _merge_inputs(state, data)
    if data.get("law") in regulations.BY_CODE:  # a law button in the regulation library
        state["law"] = data["law"]
    if data.get("open_law"):  # a law's row on the assessment (screen 20)
        state["open_law"] = str(data["open_law"])[:40]
    if data.get("rdate"):  # a date on the deadlines (screen 30)
        state["rdate"] = str(data["rdate"])[:10]
    if data.get("sys_filter") in dict(REGISTER_FILTERS):  # the register's filters (screen 44)
        state["sys_filter"] = data["sys_filter"]
    for key, allowed in (
        ("want", LOCKED),
        ("feature", PRO),
        ("ctl_filter", dict(CONTROL_FILTERS)),
        ("control_open", regulations.CONTROL),
    ):
        if data.get(key) in allowed:
            state[key] = data[key]
    if data.get("person"):  # the preview pickers (screens 47, 49)
        state["person"] = str(data["person"])[:64]
    if data.get("control") in regulations.CONTROL:  # a task's buttons (screens 23, 27)
        state["ev_control"] = data["control"]
    if data.get("scope") in SCOPES:
        state["ev_scope"] = data["scope"]

    target = data.get("to", 1)
    target = int(target) if str(target).isdigit() else target
    blocked = _needs(target, data, state) if action.get("verb") == VERB else None
    if action.get("verb") != VERB:
        card = first_card()
    elif blocked and blocked[0] == "role":
        state["want"] = blocked[1]
        card = SCREENS[_arrive(state, 50)](state)
    elif blocked:
        state["feature"] = blocked[1]
        card = SCREENS[_arrive(state, 52)](state)
    elif target == "ask_access":  # screen 50
        _ask_access(tenant_id, state, activity.get("serviceUrl", ""))
        card = SCREENS[_arrive(state, 50)](state)
    elif target in ("grant", "decline"):  # screen 46
        _decide_request(
            tenant_id, state, data.get("request"), target == "grant", activity.get("serviceUrl", "")
        )
        card = SCREENS[_arrive(state, 46)](state)
    elif target == "undo_access":
        _undo_request(tenant_id, state)
        card = SCREENS[_arrive(state, 46)](state)
    elif target == "review_resubmit":  # screen 45: the owner sends it again
        _decide(tenant_id, state, None, activity.get("serviceUrl", ""))
        state["notice"] = f"{state.get('sys_name') or 'The system'} is waiting for review again."
        card = SCREENS[_arrive(state, 45)](state)
    elif target == "back":  # no saving: just show the previous screen again
        card = SCREENS[_back_screen(state)](state)
    elif target == "defaults":  # "Use defaults" on screen 5: skip the setup forms
        _with_defaults(state)
        _save_policy(tenant_id, state, defaults=True)
        _track(
            tenant_id,
            state,
            8,
            first=("installed_at", "policy_ready_at"),
            choice="defaults",
            policy_created_at=timezone.now(),
        )
        _arrive(state, 8)
        card = policy_written_card(state)
    elif target == "trial":
        # One trial per organisation: pressing Start again keeps the first one.
        workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
        started = (workspace.onboarding if workspace else {}).get("pro_trial")
        if started:
            state["trial_ends"] = started["ends_on"]
        else:
            state["trial_ends"] = _trial_until(state)
            _save(
                tenant_id,
                state,
                pro_trial={**_person(state), "started_at": _now(), "ends_on": state["trial_ends"]},
            )
        _track(tenant_id, state, 10, first=("trial_started_at",))
        _arrive(state, 10)
        card = trial_started_card(state)
    elif target == "na":  # "Not applicable" on a task (screens 23, 27): record it
        from_tasks = state.get("at") == 23
        code = state.get("ev_control")
        if code in regulations.CONTROL:
            key = (code, _evidence_for(state, state.get("ev_scope")))
            before = _evidence(state).get(key)
            state["ev_status"] = "na"
            state["ev_link"] = state["ev_note"] = ""
            _save_evidence(tenant_id, state)
            if from_tasks:
                state["undo"] = {
                    "control": key[0],
                    "system": key[1],
                    "name": regulations.CONTROL[code][1],
                    "before": before,
                }
        card = SCREENS[_arrive(state, 23 if from_tasks else 35)](state)
    elif target in ("review_approve", "review_changes", "review_reopen"):  # screen 43
        if not _can_decide(state):
            error = "Only an admin or the compliance team can approve or request changes."
        elif target == "review_changes" and not (state.get("review_note") or "").strip():
            error = "Say what needs to change first."
        else:
            error = None
            status = {"review_approve": "approved", "review_changes": "changes"}.get(target)
            _decide(tenant_id, state, status, activity.get("serviceUrl", ""))
        card = SCREENS[_arrive(state, 43)](state, error)
    elif target == "undo":  # "Undo" on My tasks: put back what was recorded before
        _undo_not_applicable(tenant_id, state)
        card = SCREENS[_arrive(state, 23)](state)
    elif target == "approve":  # "Mark the policy as approved" on screen 34
        _with_defaults(state)
        _save(
            tenant_id,
            state,
            policy_approved={
                **_person(state),
                "at": _now(),
                "approver": policy.APPROVER_NAMES.get(state["approver"], "Board of Directors"),
            },
        )
        card = SCREENS[_arrive(state, 34)](state)
    elif target == "policy_save":  # "Save and update" on screen 37
        _save_policy_section(tenant_id, state, data)
        _track(tenant_id, state, last_policy_edit_at=timezone.now())
        card = SCREENS[_arrive(state, state.get("policy_home") or 34)](state)
    elif target == "reset":  # "Start the tasks again": undo the not-applicable marks
        _clear_not_applicable(tenant_id)
        card = SCREENS[_arrive(state, 23)](state)
    elif target == "soon":  # a button for a feature that isn't built yet
        state["notice"] = COMING_SOON_NOTE.format(feature=str(data.get("feature", "This"))[:60])
        screen = data.get("screen")
        card = SCREENS[_arrive(state, screen if screen in SOON_SCREENS else 14)](state)
    else:
        target = int(target) if str(target).isdigit() else 1
        target = target if target in SCREENS else 1
        error, source = _validate(state, data)
        if error:
            card = SCREENS[_arrive(state, source)](state, error)
        else:
            if target == 36 and state.get("at") in (8, 34):
                state["policy_home"] = state["at"]  # Save on screen 37 goes back here
            if target == 2 and "email" not in state:
                state["email"], state["email_from"] = _signed_in_email(activity, state)
                state["email_filled"] = state["email"]
            came_from = state.get("at")
            _arrive(state, target)
            _track_progress(tenant_id, state, came_from, target, _source_screen(data))
            if target == 5:
                _save(
                    tenant_id,
                    state,
                    signup={**{k: state.get(k) for k in SIGNUP_FIELDS}, "platform": "teams"},
                    accepted={**_person(state), "at": _now()},
                )
            if target == 8:
                _save_policy(tenant_id, state)
            source = _source_screen(data)
            if target == 19 and source != 19 and not data.get("edit"):
                _new_system(state)  # a "Register AI system" button: a new form
            if target == 20 and source == 19:
                _save_system(tenant_id, state, activity.get("serviceUrl", ""))
            if target == 21 and source != 21:  # a "Record evidence" button: a fresh form
                if not data.get("control"):
                    state.pop("ev_control", None)
                _start_evidence(state)
            if target == 22 and source == 21:
                _save_evidence(tenant_id, state)
            if target == 34 and source == 38:
                _save(tenant_id, state, setup={k: state.get(k) for k in SETUP_FIELDS})
            if target == 36 and source != 36:
                state.pop("section", None)
            if target == 39 and source != 39:  # "Add or change people": a fresh form
                state.update(people=[], role="compliance", notify=True)
            if target == 40 and source == 39:
                _save_people(tenant_id, state, activity.get("serviceUrl", ""))
            if target == 25:  # region reports (screen 33) open the report for one region
                region = data.get("region")
                if region in REGION_NAMES and regulations.laws_for([region]):
                    state["report_region"] = region
                else:
                    state.pop("report_region", None)
            if target == 31:
                state.pop("report_region", None)
            if target in (13, 14):  # back from a form opened to change something
                state.pop("review", None)
            if target == 14 and source == 13:  # "Finish setup"
                _save_team_setup(tenant_id, state)
                _track(tenant_id, state, 14, first=("setup_finished_at",), completed=True)
                _in_background(
                    _post_welcome_cards, activity.get("serviceUrl", ""), tenant_id, _portable(state)
                )
            if target == 14 and source == 14:  # "Save checklist"
                _save_checklist(tenant_id, state, data)
            card = SCREENS[target](state)
    card = _with_back(card, state)
    return {"statusCode": 200, "type": "application/vnd.microsoft.card.adaptive", "value": card}


def _undo_not_applicable(tenant_id, state):
    undo = state.pop("undo", None)
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not (undo and workspace):
        return
    key = (undo["control"], undo["system"])
    kept = [
        r
        for r in _saved({"tenant": tenant_id}).get("evidence", [])
        if (r.get("control"), r.get("system", "")) != key
    ]
    if undo.get("before"):
        kept.append(undo["before"])
    _save(tenant_id, state, evidence=kept)
    _track(tenant_id, state, evidence_count=len(kept))
    state["notice"] = f"↩️ {undo['name']} is back in your tasks."


def _clear_not_applicable(tenant_id):
    records = _saved({"tenant": tenant_id}).get("evidence")
    if records:
        _save(tenant_id, JOB, evidence=[r for r in records if r.get("status") != "na"])


def _save_team_setup(tenant_id, state):
    _with_defaults(state)
    _with_team_defaults(state)
    members = _team_members(state)
    _save(
        tenant_id,
        state,
        setup={k: state.get(k) for k in SETUP_FIELDS},
        team_setup={
            **{
                key: [{"aad": uid, "name": members.get(uid, "")} for uid in state[key]]
                for key, *_ in PEOPLE_GROUPS
            },
            "admins": [_person(state)],
            **{k: state[k] for k in ("default_role", "reminders", "digest", "privacy", "welcome")},
            "finished_by": _person(state),
            "finished_at": _now(),
        },
    )


# What screen 4 asks the organisation to accept.
CONSENTED = [
    "Send you messages and notifications as a bot",
    "Create the ISO42001 Dashboard channel in the team you add it to",
    "Read the names of people you pick in forms",
    "Read the basic profile of the team",
]
# The screen 6 answers, saved as soon as Next is pressed.
ORGANISATION_FIELDS = ("org", "sector", "sector_other", "size", "hq", "regions")


def _is_email(value):
    try:
        validate_email(value)
    except ValidationError:
        return False
    return True


def _email_source(state):
    if not state.get("email"):
        return ""
    if state["email"] == state.get("email_filled") and state.get("email_from"):
        return state["email_from"]
    return "typed"


def _signup(tenant_id):
    """The organisation's TeamsSignup; a new one starts from what onboarding saved before."""
    signup = TeamsSignup.objects.filter(tenant_id=tenant_id).first()
    if signup:
        return signup
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    saved = workspace.onboarding if workspace else {}
    started = saved.get("signup") or {}
    signup = TeamsSignup(
        tenant_id=tenant_id,
        regions=started.get("regions") or [],
        email=started.get("email") or "",
        plan=started.get("plan") or "",
        org=started.get("org") or "",
    )
    for step, key, field, at in (
        (5, "accepted", "consent_accepted_at", "at"),
        (8, "policy_created", "policy_created_at", "at"),
        (10, "pro_trial", "trial_started_at", "started_at"),
        (14, "team_setup", "setup_finished_at", "finished_at"),
    ):
        if (saved.get(key) or {}).get(at):
            setattr(signup, field, parse_datetime(saved[key][at]))
            signup.step = step
    if saved.get("welcome_posted_at"):
        signup.welcome_posted_at = parse_datetime(saved["welcome_posted_at"])
        signup.step = 15
    signup.completed = bool(signup.setup_finished_at)
    return signup


def _track(tenant_id, state, step=None, first=(), **fields):
    """
    Record this organisation's progress on its TeamsSignup: `fields` as given, the
    `first` timestamps only the first time, and the step (it never goes back).
    """
    if not tenant_id:
        return
    for _attempt in range(2):  # two first presses at once: the second updates the first
        signup = _signup(tenant_id)
        for key, value in fields.items():
            setattr(signup, key, value)
        for key in first:
            if getattr(signup, key) is None:
                setattr(signup, key, timezone.now())
        if step:
            signup.step = max(signup.step, step)
        signup.updated_by = _person(state)
        try:
            signup.save()
            return
        except IntegrityError:
            continue


def _track_progress(tenant_id, state, came_from, target, source):
    """Save what the button just pressed (and validated) moves on from."""
    if source == 2:
        _track(
            tenant_id,
            state,
            2,
            first=("terms_accepted_at",),
            regions=list(state.get("regions") or []),
            email=state.get("email", ""),
            email_source=_email_source(state),
        )
    elif source == 3:
        _track(
            tenant_id,
            state,
            3,
            first=("privacy_accepted_at",),
            plan=state.get("plan") or "free",
            org=state.get("org", ""),
        )
    elif target == 5 and came_from == 4:
        _track(
            tenant_id,
            state,
            4,
            consent_accepted_at=timezone.now(),
            consented_permissions=list(CONSENTED),
        )
    elif target == 6 and came_from == 5:
        _track(tenant_id, state, 5, first=("installed_at",), choice="start")
    elif source == 6:
        _save_organisation(tenant_id, state)
        _track(tenant_id, state, 6, setup_saved_at=timezone.now())
    elif target == 8 and source == 7:
        _track(
            tenant_id,
            state,
            8,
            first=("policy_ready_at",),
            policy_created_at=timezone.now(),
        )
    elif target == 9:
        _track(tenant_id, state, compare_viewed_at=timezone.now())
    elif target == 25:
        _track(tenant_id, state, report_viewed_at=timezone.now())
    elif target == 26:
        _track(tenant_id, state, iso_viewed_at=timezone.now())
    elif source == 28:
        _track(tenant_id, state, library_searched_at=timezone.now())
    if source == 11:
        _save_team_part(tenant_id, state, PEOPLE_FIELDS)
        _track(tenant_id, state, 11, people_saved_at=timezone.now())
    elif source == 12:
        _save_team_part(tenant_id, state, ALERT_FIELDS)
        _track(tenant_id, state, 12, alerts_saved_at=timezone.now())


PEOPLE_FIELDS = ("default_role",)
ALERT_FIELDS = ("reminders", "digest", "privacy", "welcome")


def _save_team_part(tenant_id, state, fields):
    """Screens 11 and 12 go into the saved team setup as soon as they are left."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not workspace:
        return
    team = {**(_saved({"tenant": tenant_id}).get("team_setup") or {})}
    if fields is PEOPLE_FIELDS:
        members = _team_members(state)
        for key, *_ in PEOPLE_GROUPS:
            team[key] = [{"aad": uid, "name": members.get(uid, "")} for uid in state.get(key, [])]
        team.setdefault("admins", [_person(state)])
    team.update({key: state.get(key) for key in fields})
    _save(tenant_id, state, team_setup=team)


def _save_checklist(tenant_id, state, data):
    """Screen 14: the starter checklist ticks, and how many items are done."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not workspace:
        return
    ticks = {**(workspace.onboarding.get("checklist") or {})}
    for _, code, _ in _starter_items(state):
        key = f"chk_{code}"
        if key in data:
            done = data[key] == "true"
            if (ticks.get(code) or {}).get("done") != done:
                ticks[code] = {"done": done, "by": _person(state), "at": _now()}
    _save(tenant_id, state, checklist=ticks)
    evidence = _evidence(state)
    flags = {code: tick["done"] for code, tick in ticks.items()}
    count = sum(_item_done(code, evidence, flags) for _, code, _ in _starter_items(state))
    _track(tenant_id, state, checklist_done=count, checklist_saved_at=timezone.now())
    state["notice"] = f"✅ Checklist saved · {count} of {len(_starter_items(state))} done"


def _save_organisation(tenant_id, state):
    """Screen 6's answers go straight into the saved setup."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not workspace:
        return
    setup = {**(workspace.onboarding.get("setup") or {})}
    setup.update({key: state.get(key) for key in ORGANISATION_FIELDS})
    _save(tenant_id, state, setup=setup)


def _save_policy(tenant_id, state, defaults=False):
    _save(
        tenant_id,
        state,
        setup={k: state.get(k) for k in SETUP_FIELDS},
        policy_created={**_person(state), "at": _now(), "used_defaults": defaults},
    )
