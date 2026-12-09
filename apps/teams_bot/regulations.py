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

# First steps per region (region briefing, control panel starter checklist).
FIRST_STEPS = {
    "cn": [
        "Check algorithm filing requirements",
        "Label AI-generated content",
        "Run security assessments for public generative AI",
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

# Controls that close obligations, in the order gaic.now suggests them (screen 24).
# (icon, name, code, for one system or the whole organisation, obligations closed by law:
# a law code or "iso").
ACTIONS = [
    (
        "⚖️",
        "Algorithmic / fundamental-rights impact assessment",
        "IMP-01",
        "system",
        {"cn-genai-measures": 2, "iso": 2},
    ),
    ("📢", "Transparency notice to users", "TRN-01", "system", {"cn-genai-measures": 2, "iso": 1}),
    ("🏛️", "AI governance structure & accountable owner", "GOV-01", "organisation", {"iso": 4}),
    (
        "🔒",
        "Privacy & personal-data compliance",
        "DAT-02",
        "system",
        {"cn-genai-measures": 1, "iso": 1},
    ),
    ("🗂️", "AI system record & technical documentation", "DOC-01", "system", {"iso": 3}),
    (
        "🧪",
        "Testing, accuracy & bias evaluation",
        "TST-01",
        "system",
        {"cn-genai-measures": 1, "iso": 2},
    ),
    ("👀", "Human oversight procedure", "HUM-01", "system", {"iso": 2}),
    ("🏷️", "Label AI-generated content", "LAB-01", "system", {"cn-genai-measures": 1, "iso": 1}),
    (
        "🧾",
        "Training-data quality & provenance records",
        "DAT-01",
        "system",
        {"cn-genai-measures": 1, "iso": 2},
    ),
    (
        "🚨",
        "Incident & complaints handling",
        "INC-01",
        "organisation",
        {"cn-genai-measures": 1, "iso": 2},
    ),
    ("🤝", "Supplier & third-party AI due diligence", "SUP-01", "organisation", {"iso": 2}),
    ("🎓", "AI literacy & staff training", "LIT-01", "organisation", {"iso": 1}),
]


def laws_for(regions):
    """The library's laws for these region codes, in region order."""
    return [law for region in regions for law in REGULATIONS if law["region"] == region]


def obligations_for(law, traits):
    """The law's obligations that apply to a system with these traits."""
    return [obligation for obligation in law["obligations"] if obligation[3] & set(traits)]
