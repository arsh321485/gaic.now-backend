"""
Regulation library content shown in Teams (region briefing, library, law detail,
deadlines). Taken from the gaic.now design screens (files/ms-teams-screens,
18 and 28-30); only China is in the design so far. Other regions show that their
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
        "obligations": [
            (
                "Algorithm Provisions Art. 24; GenAI Measures Art. 17",
                "Algorithm filing with CAC and security assessment for public-opinion services",
                "ISO 4.2, A.6.2.4, A.6.2.5",
            ),
            (
                "GenAI Measures Art. 7-8",
                "Lawful training data, IP respect, data labelling rules and quality",
                "ISO A.4.3, A.7.2, A.7.3",
            ),
            (
                "Labelling Measures; GB 45438-2025",
                "Explicit and implicit (metadata) labels on AI-generated text, images, "
                "audio, video",
                "ISO A.8.2",
            ),
            (
                "GenAI Measures Art. 4, 14",
                "Content controls, illegal-content handling and reporting",
                "ISO 9.1, A.6.2.6, 10.2",
            ),
            (
                "GenAI Measures Art. 9-10, 15",
                "User agreements, minors protection, complaints mechanism",
                "ISO 7.4, A.8.2, A.8.5",
            ),
            (
                "PIPL Art. 24, 55",
                "Transparent and fair automated decisions; opt-out of personalisation; "
                "personal information impact assessment",
                "ISO A.7.3, A.7.5, 6.1.4",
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


def laws_for(regions):
    """The library's laws for these region codes, in region order."""
    return [law for region in regions for law in REGULATIONS if law["region"] == region]
