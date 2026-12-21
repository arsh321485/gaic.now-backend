"""
The iso42001ready regulation library, as given in the design screens
(files/ms-teams-screens/28-regulation-library.html and 29-regulation-detail.html).

Each obligation is (references, duty, ISO/IEC 42001 mapping) and, for China, the
system traits that make it apply. Where the design lists only the first obligations
of a law ("and 16 more"), `obligation_count` is the law's full number.
Replace with the iso42001ready engine's data when it is wired in.
"""

LAWS = [
    {
        "code": "sa-rai-policy",
        "region": "sa",
        "short": "KSA",
        "place": "Saudi Arabia",
        "name": "SDAIA RAI Policy",
        "summary": "Draft policy turning SDAIA's previously voluntary AI Ethics Principles "
        "into binding obligations with SDAIA supervisory and enforcement powers. "
        "Covers public, private and non-profit entities and individuals "
        "developing, operating, deploying or using AI in the Kingdom across the "
        "full lifecycle. Four risk tiers (Critical = prohibited, High, Limited, "
        "Minimal). High-risk systems need a safety report reviewed by SDAIA "
        "before deployment, an annual accredited third-party audit, a minimum "
        '"Assured" AI Ethics Badge and an AI Regulatory Sandbox certificate '
        "before market entry.",
        "regulator": "Saudi Data & AI Authority (SDAIA)",
        "status": "draft",
        "penalties": "Formal SDAIA supervisory and enforcement powers; sanction amounts not "
        "yet published.",
        "key_dates": [
            ("2026-11-04", "Draft RAI Policy in public consultation (date of briefing)"),
            (
                "TBC",
                "Phase 1 – mandatory for high-risk sectors & large companies (date TBC by SDAIA)",
            ),
        ],
        "notes": [],
        "obligation_count": 14,
        "obligations": [
            (
                "(c) Risk-based approach",
                "Inventory AI systems and classify each against the four SDAIA risk tiers",
                "4.3, A.4.2, A.4.4",
            ),
            ("(c) Risk-based approach", "Do not deploy Critical-risk AI", "6.1.2, A.9.4"),
            (
                "(b) Fairness & ethics",
                "Embed the seven AI Ethics Principles and assess "
                "bias/discrimination across the lifecycle",
                "5.2, A.2.2, A.2.3",
            ),
            (
                "(e) Governance & accountability",
                "Establish governance structures, defined roles, oversight "
                "mechanisms and internal controls",
                "5.1, 5.3, 7.1",
            ),
            (
                "(e) Governance & accountability",
                "Keep lifecycle documentation and records for traceability and auditability",
                "7.5, A.6.2.2, A.6.2.3",
            ),
            (
                "(f) Human oversight",
                "Ensure meaningful human oversight; appoint responsible AI assessor(s)",
                "A.6.2.6, A.9.2",
            ),
            (
                "(g) Safety reports",
                "Pre-deployment safety testing and safety report (guardrails, I/O "
                "tests, misuse scenarios, monitoring plan) submitted to SDAIA",
                "A.6.2.4, A.6.2.5, 4.2",
            ),
        ],
        "open_items": [
            "Effective dates and phase-in timetable",
            "Penalty amounts and sanctions",
            "Incident-notification timelines",
            "Board-level accountability expectations",
        ],
    },
    {
        "code": "ae-ai-framework",
        "region": "ae",
        "short": "UAE",
        "place": "United Arab Emirates",
        "name": "UAE AI framework",
        "summary": "Federally, the UAE Charter for the Development and Use of AI (2024) sets "
        "12 voluntary principles. In the DIFC free zone, Data Protection "
        "Regulation 10 imposes binding requirements on systems processing "
        "personal data autonomously: notices, purpose limits, and an Autonomous "
        "Systems Officer for high-risk processing.",
        "regulator": "UAE AI Office; DIFC Commissioner of Data Protection",
        "status": "in-force",
        "penalties": "DIFC Data Protection Law fines; federal charter has no penalties.",
        "key_dates": [
            ("2023-09-01", "DIFC Regulation 10 issued"),
            ("2024-06-10", "UAE Charter for the Development and Use of AI published"),
        ],
        "notes": [],
        "obligation_count": 3,
        "obligations": [
            (
                "Charter",
                "Apply the UAE AI Charter principles (safety, privacy, fairness, "
                "transparency, human oversight)",
                "5.2, A.2.2, A.2.3",
            ),
            (
                "DIFC Reg 10",
                "Give clear notice of autonomous processing and its purposes",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "DIFC Reg 10",
                "Appoint an Autonomous Systems Officer and assess high-risk processing",
                "5.1, 5.3, 7.1",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "eu-ai-act",
        "region": "eu",
        "short": "EU",
        "place": "European Union",
        "name": "EU AI Act",
        "summary": "The world's first comprehensive horizontal AI law. Risk-based: "
        "prohibited practices, high-risk systems (Annex I products and Annex III "
        "use cases) with full lifecycle obligations and conformity assessment, "
        "transparency duties for chatbots, emotion recognition and synthetic "
        "content, and obligations for general-purpose AI (GPAI) models, with "
        "extra duties for models with systemic risk. Extraterritorial: applies to "
        "anyone placing AI on the EU market or whose AI output is used in the EU.",
        "regulator": "European AI Office; national market surveillance authorities",
        "status": "phasing-in",
        "penalties": "Up to €35m or 7% of worldwide turnover (prohibited practices); €15m or "
        "3% (most other obligations); €7.5m or 1% (misleading information).",
        "key_dates": [
            ("2024-08-01", "Entry into force"),
            ("2025-02-02", "Prohibitions (Art. 5) and AI literacy (Art. 4) apply"),
            ("2025-08-02", "GPAI model obligations, governance and penalties apply"),
            (
                "2026-08-02",
                "Transparency (Art. 50) and Annex III high-risk obligations scheduled to apply*",
            ),
            ("2027-08-02", "High-risk AI in Annex I regulated products*"),
        ],
        "notes": [
            "*The Commission's Digital Omnibus (Nov 2025) proposed tying high-risk "
            "start dates to the availability of standards (backstops Dec 2027 / Aug "
            "2028). Confirm the adopted timetable."
        ],
        "obligation_count": 23,
        "obligations": [
            ("Art. 4", "Ensure sufficient AI literacy of staff", "7.2, 7.3, A.4.6"),
            ("Art. 5", "Screen out prohibited AI practices", "6.1.2, A.9.4"),
            (
                "Art. 6 / Annex III",
                "Classify systems and document non-high-risk determinations",
                "4.3, A.4.2, A.4.4",
            ),
            ("Art. 9", "Risk management system across the lifecycle", "6.1.3, 8.1, 8.3"),
            (
                "Art. 10",
                "Data and data governance (quality, representativeness, bias examination)",
                "A.4.3, A.7.2, A.7.3",
            ),
            ("Art. 11 / Annex IV", "Technical documentation", "7.5, A.6.2.2, A.6.2.3"),
            (
                "Art. 12 / 19 / 26(6)",
                "Automatic logging and log retention (deployers ≥ 6 months)",
                "A.6.2.8",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "uk-ai-framework",
        "region": "uk",
        "short": "UK",
        "place": "United Kingdom",
        "name": "UK AI framework",
        "summary": "No AI-specific statute. Five cross-sector principles (safety & "
        "robustness; transparency & explainability; fairness; accountability & "
        "governance; contestability & redress) are applied by existing "
        "regulators. Binding hooks come from UK GDPR: the Data (Use and Access) "
        "Act 2025 relaxes the Art. 22 ban on solely automated decisions but "
        "requires safeguards (information, human intervention, ability to "
        "contest), with stricter rules for special-category data.",
        "regulator": "Sector regulators (ICO, FCA, CMA, Ofcom, MHRA) coordinated by DSIT",
        "status": "in-force",
        "penalties": "UK GDPR: up to £17.5m or 4% of worldwide turnover; sector regulators' "
        "own powers.",
        "key_dates": [
            ("2024-02-06", "Government response to AI regulation white paper"),
            ("2025-06-19", "Data (Use and Access) Act 2025 Royal Assent (phased commencement)"),
        ],
        "notes": [],
        "obligation_count": 7,
        "obligations": [
            (
                "Principle 1",
                "Safety, security and robustness of AI systems",
                "A.6.2.4, A.6.2.5, A.6.1.3",
            ),
            ("Principle 2", "Appropriate transparency and explainability", "7.4, A.8.2, A.8.5"),
            (
                "Principle 3",
                "Fairness – no unlawful discrimination (Equality Act 2010)",
                "A.5.4, A.6.2.4, A.7.4",
            ),
            ("Principle 4", "Accountability and governance", "5.1, 5.3, 7.1"),
            ("Principle 5", "Contestability and redress", "A.3.3, A.8.5"),
            (
                "UK GDPR Art. 22A-D",
                "Safeguards for significant automated decisions (inform, human "
                "intervention, contest)",
                "A.6.2.6, A.9.2, A.3.3",
            ),
            (
                "UK GDPR Art. 35",
                "DPIA for high-risk processing of personal data",
                "A.7.3, A.7.5, 6.1.4",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "us-federal",
        "region": "us",
        "short": "US",
        "place": "United States (federal)",
        "name": "US federal",
        "summary": "No comprehensive federal AI law. Policy favours deregulation (EO 14179, "
        "Jan 2025; America's AI Action Plan, Jul 2025) and a December 2025 EO "
        "seeking a national framework and challenging conflicting state AI laws. "
        "Existing law still bites: the FTC polices deceptive AI claims and unfair "
        "practices, anti-discrimination laws apply to AI decisions, and the TAKE "
        "IT DOWN Act requires platforms to remove non-consensual intimate imagery "
        "(including AI deepfakes) within 48 hours.",
        "regulator": "FTC, EEOC, CFPB, sector agencies; OSTP / OMB for federal agencies",
        "status": "in-force",
        "penalties": "FTC civil penalties per violation; agency enforcement under existing "
        "statutes.",
        "key_dates": [
            ("2025-01-23", "EO 14179 – Removing Barriers to American Leadership in AI"),
            ("2025-05-19", "TAKE IT DOWN Act signed (platform notice-and-removal by May 2026)"),
            ("2025-07-23", "America's AI Action Plan"),
            ("2025-12-11", "EO on a national AI policy framework / state-law preemption efforts"),
        ],
        "notes": [],
        "obligation_count": 4,
        "obligations": [
            (
                "FTC Act §5",
                "Substantiate AI marketing claims; avoid deceptive or unfair AI practices",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "ECOA / FCRA / Title VII / FHA",
                "Test AI decisions for disparate impact; give adverse-action reasons",
                "A.5.4, A.6.2.4, A.7.4",
            ),
            (
                "NIST AI RMF (voluntary)",
                "Adopt a recognised AI risk-management framework (also a safe "
                "harbour in several states)",
                "6.1.3, 8.1, 8.3",
            ),
            (
                "TAKE IT DOWN Act",
                "Notice-and-removal of non-consensual intimate imagery within 48 hours",
                "10.2, A.8.4",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "us-co-ai-act",
        "region": "us-co",
        "short": "US",
        "place": "Colorado",
        "name": "Colorado AI Act",
        "summary": "First US state law on algorithmic discrimination by high-risk AI systems "
        "that make or substantially factor in consequential decisions (education, "
        "employment, lending, essential government services, healthcare, housing, "
        "insurance, legal services). Duties for developers and deployers; a "
        "rebuttable presumption of reasonable care if they follow NIST AI RMF / "
        "ISO 42001 and meet the statute's requirements.",
        "regulator": "Colorado Attorney General",
        "status": "in-force",
        "penalties": "Enforced by the AG as a deceptive trade practice: up to $20,000 per "
        "violation.",
        "key_dates": [
            ("2024-05-17", "Signed into law"),
            ("2026-06-30", "Obligations take effect (delayed from 1 Feb 2026)"),
        ],
        "notes": ["Further amendment attempts are possible; confirm current text."],
        "obligation_count": 8,
        "obligations": [
            (
                "§6-1-1702",
                "Developer: provide deployers with documentation, known risks and "
                "impact-assessment inputs",
                "7.5, A.6.2.2, A.6.2.3",
            ),
            (
                "§6-1-1702(4)",
                "Developer: publish statement of high-risk systems and "
                "discrimination-risk management",
                "A.8.3, A.8.5",
            ),
            (
                "§6-1-1702(5) / 1703(7)",
                "Notify the AG within 90 days of discovering algorithmic discrimination",
                "10.2, A.8.4",
            ),
            (
                "§6-1-1703(2)",
                "Deployer: risk-management policy and programme (NIST AI RMF / ISO 42001)",
                "6.1.3, 8.1, 8.3",
            ),
            (
                "§6-1-1703(3)",
                "Deployer: impact assessment annually and within 90 days of "
                "substantial modification",
                "6.1.4, 8.4, A.5.2",
            ),
            (
                "§6-1-1703(4)",
                "Notify consumers before a consequential decision; explain adverse "
                "decisions; correction and appeal with human review",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "§6-1-1703(5)",
                "Deployer: publish website statement on high-risk systems in use",
                "A.8.3, A.8.5",
            ),
            (
                "§6-1-1704",
                "Disclose to consumers that they are interacting with AI",
                "7.4, A.8.2, A.8.5",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "us-ca-ai-laws",
        "region": "us-ca",
        "short": "US",
        "place": "California",
        "name": "California AI laws",
        "summary": "A package of targeted laws: SB 53 (Transparency in Frontier AI Act) for "
        "large frontier developers; AB 2013 training-data disclosure for "
        "generative AI; SB 942 AI Transparency Act (detection tools and latent "
        "disclosures for large GenAI providers); SB 243 companion-chatbot "
        "safeguards; and CPPA regulations on automated decision-making technology "
        "(ADMT) and risk assessments under the CCPA. Civil Rights Council rules "
        "also cover automated decision systems in employment.",
        "regulator": "California AG, CPPA, Office of Emergency Services, Civil Rights Council",
        "status": "phasing-in",
        "penalties": "SB 53: up to $1m per violation; SB 942: $5,000 per violation per day; "
        "CCPA: up to $7,988 per intentional violation (inflation-adjusted).",
        "key_dates": [
            ("2025-10-01", "Civil Rights Council employment ADS regulations effective"),
            (
                "2026-01-01",
                "SB 53, AB 2013 and SB 243 effective; CCPA risk-assessment duties begin",
            ),
            ("2026-08-02", "SB 942 AI Transparency Act operative (as amended by AB 853)"),
            ("2027-01-01", "CCPA ADMT notice, opt-out and access requirements apply"),
        ],
        "notes": [],
        "obligation_count": 8,
        "obligations": [
            (
                "SB 53",
                "Large frontier developer: publish frontier AI framework and transparency reports",
                "A.8.3, A.8.5, 6.1.3",
            ),
            (
                "SB 53",
                "Report critical safety incidents to Cal OES within 15 days (24h if imminent harm)",
                "10.2, A.8.4",
            ),
            (
                "AB 2013",
                "Publish high-level summary of generative AI training data",
                "A.8.3, A.8.5, A.4.3",
            ),
            (
                "SB 942",
                "Provide free AI-detection tool and latent provenance disclosures "
                "(>1m monthly users)",
                "A.8.2",
            ),
            (
                "SB 243",
                "Companion chatbots: AI disclosure, self-harm protocols, protections for minors",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "CCPA regs §7150+",
                "Risk assessment before using ADMT for significant decisions or "
                "processing sensitive data",
                "6.1.4, 8.4, A.5.2",
            ),
            (
                "CCPA regs §7200+",
                "Pre-use ADMT notice, opt-out (or human appeal) and access rights",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "2 CCR §11008+",
                "Employment ADS: anti-bias testing and 4-year record retention",
                "A.5.4, A.6.2.4, A.7.4",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "us-nyc-ll144",
        "region": "us-nyc",
        "short": "US",
        "place": "New York City",
        "name": "NYC LL 144",
        "summary": "Employers and employment agencies using AEDTs to screen NYC candidates "
        "or employees must commission an annual independent bias audit, publish "
        "its summary, and give 10 business days' notice.",
        "regulator": "NYC Department of Consumer and Worker Protection",
        "status": "in-force",
        "penalties": "$500 first violation, up to $1,500 for each subsequent violation (per "
        "day per tool).",
        "key_dates": [("2023-07-05", "Enforcement began")],
        "notes": [],
        "obligation_count": 3,
        "obligations": [
            (
                "§20-871(a)(1)",
                "Independent bias audit within the past year",
                "A.5.4, A.6.2.4, A.7.4",
            ),
            (
                "§20-871(a)(2)",
                "Publish bias-audit summary and tool distribution date",
                "A.8.3, A.8.5",
            ),
            (
                "§20-871(b)",
                "Notify candidates 10 business days before use; offer alternative process",
                "7.4, A.8.2, A.8.5",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "us-tx-traiga",
        "region": "us-tx",
        "short": "US",
        "place": "Texas",
        "name": "Texas TRAIGA",
        "summary": "Prohibits developing or deploying AI intended to manipulate people into "
        "self-harm or crime, to unlawfully discriminate, or to produce "
        "CSAM/sexual deepfakes; bans government social scoring; requires "
        "government and healthcare AI disclosures; creates a 36-month regulatory "
        "sandbox.",
        "regulator": "Texas Attorney General",
        "status": "in-force",
        "penalties": "AG enforcement with 60-day cure period; $10k–$12k per curable "
        "violation, $80k–$200k per uncurable violation, plus daily penalties.",
        "key_dates": [("2026-01-01", "Effective")],
        "notes": [],
        "obligation_count": 3,
        "obligations": [
            (
                "Ch. 552 Subch. B",
                "Screen out prohibited purposes (manipulation, intentional "
                "discrimination, CSAM/deepfakes)",
                "6.1.2, A.9.4",
            ),
            (
                "§552.051",
                "Disclose AI interaction (government agencies; healthcare services)",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "Safe harbour",
                "Adopt NIST AI RMF and red-teaming to support affirmative defences",
                "6.1.3, 8.1, 8.3",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "us-il-ai-employment",
        "region": "us-il",
        "short": "US",
        "place": "Illinois",
        "name": "Illinois AI employment",
        "summary": "Makes it a civil-rights violation to use AI that discriminates in "
        "employment decisions or to use ZIP code as a proxy, and requires notice "
        "to employees when AI is used. Video-interview AI requires notice, "
        "explanation and consent.",
        "regulator": "Illinois Department of Human Rights",
        "status": "in-force",
        "penalties": "Illinois Human Rights Act remedies (damages, fees).",
        "key_dates": [
            ("2020-01-01", "AI Video Interview Act"),
            ("2026-01-01", "HB 3773 effective"),
        ],
        "notes": [],
        "obligation_count": 3,
        "obligations": [
            (
                "775 ILCS 5/2-102(L)",
                "Notify employees and applicants when AI is used in employment decisions",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "775 ILCS 5/2-102(L)",
                "Test that AI does not discriminate (no ZIP-code proxies)",
                "A.5.4, A.6.2.4, A.7.4",
            ),
            (
                "820 ILCS 42",
                "Video interviews: notice, explanation, consent, deletion on request",
                "7.4, A.8.2, A.8.5",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "us-ut-aipa",
        "region": "us-ut",
        "short": "US",
        "place": "Utah",
        "name": "Utah AI Policy Act",
        "summary": "Requires disclosure of generative AI when a consumer asks, and proactive "
        "disclosure in high-risk interactions and regulated occupations. Includes "
        "rules for mental-health chatbots and an AI learning laboratory "
        "(sandbox).",
        "regulator": "Utah Division of Consumer Protection; Office of AI Policy",
        "status": "in-force",
        "penalties": "Up to $2,500 per violation.",
        "key_dates": [("2024-05-01", "Effective"), ("2025-05-07", "2025 amendments effective")],
        "notes": [],
        "obligation_count": 1,
        "obligations": [
            (
                "§13-75-103",
                "Disclose use of generative AI (on request; proactively in "
                "high-risk / regulated-occupation interactions)",
                "7.4, A.8.2, A.8.5",
            )
        ],
        "open_items": [],
    },
    {
        "code": "ca-ai-framework",
        "region": "ca",
        "short": "CAN",
        "place": "Canada",
        "name": "Canada AI framework",
        "summary": "The proposed Artificial Intelligence and Data Act (AIDA) died when "
        "Parliament was prorogued in January 2025, so there is no federal AI "
        "statute. Binding pieces include Quebec Law 25 (notice of decisions based "
        "exclusively on automated processing), Ontario's requirement to disclose "
        "AI in public job postings, and the federal Directive on Automated "
        "Decision-Making for government. A Voluntary Code of Conduct covers "
        "advanced generative AI.",
        "regulator": "ISED / Minister of AI; Treasury Board (federal ADM); provincial "
        "privacy commissioners",
        "status": "in-force",
        "penalties": "Quebec Law 25: up to C$25m or 4% of worldwide turnover.",
        "key_dates": [
            (
                "2023-09-22",
                "Quebec Law 25 ADM transparency in force; Voluntary GenAI Code launched",
            ),
            ("2025-01-06", "AIDA (Bill C-27) lapsed on prorogation"),
            ("2026-01-01", "Ontario: AI disclosure in publicly advertised job postings"),
        ],
        "notes": [],
        "obligation_count": 4,
        "obligations": [
            (
                "Quebec Law 25 s.12.1",
                "Inform individuals of exclusively automated decisions; allow review by a person",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "Ontario ESA (Bill 149)",
                "Disclose AI use in publicly advertised job postings",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "TBS Directive on ADM",
                "Government: Algorithmic Impact Assessment, peer review, notice and recourse",
                "6.1.4, 8.4, A.5.2",
            ),
            (
                "Voluntary Code",
                "Advanced GenAI: accountability, safety, fairness, transparency, "
                "human oversight, robustness",
                "5.2, A.2.2, A.2.3",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "br-ai-bill",
        "region": "br",
        "short": "BR",
        "place": "Brazil",
        "name": "Brazil AI Bill",
        "summary": "EU-style risk-based bill approved by the Senate in December 2024 and "
        "under review in the Chamber of Deputies. Bans excessive-risk AI, imposes "
        "governance, algorithmic impact assessments and human oversight on "
        "high-risk AI, and protects copyright holders. Today, LGPD Art. 20 "
        "already gives a right to review of automated decisions.",
        "regulator": "ANPD (coordinator of the proposed SIA national AI system)",
        "status": "proposed",
        "penalties": "Proposed: up to BRL 50m or 2% of revenue per infraction. LGPD: up to "
        "2% of Brazilian revenue, capped at BRL 50m.",
        "key_dates": [
            ("2024-12-10", "Approved by Federal Senate"),
            ("TBC", "Chamber of Deputies vote pending"),
        ],
        "notes": [],
        "obligation_count": 3,
        "obligations": [
            (
                "LGPD Art. 20",
                "Right to request review of decisions based solely on automated processing",
                "A.3.3, A.8.5",
            ),
            (
                "PL 2338 (proposed)",
                "Preliminary risk assessment before market placement",
                "6.1.2, 8.2",
            ),
            (
                "PL 2338 (proposed)",
                "Algorithmic impact assessment and governance measures for high-risk AI",
                "6.1.4, 8.4, A.5.2",
            ),
        ],
        "open_items": [],
    },
    {
        "code": "cn-genai-measures",
        "region": "cn",
        "short": "CN",
        "place": "China",
        "name": "China AI rules",
        "summary": "A stack of targeted CAC regulations: the Interim Measures for Generative "
        "AI Services (2023) for public-facing GenAI in mainland China; Algorithm "
        "Recommendation (2022) and Deep Synthesis (2023) provisions; and the "
        "Measures for Labelling AI-Generated Synthetic Content with mandatory "
        "national standard GB 45438-2025. Services with public-opinion attributes "
        "or social-mobilisation capability need a security assessment and "
        "algorithm filing. PIPL governs personal data and automated "
        "decision-making; the amended Cybersecurity Law adds AI provisions from "
        "2026.",
        "regulator": "Cyberspace Administration of China (CAC) with MIIT, MPS and others",
        "status": "in-force",
        "penalties": "Warnings, rectification orders, service suspension; PIPL fines up to "
        "RMB 50m or 5% of prior-year turnover.",
        "key_dates": [
            ("2022-03-01", "Algorithm Recommendation Provisions"),
            ("2023-01-10", "Deep Synthesis Provisions"),
            ("2023-08-15", "Interim Measures for Generative AI Services"),
            ("2025-09-01", "AI-generated content labelling measures and GB 45438-2025"),
            ("2026-01-01", "Amended Cybersecurity Law (AI governance provisions) effective"),
        ],
        "notes": [],
        "obligation_count": 6,
        "obligations": [
            (
                "Algorithm Provisions Art. 24; GenAI Measures Art. 17",
                "Algorithm filing with CAC and security assessment for public-opinion services",
                "4.2, A.6.2.4, A.6.2.5",
                ("public_opinion",),
            ),
            (
                "GenAI Measures Art. 7-8",
                "Lawful training data, IP respect, data labelling rules and quality",
                "A.4.3, A.7.2, A.7.3",
                ("gpai", "provider"),
            ),
            (
                "Labelling Measures; GB 45438-2025",
                "Explicit and implicit (metadata) labels on AI-generated text, "
                "images, audio, video",
                "A.8.2",
                ("deepfakes", "generates"),
            ),
            (
                "GenAI Measures Art. 4, 14",
                "Content controls, illegal-content handling and reporting",
                "9.1, A.6.2.6, 10.2",
                ("generates", "public_opinion"),
            ),
            (
                "GenAI Measures Art. 9-10, 15",
                "User agreements, minors protection, complaints mechanism",
                "7.4, A.8.2, A.8.5",
                ("chats", "children", "companion"),
            ),
            (
                "PIPL Art. 24, 55",
                "Transparent and fair automated decisions; opt-out of "
                "personalisation; personal information impact assessment",
                "A.7.3, A.7.5, 6.1.4",
                ("biometric_id", "emotion", "personal_data"),
            ),
        ],
        "open_items": [],
    },
    {
        "code": "sg-model-framework",
        "region": "sg",
        "short": "SG",
        "place": "Singapore",
        "name": "Singapore Model Framework",
        "summary": "Voluntary, practical governance: the Model AI Governance Framework (2nd "
        "ed.), the Model AI Governance Framework for Generative AI (2024) and the "
        "framework for agentic AI (2026), backed by the AI Verify testing "
        "toolkit. PDPC Advisory Guidelines explain PDPA duties for AI "
        "recommendation and decision systems. MAS FEAT principles and proposed AI "
        "risk-management guidelines apply to financial institutions.",
        "regulator": "IMDA, PDPC, MAS (financial sector)",
        "status": "voluntary",
        "penalties": "Framework is voluntary; PDPA fines up to 10% of Singapore turnover or S$1m.",
        "key_dates": [
            ("2020-01-21", "Model AI Governance Framework (2nd ed.)"),
            ("2024-03-01", "PDPC Advisory Guidelines on personal data in AI systems"),
            ("2024-05-30", "Model AI Governance Framework for Generative AI"),
            ("2026-01-22", "Model AI Governance Framework for Agentic AI"),
        ],
        "notes": [],
        "obligation_count": 6,
        "obligations": [
            (
                "Model Framework §3.1",
                "Internal governance structures and measures",
                "5.1, 5.3, 7.1",
            ),
            (
                "Model Framework §3.2",
                "Determine level of human involvement in AI-augmented decisions",
                "A.6.2.6, A.9.2, 6.1.2",
            ),
            (
                "Model Framework §3.3",
                "Operations management: data, robustness, explainability, monitoring",
                "A.4.3, A.7.2, A.7.3",
            ),
            (
                "Model Framework §3.4",
                "Stakeholder interaction and communication",
                "7.4, A.8.2, A.8.5",
            ),
            (
                "GenAI Framework",
                "GenAI: content provenance, incident reporting, testing & assurance",
                "A.8.2, 10.2, A.8.4",
            ),
            (
                "PDPC Guidelines",
                "Consent/notification and accountability for personal data used in AI",
                "A.7.3, A.7.5",
            ),
        ],
        "open_items": [],
    },
]
