"""
gaic.now onboarding in Microsoft Teams: eight Adaptive Cards shown one after
another in GAIC Dashboard, following the design screens in
files/ms-teams-screens (1 permissions, 2 regions and plan, 3 sign-up,
4 consent, 5 installed, 6 setup: organisation, 7 setup: policy, 8 policy
written / Pro).

The bot posts card 1. Each button is an Action.Execute (Universal Actions):
Teams sends an `adaptiveCard/action` invoke and replaces the card with the one
we return, so the wizard runs inside a single message. Answers so far travel
in the action data ("s"). They are saved on the organization's TeamsWorkspace
(`onboarding`) when the user accepts on card 4 (sign-up), creates the policy on
card 7 (or presses "Use defaults" on card 5) and asks for the Pro trial.

Writing the actual policy document from these answers is not built yet; the
answers are stored so it can.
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


def _regions_input(state):
    return {
        "type": "Input.ChoiceSet",
        "id": "regions",
        "isMultiSelect": True,
        "style": "compact",
        "placeholder": "Pick one or more regions",
        "value": ",".join(state.get("regions", [])),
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
        else "Pro trial"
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
            # The chat app is Microsoft Teams here, and the regions come from screen 2.
            _label("Pick a plan", 1),
            _plan_input(state, detailed=True),
            _label("Organisation name", 2),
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
    body.append(_error(error))
    return _card(
        body,
        [
            _go("🚀 Start", 6, state, primary=True, keep_inputs=False),
            _go("⏩ Use defaults", "defaults", state, keep_inputs=False),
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
PRO_FEATURES = [
    (
        "🤖",
        "AI Use Case Register (Annex A), filled for you.",
        "Owners register a system with one short form; gaic.now keeps the register live.",
    ),
    (
        "⚖️",
        "Automatic risk tiers (Section 7).",
        "Every system is classified against each law in your regions, with the reasons shown.",
    ),
    (
        "✅",
        "Approvals that follow your RACI (Section 6).",
        "High-risk systems go to your compliance team to approve or send back.",
    ),
    (
        "🧾",
        "Evidence and tasks (Section 8).",
        "Each owner gets the controls to put in place, ranked by how many legal duties they close.",
    ),
    (
        "🔔",
        "Regulatory watch (Section 12).",
        "Deadline alerts and a weekly digest when the laws in your regions change.",
    ),
    (
        "📊",
        "Board-ready reports (Section 6).",
        "A compliance report on demand, by law, region and system, for your "
        "twice-yearly AI risk report.",
    ),
    (
        "🏅",
        "ISO/IEC 42001 readiness (Section 13).",
        "A live readiness score and Statement of Applicability towards certification.",
    ),
    ("🌍", "Multi-region operation.", "A lead, an alerts channel and a report for each region."),
]


def _with_defaults(state):
    """Fill every setup answer the user hasn't given yet."""
    for key, value in SETUP_DEFAULTS.items():
        state.setdefault(key, list(value) if isinstance(value, list) else value)
    regions = state.get("regions") or ["global"]
    state["regions"] = regions
    state.setdefault("hq", regions[0])
    state.setdefault("laws", list(regions))
    return state


def _form_title(text):
    return _text(f"**gaic.now** setup · {text}", size="Small", isSubtle=True, weight="Bolder")


def _choice(input_id, choices, value, multi=False, style="compact", placeholder=None):
    choice_set = {
        "type": "Input.ChoiceSet",
        "id": input_id,
        "style": style,
        "value": ",".join(value) if multi else value,
        "choices": [{"title": title, "value": val} for val, title in choices],
    }
    if multi:
        choice_set["isMultiSelect"] = True
    if placeholder:
        choice_set["placeholder"] = placeholder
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


def organisation_card(state, error=None):
    """Screen 6: setup 1 of 2, about the organisation."""
    _with_defaults(state)
    region_choices = [(code, label) for code, label in REGION_FLAGS.items()]
    return _card(
        [
            _form_title("1 of 2"),
            _text(
                "🏢 Tell gaic.now about your organisation. Everything is pre-filled; "
                "change what is wrong.",
                spacing="Small",
            ),
            _label("🏢 Organisation name"),
            _field("org", state.get("org", ""), placeholder="Your organisation", max_length=60),
            _label("🏭 Sector"),
            _choice("sector", SECTORS, state["sector"]),
            _label("👥 Size"),
            _choice("size", SIZES, state["size"]),
            _label("📍 Headquarters"),
            _choice("hq", region_choices, state["hq"]),
            _label("🌍 Where do you build, sell or use AI?"),
            _choice(
                "regions",
                region_choices,
                state["regions"],
                multi=True,
                placeholder="Pick one or more regions",
            ),
            _error(error),
        ],
        [_go("Next ➡️", 7, state, primary=True)],
    )


def policy_card(state, error=None):
    """Screen 7: setup 2 of 2, what the AI policy covers."""
    _with_defaults(state)
    where = ", ".join(REGION_FLAGS[r] for r in state["regions"] if r in REGION_FLAGS)
    laws = [
        (code, f"{short} · {name} AI rules")
        for code, short, _, name in REGIONS
        if code in state["regions"]
    ]
    return _card(
        [
            _form_title("2 of 2"),
            _text(
                f"📚 Pick what your AI policy covers in {where}, then check the policy details "
                "below. Everything is pre-filled; press **Create my policy** when it looks right.",
                spacing="Small",
            ),
            _label("⚖️ Regional laws and regulations"),
            _choice("laws", laws, state["laws"], multi=True, style="expanded"),
            _label("🧭 Standards and frameworks"),
            _choice("standards", STANDARDS, state["standards"], multi=True, style="expanded"),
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
        [_go("Create my policy 📜", 8, state, primary=True)],
    )


def policy_written_card(state, error=None):
    """Screen 8: the policy is written; what Pro adds."""
    org = state.get("org") or "your organisation"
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
                {"type": "Column", "width": "auto", "items": [_text("⭐", size="ExtraLarge")]},
                {
                    "type": "Column",
                    "width": "stretch",
                    "verticalContentAlignment": "Center",
                    "items": [_title("Your policy is written. Pro makes it happen.")],
                },
            ],
        },
        _text(
            f"Your new policy asks {org} to register every AI system, classify its risk, get "
            "approvals, keep evidence and report to leadership. gaic.now Pro does all of that "
            "for you, right here in chat.",
            spacing="Medium",
        ),
        _text("What Pro adds", weight="Bolder", spacing="Medium"),
    ]
    for number, (icon, title, detail) in enumerate(PRO_FEATURES, start=1):
        body.append(
            {
                "type": "ColumnSet",
                "spacing": "Small",
                "columns": [
                    {
                        "type": "Column",
                        "width": "auto",
                        "items": [_text(f"**{number}**", color="Accent")],
                    },
                    {
                        "type": "Column",
                        "width": "stretch",
                        "items": [_text(f"{icon} **{title}** {detail}")],
                    },
                ],
            }
        )
    body += [
        {
            "type": "Container",
            "style": "accent",
            "spacing": "Medium",
            "items": [
                _text(
                    "No card details needed for the trial. Your policy and answers carry over.",
                    size="Small",
                )
            ],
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
    if state.get("trial"):
        body.append(
            _text(
                "✅ Your 14-day Pro trial request is in. We'll set it up for "
                f"{org} and let you know here.",
                color="Good",
                spacing="Medium",
            )
        )
    body.append(_error(error))
    actions = [
        {"type": "Action.OpenUrl", "title": "⭐ Compare plans", "url": settings.FRONTEND_URL},
    ]
    if not state.get("trial"):
        actions.insert(0, _go("🚀 Start 14-day Pro trial", "trial", state, primary=True))
    return _card(body, actions)


SCREENS = {
    1: permissions_card,
    2: regions_plan_card,
    3: signup_card,
    4: consent_card,
    5: installed_card,
    6: organisation_card,
    7: policy_card,
    8: policy_written_card,
}


def first_card():
    return permissions_card({})


# --- button presses ---------------------------------------------------------------------


# Multi-select inputs and the values each may hold; anything else is dropped.
MULTI_INPUTS = {
    "regions": set(REGION_NAMES),
    "laws": set(REGION_NAMES),
    "standards": {value for value, _ in STANDARDS},
    "tools": {value for value, _ in AI_TOOLS},
}
# Single-choice inputs and their allowed values.
CHOICE_INPUTS = {
    "plan": {"free", "pro"},
    "sector": {value for value, _ in SECTORS},
    "size": {value for value, _ in SIZES},
    "hq": set(REGION_NAMES),
    "approver": {value for value, _ in APPROVERS},
    "iso_months": set(ISO_MONTHS),
}
TEXT_INPUTS = {
    "email": 200,
    "org": 60,
    "owner": 200,
    "report_to": 200,
    "chair": 200,
    "effective": 200,
    "entities": 2000,
    "other_tools": 500,
}
# Saved on the workspace: what each part of onboarding produced.
SIGNUP_FIELDS = ("regions", "plan", "email", "org")
SETUP_FIELDS = ("org", "sector", "size", "hq", "regions", *SETUP_DEFAULTS, "laws")


def _merge_inputs(state, data):
    """Apply the inputs submitted with this button press to the answers so far."""
    for key, value in data.items():
        if key in MULTI_INPUTS:
            state[key] = [v for v in str(value).split(",") if v in MULTI_INPUTS[key]]
        elif key in CHOICE_INPUTS:
            if value in CHOICE_INPUTS[key]:
                state[key] = value
        elif key in TEXT_INPUTS:
            state[key] = str(value).strip()[: TEXT_INPUTS[key]]
        elif key == "agree":
            state[key] = value == "true"
    if "regions" in data:
        # Laws follow the regions: drop laws for regions no longer picked.
        state["laws"] = [r for r in state.get("laws", state["regions"]) if r in state["regions"]]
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
    if target == 7 and "org" in data:  # leaving screen 6
        if not state.get("org"):
            return "Enter your organisation name."
        if not state.get("regions"):
            return "Pick at least one region."
    if target == 8 and "owner" in data:  # leaving screen 7
        if not state.get("laws") and not state.get("standards"):
            return "Pick at least one law or standard for your policy."
        if not state.get("owner"):
            return "Enter the policy owner."
    return None


def _save(tenant_id, state, **extra):
    """Merge this part of onboarding into what the workspace has saved."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if not workspace:
        logger.warning("Onboarding answers for unknown tenant %s", tenant_id)
        return
    workspace.onboarding = {**workspace.onboarding, **extra}
    workspace.save(update_fields=["onboarding", "updated_at"])


def _now():
    return timezone.now().isoformat()


def _person(state):
    return {"name": state.get("name", ""), "aad": state.get("aad", "")}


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
    elif target == "defaults":  # "Use defaults" on screen 5: skip the setup forms
        _with_defaults(state)
        _save_policy(tenant_id, state, defaults=True)
        card = policy_written_card(state)
    elif target == "trial":
        state["trial"] = True
        _save(tenant_id, state, pro_trial={**_person(state), "requested_at": _now()})
        card = policy_written_card(state)
    else:
        target = int(target) if str(target).isdigit() else 1
        target = target if target in SCREENS else 1
        error = _validate(target, state, data)
        if error:
            card = SCREENS[target - 1](state, error)
        else:
            if target == 5:
                _save(
                    tenant_id,
                    state,
                    signup={**{k: state.get(k) for k in SIGNUP_FIELDS}, "platform": "teams"},
                    accepted={**_person(state), "at": _now()},
                )
            if target == 8:
                _save_policy(tenant_id, state)
            card = SCREENS[target](state)
    return {"statusCode": 200, "type": "application/vnd.microsoft.card.adaptive", "value": card}


def _save_policy(tenant_id, state, defaults=False):
    _save(
        tenant_id,
        state,
        setup={k: state.get(k) for k in SETUP_FIELDS},
        policy_created={**_person(state), "at": _now(), "used_defaults": defaults},
    )
