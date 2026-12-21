"""
The organisation's AI governance policy: the template (policy_template.py) filled with
its details, plus the parts built from its data (scope, business-specific requirements
and the three annexes), with any sections it has edited in Teams (screen 37).
"""

import re

from . import regulations
from .policy_template import SECTIONS

APPROVER_NAMES = {
    "board": "Board of Directors",
    "leadership": "Senior leadership team",
    "owners": "Owners or partners",
}
SECTOR_NAMES = {
    "financial": "financial services",
    "healthcare": "healthcare and life sciences",
    "public": "public sector",
    "manufacturing": "manufacturing and industrials",
    "technology": "technology",
    "retail": "retail and consumer",
    "energy": "energy and utilities",
    "telecoms": "telecoms and media",
    "education": "education",
    "other": "other",
}
TOOL_NAMES = {
    "m365-copilot": "Microsoft 365 Copilot",
    "chatgpt": "ChatGPT Enterprise / Team",
    "claude": "Claude for Work (Team / Enterprise)",
    "gemini": "Gemini for Google Workspace",
    "github-copilot": "GitHub Copilot Business / Enterprise",
}
COUNTRY_NAMES = {
    "sa": "Saudi Arabia",
    "ae": "United Arab Emirates",
    "eu": "European Union",
    "uk": "United Kingdom",
    "us": "United States",
    "ca": "Canada",
    "br": "Brazil",
    "cn": "China",
    "sg": "Singapore",
    "in": "India",
    "jp": "Japan",
    "kr": "South Korea",
    "global": "Global",
}
# The main personal-data law in each region: (short name, how the policy names it).
PRIVACY_LAWS = {
    "cn": ("PIPL", "the Personal Information Protection Law (PIPL)"),
    "eu": ("GDPR", "the General Data Protection Regulation (GDPR)"),
    "uk": ("UK GDPR", "UK GDPR and the Data Protection Act 2018"),
    "us": ("US privacy laws", "US federal and state privacy laws"),
    "ca": ("PIPEDA", "PIPEDA and provincial privacy laws"),
    "br": ("LGPD", "Brazil's General Data Protection Law (LGPD)"),
    "sg": ("PDPA", "Singapore's Personal Data Protection Act (PDPA)"),
    "in": ("DPDP Act", "India's Digital Personal Data Protection Act 2023"),
    "sa": ("PDPL", "Saudi Arabia's Personal Data Protection Law (PDPL)"),
    "ae": ("PDPL", "the UAE Personal Data Protection Law"),
    "jp": ("APPI", "Japan's Act on the Protection of Personal Information (APPI)"),
    "kr": ("PIPA", "Korea's Personal Information Protection Act (PIPA)"),
}
STANDARDS_ROW = [
    "ISO/IEC 42001, ISO/IEC 23894, ISO/IEC 27001",
    "Whole organisation (good practice)",
]
TIER_SHORT = {"High risk": "High", "Limited risk": "Limited", "Minimal risk": "Low"}

SECTION_IDS = [section["id"] for section in SECTIONS]


def policy_id(org):
    initials = "".join(word[0] for word in re.findall(r"[A-Za-z]+", org)[:2]).upper() or "AI"
    return f"{initials}-GRP-POL-AI-001"


def _join(names):
    names = [n for n in names if n]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _values(details):
    org = details.get("org") or "Your organisation"
    regions = [r for r in details.get("regions") or [] if r in COUNTRY_NAMES] or ["global"]
    privacy = [PRIVACY_LAWS[r] for r in regions if r in PRIVACY_LAWS] or [
        ("data protection law", "the data protection laws that apply to it")
    ]
    return {
        "{policy_id}": policy_id(org),
        "{org}": org,
        "{approver}": APPROVER_NAMES.get(details.get("approver"), "Board of Directors"),
        "{owner}": details.get("owner") or "Head of Legal & Compliance",
        "{report_to}": details.get("report_to") or "Audit & Risk Committee",
        "{chair}": details.get("chair") or "Chief Executive Officer",
        "{iso_months}": details.get("iso_months") or "24",
        "{regions}": _join([COUNTRY_NAMES[r] for r in regions]),
        "{privacy_law}": _join([short for short, _ in privacy]),
        "{privacy_laws}": _join([long for _, long in privacy]),
    }


def _fill(value, values):
    if isinstance(value, str):
        for key, text in values.items():
            value = value.replace(key, text)
        return value
    if isinstance(value, (list, tuple)):
        return type(value)(_fill(item, values) for item in value)
    if isinstance(value, dict):
        return {key: _fill(item, values) for key, item in value.items()}
    return value


def _entities(details):
    """(name, country, business) for each line of the subsidiaries answer."""
    rows = []
    for line in (details.get("entities") or "").splitlines():
        parts = [part.strip() for part in line.split(",", 2)]
        if parts[0]:
            rows.append((parts + ["", ""])[:3])
    return rows


def _regimes(region):
    names = [law["name"] for law in regulations.laws_for([region])]
    if region in PRIVACY_LAWS:
        names.append(PRIVACY_LAWS[region][0])
    return ", ".join(names) or "–"


def _sector_name(details):
    """The sector in words; for "Other", what the organisation typed."""
    if details.get("sector") == "other" and details.get("sector_other"):
        return details["sector_other"]
    return SECTOR_NAMES.get(details.get("sector"), "")


def _scope_rows(details, values):
    hq = details.get("hq") or (details.get("regions") or ["global"])[0]
    rows = [
        [
            values["{org}"],
            COUNTRY_NAMES.get(hq, ""),
            _sector_name(details).capitalize(),
            _regimes(hq),
        ]
    ]
    by_name = {name.lower(): code for code, name in COUNTRY_NAMES.items()}
    for name, country, business in _entities(details):
        rows.append([name, country, business, _regimes(by_name.get(country.lower(), ""))])
    return rows


def _requirement_rows(details, template_rows):
    """Core business, then each region, then group functions."""
    core, china, functions = template_rows
    sector = _sector_name(details) or "other"
    if details.get("sector") != "technology":
        core = [
            f"Core business ({sector})",
            "AI in products, operations, customer service and analytics",
            "Errors, bias or data leakage in core processes; harm to customers",
            "AI in core processes follows this lifecycle; customer data is never used to "
            "train models without consent",
        ]
    rows = [core]
    for region in details.get("regions") or []:
        laws = regulations.laws_for([region])
        if region == "cn":
            rows.append(china)
        elif laws:
            name = COUNTRY_NAMES.get(region, region)
            rows.append(
                [
                    f"{name} ({region.upper()})",
                    f"AI built, bought or used in {name}, or affecting people there",
                    f"Duties under {_join([law['name'] for law in laws])}",
                    "Meet the obligations listed for these laws in the iso42001ready regulation "
                    "library, and record evidence for each",
                ]
            )
    return [*rows, functions]


def _watch(details):
    """The regulatory-watch paragraph: draft or phasing-in laws in the regions."""
    moving = [
        law["name"]
        for law in regulations.laws_for(details.get("regions") or [])
        if law["status"] in ("draft", "phasing-in", "proposed")
    ]
    if not moving:
        return None
    return (
        f"**Regulatory watch.** {_join(moving)} {'is' if len(moving) == 1 else 'are'} still "
        "being finalised or phased in. iso42001ready tracks these changes and the policy owner "
        "updates this policy within 90 days of a material change."
    )


def _register_rows(details, systems, values):
    rows = []
    for number, system in enumerate(systems, 1):
        traits = set(system.get("traits") or [])
        laws = regulations.laws_for(system.get("regions") or [])
        tiers = [regulations.tier(law, system.get("decisions"), traits) for law in laws]
        highest = min(tiers, key=regulations.TIERS.index) if tiers else "Minimal risk"
        region = ((system.get("regions") or ["xx"])[0].split("-")[0]).upper()
        rows.append(
            [
                f"AI-{region}-{number:03d}",
                values["{org}"],
                system.get("name") or "AI system",
                system.get("owner_name") or "Named in iso42001ready",
                "Recorded in iso42001ready",
                "Restricted (personal data)" if "personal_data" in traits else "Internal",
                TIER_SHORT.get(highest, highest),
                "Business AI Lead",
                "Annually",
                "Registered",
            ]
        )
    return rows


def _references(details, values, template_rows):
    rows = []
    for region in details.get("regions") or []:
        if region == "cn":
            rows += [[ref, values["{org}"]] for ref, _ in template_rows[:2]]
            continue
        rows += [[law["name"], values["{org}"]] for law in regulations.laws_for([region])]
        if region in PRIVACY_LAWS:
            law = PRIVACY_LAWS[region][1]
            rows.append([law[0].upper() + law[1:], values["{org}"]])
    return [*rows, STANDARDS_ROW]


def _built(section, details, systems, values):
    """The section with the parts built from the organisation's data."""
    blocks = list(section["blocks"])
    sid = section["id"]
    if sid == "scope":
        kind, head, _ = blocks[1]
        blocks[1] = (kind, head, _scope_rows(details, values))
    elif sid == "entity-requirements":
        kind, head, rows = blocks[1]
        blocks[1] = (kind, head, _requirement_rows(details, rows))
        watch = _watch(details)
        if watch:
            blocks[2] = ("p", watch)
    elif sid == "annex-a":
        kind, head, _ = blocks[0]
        rows = _register_rows(details, systems, values)
        blocks[0] = (kind, head, rows)
        if not rows:
            blocks[1] = ("p", "No AI systems are registered yet. They appear here as they are.")
    elif sid == "annex-b":
        tools = [TOOL_NAMES[t] for t in details.get("tools") or [] if t in TOOL_NAMES]
        tools += [t.strip() for t in (details.get("other_tools") or "").split(",") if t.strip()]
        if tools:
            blocks = [
                ("p", "These AI tools are approved for use under this policy:"),
                ("ul", tools),
                blocks[1],
            ]
    elif sid == "annex-c":
        kind, head, rows = blocks[0]
        blocks[0] = (kind, head, _references(details, values, rows))
    return {**section, "blocks": blocks}


def build(details, systems=(), edits=None):
    """
    The organisation's policy: [{id, title, iso, blocks, edited}], from its setup answers
    (`details`), registered AI systems and edited sections.
    """
    values = _values(details)
    edits = edits or {}
    sections = []
    for section in SECTIONS:
        filled = _built(_fill(section, values), details, systems, values)
        edit = edits.get(section["id"])
        if edit:
            filled = {**filled, "title": edit["title"], "blocks": _as_blocks(edit["blocks"])}
        sections.append({**filled, "edited": bool(edit)})
    return sections


def _as_blocks(blocks):
    """Blocks saved as JSON (lists) back to tuples."""
    return [tuple(block) for block in blocks]


def number_and_name(section):
    """("1", "Document control") or ("A", "Annex A: AI Use Case Register")."""
    title = section["title"]
    match = re.match(r"(\d+)\. (.*)", title)
    if match:
        return match.group(1), match.group(2)
    match = re.match(r"Annex ([A-Z]) – (.*)", title)
    if match:
        return match.group(1), f"Annex {match.group(1)}: {match.group(2)}"
    return "", title
