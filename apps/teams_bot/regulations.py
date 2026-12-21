"""
Regulation library content shown in Teams (region briefing, library, law detail,
deadlines) and the AI system assessment (system assessment, next best actions, tasks,
reports). The laws come from the iso42001ready design screens (see laws.py); each
obligation is closed by the control its ISO/IEC 42001 mapping points to. Replace
with the iso42001ready engine's data when it is wired in.
"""

from .laws import LAWS

STATUS = {
    "in-force": ("✅", "In force"),
    "phasing-in": ("⏳", "Phasing in"),
    "draft": ("📝", "Draft"),
    "proposed": ("💡", "Proposed"),
    "voluntary": ("🤝", "Voluntary"),
}

REGULATIONS = LAWS
BY_CODE = {law["code"]: law for law in REGULATIONS}

# First steps for every organisation, whatever its regions (starter checklist, control
# panel), each with the organisation-wide control that finishing it counts towards.
FIRST_STEPS_EVERYWHERE = [
    ("Approve your AI policy", "GOV-02"),
    ("Name an accountable owner for AI", "GOV-01"),
    ("Register every AI system you build, buy or use", "INV-01"),
    ("Train staff on safe and lawful AI use", "GOV-03"),
]
# First steps per region (region briefing, control panel, starter checklist).
FIRST_STEPS = {
    "cn": [
        ("Check algorithm filing requirements", "REG-01"),
        ("Label AI-generated content", "TRN-02"),
        ("Run security assessments for public generative AI", "TST-02"),
    ],
}


# ISO/IEC 42001: every system is assessed against the management-system clauses and
# the Annex A control areas.
ISO_42001 = [
    ("Cl. 4", "Context of the organisation"),
    ("Cl. 5", "Leadership"),
    ("Cl. 6", "Planning"),
    ("Cl. 7", "Support"),
    ("Cl. 8", "Operation"),
    ("Cl. 9", "Performance evaluation"),
    ("Cl. 10", "Improvement"),
    ("A.2", "Policies related to AI"),
    ("A.3", "Internal organisation"),
    ("A.4", "Resources for AI systems"),
    ("A.5", "Assessing impacts of AI systems"),
    ("A.6", "AI system life cycle"),
    ("A.7", "Data for AI systems"),
    ("A.8", "Information for interested parties"),
    ("A.9", "Use of AI systems"),
    ("A.10", "Third-party and customer relationships"),
]
ISO_NAME = "ISO/IEC 42001"

# Controls evidence is recorded against (screen 21): code, icon, name.
CONTROLS = [
    ("GOV-01", "🏛️", "AI governance structure & accountable owner"),
    ("GOV-02", "📜", "AI policy & acceptable-use standard"),
    ("GOV-03", "🎓", "AI literacy & staff training"),
    ("INV-01", "🗂️", "AI system inventory"),
    ("RSK-01", "🚦", "Risk classification"),
    ("RSK-02", "⛔", "Prohibited-practice screening"),
    ("RSK-03", "🛡️", "Risk management system"),
    ("IMP-01", "⚖️", "Algorithmic / fundamental-rights impact assessment"),
    ("DAT-01", "🧬", "Data governance & quality"),
    ("DAT-02", "🔒", "Privacy & personal-data compliance"),
    ("FAIR-01", "🎯", "Bias & fairness testing"),
    ("TST-01", "🧪", "Pre-deployment testing & safety report"),
    ("TST-02", "🔐", "Cybersecurity & robustness"),
    ("DOC-01", "📘", "Technical documentation"),
    ("DOC-02", "🧾", "Logging & record-keeping"),
    ("TRN-01", "📢", "Transparency notice to users"),
    ("TRN-02", "🏷️", "AI-generated content labelling"),
    ("TRN-03", "🌐", "Public disclosure / transparency report"),
    ("HUM-01", "🧑‍⚖️", "Human oversight & intervention"),
    ("HUM-02", "🙋", "Contest, appeal & opt-out rights"),
    ("MON-01", "📈", "Post-deployment monitoring"),
    ("INC-01", "🚨", "Incident management & regulator reporting"),
    ("REG-01", "🗳️", "Regulatory registration / filing"),
    ("REG-02", "🏅", "Conformity assessment / third-party audit / certification"),
    ("VEN-01", "🤝", "Third-party & vendor AI management"),
    ("MS-01", "🧭", "AI management system scope & context"),
    ("MS-02", "🎯", "AI objectives & change planning"),
    ("MS-03", "🔍", "Internal audit of the AI management system"),
    ("MS-04", "♻️", "Management review & corrective action"),
]
CONTROL = {code: (icon, name) for code, icon, name in CONTROLS}

# Controls put in place once for the whole organisation; the rest are per AI system.
ORGANISATION_CONTROLS = {
    "GOV-01",
    "GOV-02",
    "GOV-03",
    "INV-01",
    "INC-01",
    "REG-01",
    "VEN-01",
    "MS-01",
    "MS-02",
    "MS-03",
    "MS-04",
}
# Every control with its scope, in catalogue order (tasks rank them by obligations closed).
ACTIONS = [
    (code, "organisation" if code in ORGANISATION_CONTROLS else "system") for code, *_ in CONTROLS
]

# The control that closes an obligation, by the obligation's ISO/IEC 42001 mapping.
ISO_TO_CONTROL = {
    "5.1, 5.3, 7.1": "GOV-01",
    "5.2, A.2.2, A.2.3": "GOV-02",
    "7.2, 7.3, A.4.6": "GOV-03",
    "4.3, A.4.2, A.4.4": "INV-01",
    "6.1.2, 8.2": "RSK-01",
    "6.1.2, A.9.4": "RSK-02",
    "6.1.3, 8.1, 8.3": "RSK-03",
    "6.1.4, 8.4, A.5.2": "IMP-01",
    "A.4.3, A.7.2, A.7.3": "DAT-01",
    "A.7.3, A.7.5, 6.1.4": "DAT-02",
    "A.7.3, A.7.5": "DAT-02",
    "A.5.4, A.6.2.4, A.7.4": "FAIR-01",
    "A.6.2.4, A.6.2.5, 4.2": "TST-01",
    "A.6.2.4, A.6.2.5, A.6.1.3": "TST-02",
    "7.5, A.6.2.2, A.6.2.3": "DOC-01",
    "A.6.2.8": "DOC-02",
    "7.4, A.8.2, A.8.5": "TRN-01",
    "A.8.2": "TRN-02",
    "A.8.2, 10.2, A.8.4": "TRN-02",
    "A.8.3, A.8.5": "TRN-03",
    "A.8.3, A.8.5, 6.1.3": "TRN-03",
    "A.8.3, A.8.5, A.4.3": "TRN-03",
    "A.6.2.6, A.9.2": "HUM-01",
    "A.6.2.6, A.9.2, 6.1.2": "HUM-01",
    "A.3.3, A.8.5": "HUM-02",
    "A.6.2.6, A.9.2, A.3.3": "HUM-02",
    "9.1, A.6.2.6, 10.2": "MON-01",
    "10.2, A.8.4": "INC-01",
    "4.2, A.6.2.4, A.6.2.5": "REG-01",
}

# Which controls count towards each ISO/IEC 42001 clause and Annex A area (screen 26).
ISO_CONTROLS = {
    "Cl. 4": ["MS-01"],
    "Cl. 5": ["GOV-01", "GOV-02"],
    "Cl. 6": ["RSK-01", "RSK-03", "MS-02", "IMP-01"],
    "Cl. 7": ["GOV-03", "DOC-01", "TRN-01"],
    "Cl. 8": ["RSK-03", "IMP-01", "TST-01"],
    "Cl. 9": ["MON-01", "MS-03", "MS-04"],
    "Cl. 10": ["MS-04", "INC-01"],
    "A.2": ["GOV-02"],
    "A.3": ["GOV-01", "INC-01"],
    "A.4": ["INV-01", "DAT-01", "GOV-03"],
    "A.5": ["IMP-01", "RSK-01"],
    "A.6": ["TST-01", "TST-02", "DOC-01", "DOC-02", "MON-01", "RSK-02"],
    "A.7": ["DAT-01", "DAT-02", "FAIR-01"],
    "A.8": ["TRN-01", "TRN-02", "TRN-03", "HUM-02", "INC-01"],
    "A.9": ["HUM-01", "GOV-02"],
    "A.10": ["VEN-01", "REG-01", "REG-02"],
}
# The ISO/IEC 42001 clauses and areas each control counts towards.
ISO_REFS = {}
for _ref, _codes in ISO_CONTROLS.items():
    for _code in _codes:
        ISO_REFS.setdefault(_code, []).append(_ref)

# Control areas for "Weakest areas" on the compliance report (screen 25), by code prefix.
AREAS = [
    ("Governance", ("GOV-",)),
    ("Inventory & Risk", ("INV-", "RSK-")),
    ("Impact assessment", ("IMP-",)),
    ("Data & Privacy", ("DAT-", "FAIR-")),
    ("Testing & Security", ("TST-",)),
    ("Documentation", ("DOC-",)),
    ("Transparency", ("TRN-",)),
    ("Human oversight", ("HUM-",)),
    ("Monitoring & Incidents", ("MON-", "INC-")),
    ("Registration & Audit", ("REG-",)),
    ("Vendors", ("VEN-",)),
    ("Management system", ("MS-",)),
]

# Risk tiers, highest first. Laws with a high-risk tier for consequential decisions
# (hiring, credit, housing...) put such systems in it; systems that talk to people or
# generate content are limited risk.
TIERS = ["⛔ Possibly prohibited", "High risk", "Limited risk", "Minimal risk"]
HIGH_RISK_LAWS = {"eu-ai-act", "us-co-ai-act", "sa-rai-policy"}
LIMITED_RISK_TRAITS = {"chats", "generates", "deepfakes", "emotion", "companion"}


def _covers(law_region, region):
    """A region covers its own laws, its states' laws (US) and its country's laws."""
    return (
        law_region == region
        or law_region.startswith(f"{region}-")
        or region.startswith(f"{law_region}-")
    )


def laws_for(regions):
    """The library's laws for these region codes, in library order."""
    return [law for law in REGULATIONS if any(_covers(law["region"], r) for r in regions)]


def obligations_for(law, traits):
    """The law's obligations that apply to a system with these traits."""
    return [
        obligation
        for obligation in law["obligations"]
        if len(obligation) < 4 or set(obligation[3]) & set(traits)
    ]


def closes(code, laws, traits):
    """{law code or "iso": obligations the control closes} for a system with these traits."""
    result = {}
    for law in laws:
        count = sum(
            ISO_TO_CONTROL.get(obligation[2]) == code for obligation in obligations_for(law, traits)
        )
        if count:
            result[law["code"]] = count
    if ISO_REFS.get(code):
        result["iso"] = len(ISO_REFS[code])
    return result


def tier(law, decisions, traits):
    if decisions and law["code"] in HIGH_RISK_LAWS:
        return "High risk"
    if set(traits) & LIMITED_RISK_TRAITS:
        return "Limited risk"
    return "Minimal risk"
