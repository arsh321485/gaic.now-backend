"""
Regulation library content shown in Teams (region briefing, library, law detail,
deadlines) and the AI system assessment (system assessment, next best actions).
Taken from the gaic.now design screens (files/ms-teams-screens, 18, 20, 24 and
28-30); only China is in the design so far. Other regions show that their
laws are being added. Replace with the gaic.now engine's data when it is wired in.
"""

STATUS = {
    "in-force": ("✅", "In force"),
    "phasing-in": ("⏳", "Phasing in"),
    "draft": ("📝", "Draft"),
    "proposed": ("💡", "Proposed"),
    "voluntary": ("🤝", "Voluntary"),
}

REGULATIONS = [
    {
        "code": "cn-genai-measures",
        "region": "cn",
        "name": "China AI rules",
        "title": (
            "China generative AI, algorithm recommendation, deep synthesis & "
            "AI content labelling rules"
        ),
        "summary": (
            "A stack of targeted CAC regulations: the Interim Measures for Generative AI "
            "Services (2023) for public-facing GenAI in mainland China; Algorithm "
            "Recommendation (2022) and Deep Synthesis (2023) provisions; and the Measures for "
            "Labelling AI-Generated Synthetic Content with mandatory national standard "
            "GB 45438-2025. Services with public-opinion attributes or social-mobilisation "
            "capability need a security assessment and algorithm filing. PIPL governs personal "
            "data and automated decision-making; the amended Cybersecurity Law adds AI "
            "provisions from 2026."
        ),
        "regulator": "Cyberspace Administration of China (CAC) with MIIT, MPS and others",
        "status": "in-force",
        # Risk tier shown on the system assessment (screen 20).
        "tier": "Limited risk",
        "penalties": (
            "Warnings, rectification orders, service suspension; PIPL fines up to RMB 50m "
            "or 5% of prior-year turnover."
        ),
        "key_dates": [
            ("2022-03-01", "Algorithm Recommendation Provisions"),
            ("2023-01-10", "Deep Synthesis Provisions"),
            ("2023-08-15", "Interim Measures for Generative AI Services"),
            ("2025-09-01", "AI-generated content labelling measures and GB 45438-2025"),
            ("2026-01-01", "Amended Cybersecurity Law (AI governance provisions) effective"),
        ],
        # (reference, obligation, ISO mapping, applies when the system has any of these
        # traits; "provider" means it is built or put on the market by the organisation).
        "obligations": [
            (
                "Algorithm Provisions Art. 24; GenAI Measures Art. 17",
                "Algorithm filing with CAC and security assessment for public-opinion services",
                "ISO 4.2, A.6.2.4, A.6.2.5",
                {"public_opinion"},
            ),
            (
                "GenAI Measures Art. 7-8",
                "Lawful training data, IP respect, data labelling rules and quality",
                "ISO A.4.3, A.7.2, A.7.3",
                {"provider", "gpai"},
            ),
            (
                "Labelling Measures; GB 45438-2025",
                "Explicit and implicit (metadata) labels on AI-generated text, images, "
                "audio, video",
                "ISO A.8.2",
                {"generates", "deepfakes"},
            ),
            (
                "GenAI Measures Art. 4, 14",
                "Content controls, illegal-content handling and reporting",
                "ISO 9.1, A.6.2.6, 10.2",
                {"generates", "public_opinion"},
            ),
            (
                "GenAI Measures Art. 9-10, 15",
                "User agreements, minors protection, complaints mechanism",
                "ISO 7.4, A.8.2, A.8.5",
                {"chats", "children", "companion"},
            ),
            (
                "PIPL Art. 24, 55",
                "Transparent and fair automated decisions; opt-out of personalisation; "
                "personal information impact assessment",
                "ISO A.7.3, A.7.5, 6.1.4",
                {"personal_data", "biometric_id", "emotion"},
            ),
        ],
    },
]

BY_CODE = {law["code"]: law for law in REGULATIONS}

# First steps per region (region briefing, control panel, starter checklist), each with
# the organisation-wide control that finishing it counts towards.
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

# Controls that close obligations, in the order gaic.now suggests them (screens 23, 24):
# code, for one system or the whole organisation, obligations closed by law (a law code
# or "iso").
ACTIONS = [
    ("IMP-01", "system", {"cn-genai-measures": 2, "iso": 2}),
    ("TRN-01", "system", {"cn-genai-measures": 2, "iso": 1}),
    ("GOV-01", "organisation", {"iso": 4}),
    ("DAT-02", "system", {"cn-genai-measures": 1, "iso": 1}),
    ("INV-01", "organisation", {"iso": 3}),
    ("TST-01", "system", {"cn-genai-measures": 1, "iso": 2}),
    ("HUM-01", "system", {"iso": 2}),
    ("TRN-02", "system", {"cn-genai-measures": 1, "iso": 1}),
    ("DAT-01", "system", {"cn-genai-measures": 1, "iso": 2}),
    ("INC-01", "organisation", {"cn-genai-measures": 1, "iso": 2}),
    ("VEN-01", "organisation", {"iso": 2}),
    ("GOV-03", "organisation", {"iso": 1}),
]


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


def laws_for(regions):
    """The library's laws for these region codes, in region order."""
    return [law for region in regions for law in REGULATIONS if law["region"] == region]


def obligations_for(law, traits):
    """The law's obligations that apply to a system with these traits."""
    return [obligation for obligation in law["obligations"] if obligation[3] & set(traits)]
