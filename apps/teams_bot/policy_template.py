"""
The AI governance policy template, from the design's policy (files/ms-teams-screens/
docs/ai-policy.html). Text in {braces} is filled from the organisation's details; the
scope table, business-specific requirements and the three annexes are built from its
regions, AI systems and approved tools (see policy.py).

Blocks: ("p", text), ("ul" / "ol", items), ("h3", text), ("note", text),
("table", headers, rows) and ("levels", names) for the governance structure.
**Double asterisks** mark bold text.
"""

SECTIONS = [
    {
        "id": "document-control",
        "title": "1. Document control",
        "iso": "7.5 · A.2.4",
        "blocks": [
            (
                "p",
                "This is a draft for approval by the {approver}. It was prepared from "
                "the details {org} gave in iso42001ready.",
            ),
            (
                "table",
                ["Field", "Value"],
                [
                    ["Policy ID", "{policy_id}"],
                    ["Version", "Draft for approval"],
                    ["Policy owner", "{owner}"],
                    ["Approved by", "{approver} (date recorded on approval)"],
                    ["Applies to", "{org} and every entity it controls (Section 3)"],
                    ["Effective date", "On approval"],
                    [
                        "Review cycle",
                        "At least every 12 months, and within 90 days of a material regulatory "
                        "change",
                    ],
                    ["Classification", "Internal"],
                    [
                        "Related policies",
                        "Information Security, Data Classification, Data Protection & Privacy, "
                        "Third-Party Risk, Acceptable Use, Records Retention, Code of "
                        "Conduct",
                    ],
                ],
            ),
        ],
    },
    {
        "id": "purpose",
        "title": "2. Purpose and policy statement",
        "iso": "5.2 · A.2.2",
        "blocks": [
            (
                "p",
                "{org} will use artificial intelligence to make its products, "
                "engineering and support functions safer, faster and more competitive, "
                "and only in ways that are lawful, secure, explainable and under human "
                "control.",
            ),
            ("p", "This policy sets one organisation-wide standard so that every part of {org}:"),
            (
                "ul",
                [
                    "adopts AI deliberately, through a single register and risk-based approval;",
                    "protects {org}'s source code, customer data, personal data and "
                    "production platforms;",
                    "keeps a named human accountable for every AI system and every "
                    "AI-assisted decision;",
                    "complies with the AI, data protection and cybersecurity rules of each "
                    "country where it operates, starting with {regions};",
                    "can show customers, regulators and auditors how its AI is governed.",
                ],
            ),
            (
                "p",
                "Where a local law is stricter than this policy, the local law prevails. "
                "Where this policy is stricter, this policy prevails.",
            ),
        ],
    },
    {
        "id": "scope",
        "title": "3. Scope",
        "iso": "4.1 · 4.3",
        "blocks": [
            (
                "p",
                "This policy applies to {org} and every entity it controls, including "
                "any company acquired or formed later.",
            ),
            (
                "table",
                ["Entity", "Country", "Business", "Main regimes in scope"],
                [["{org}", "China", "Technology", "China AI rules, PIPL, CSL / DSL"]],
            ),
            (
                "p",
                "**People.** All directors, employees, contractors, interns, consultants "
                "and third parties who use, build, buy or manage AI on {org}'s behalf or "
                "with {org} data.",
            ),
            ("p", "**Technology.** Any AI system, whatever its source or cost:"),
            (
                "ul",
                [
                    "generative AI tools and assistants (public, enterprise or embedded in "
                    "software such as office suites, ERP, CRM or design tools);",
                    "machine-learning and analytics models (recommendation, ranking, fraud "
                    "and abuse detection, forecasting);",
                    "content moderation, identity verification and security systems;",
                    "AI agents that can take actions in {org} systems;",
                    "AI features inside products or services supplied to customers of {org}.",
                ],
            ),
            (
                "p",
                "**Out of scope.** Conventional rule-based automation and fixed-logic "
                "control systems with no learned component. If in doubt, register it and "
                "let the AI Governance Office decide.",
            ),
        ],
    },
    {
        "id": "definitions",
        "title": "4. Definitions",
        "iso": "3 · 4.1",
        "blocks": [
            (
                "table",
                ["Term", "Meaning in this policy"],
                [
                    [
                        "AI system",
                        "A machine-based system that, for given objectives, infers from inputs "
                        "how to produce outputs such as predictions, content, recommendations "
                        "or decisions.",
                    ],
                    [
                        "Generative AI",
                        "AI that creates text, code, images, audio, video or designs from prompts.",
                    ],
                    [
                        "AI agent",
                        "An AI system that can plan and execute actions in other systems "
                        "(send, order, change, approve) with limited human input.",
                    ],
                    [
                        "Provider",
                        "The party that develops an AI system or places it on the market under "
                        "its own name.",
                    ],
                    [
                        "Deployer",
                        "The party that uses an AI system under its authority. Most {org} uses "
                        "make {org} a deployer.",
                    ],
                    [
                        "AI Owner",
                        "The named business manager accountable for an AI system's purpose, "
                        "risk and outcomes.",
                    ],
                    [
                        "Approved AI tool",
                        "A tool listed in the Approved AI Tools List (Annex B) for stated data "
                        "classes and uses.",
                    ],
                    [
                        "Shadow AI",
                        "Any AI tool or feature used for {org} work that is not approved or "
                        "registered.",
                    ],
                    [
                        "Human-in-the-loop",
                        "A qualified person reviews and approves each output before it takes "
                        "effect.",
                    ],
                    [
                        "Human-on-the-loop",
                        "A person monitors the system and can intervene or stop it, without "
                        "approving each output.",
                    ],
                    [
                        "Confidential data",
                        "{org} data classified Confidential or above, including source code, "
                        "model weights, product roadmaps, customer data, pricing, contracts "
                        "and personal data.",
                    ],
                    [
                        "Production systems",
                        "Production platforms, cloud infrastructure, CI/CD pipelines and "
                        "systems that serve customers.",
                    ],
                    [
                        "AI incident",
                        "Any event where an AI system causes or nearly causes harm, a data "
                        "leak, a safety or quality failure, a legal breach or a materially "
                        "wrong decision.",
                    ],
                ],
            )
        ],
    },
    {
        "id": "principles",
        "title": "5. Guiding principles",
        "iso": "5.2 · 6.2 · A.2.2",
        "blocks": [
            (
                "p",
                "{org} adopts seven principles consistent with the OECD AI Principles as "
                "its principles, and applies them through ISO/IEC 42001 (AI management "
                "system). Each principle below has a test that every AI system must "
                "pass.",
            ),
            (
                "table",
                ["Principle", "What it means at {org}", "The test"],
                [
                    [
                        "Integrity and fairness",
                        "AI must not discriminate against employees, candidates, suppliers or "
                        "customers.",
                        "Has the system been checked for bias where it affects people?",
                    ],
                    [
                        "Privacy and security",
                        "AI is secured like any critical system and uses the minimum data needed.",
                        "Is data classified, minimised and protected, and is the tool approved "
                        "for that class?",
                    ],
                    [
                        "Humanity",
                        "AI supports people's judgment; it does not replace accountability.",
                        "Can a person understand, override and stop it?",
                    ],
                    [
                        "Social and environmental benefit",
                        "AI should improve product quality, security, customer value and "
                        "working conditions.",
                        "Is the benefit stated and measured?",
                    ],
                    [
                        "Reliability and safety",
                        "AI that touches production systems or customer outcomes must be "
                        "proven before use.",
                        "Has it been tested against defined acceptance criteria?",
                    ],
                    [
                        "Transparency and explainability",
                        "People know when AI is involved and can get an explanation of "
                        "material outputs.",
                        "Is AI use disclosed and documented?",
                    ],
                    [
                        "Accountability and responsibility",
                        "A named owner answers for every system. {org}, not the tool, is "
                        "responsible for outcomes.",
                        "Is there an AI Owner in the register?",
                    ],
                ],
            ),
        ],
    },
    {
        "id": "governance",
        "title": "6. Governance and roles",
        "iso": "5.1 · 5.3 · A.3.2",
        "blocks": [
            (
                "p",
                "The {approver} owns AI risk; an AI Governance Committee runs it; each "
                "business area appoints an AI Lead who answers to that committee. In a "
                "smaller organisation one person may hold several of these roles; the "
                "duties still apply.",
            ),
            (
                "levels",
                [
                    "{approver}",
                    "AI Governance Committee (AIGC)",
                    "AI Governance Office",
                    "Business AI Leads",
                    "AI Owners",
                    "All users",
                ],
            ),
            (
                "p",
                "**{approver}** approves this policy and {org}'s AI risk appetite, and "
                "receives an AI risk report at least twice a year through the "
                "{report_to}.",
            ),
            (
                "p",
                "**AI Governance Committee (AIGC)** is chaired by the {chair} (or a "
                "delegate) and includes the CIO/CDO (secretary), CISO, {owner}, Data "
                "Protection Officer (DPO), CHRO, Head of Internal Audit (observer) and "
                "the Business AI Leads. It meets at least quarterly and:",
            ),
            (
                "ul",
                [
                    "approves High-risk AI systems and all exceptions;",
                    "maintains the AI risk methodology, the Approved AI Tools List and the "
                    "AI Use Case Register;",
                    "tracks regulatory change in each country of operation;",
                    "reviews AI incidents and lessons learned.",
                ],
            ),
            (
                "p",
                "**AI Governance Office** is a small team under the CIO/CDO that runs "
                "the register (kept in iso42001ready), triages intake requests, coordinates "
                "assessments and reports metrics.",
            ),
            (
                "p",
                "**Business AI Lead** (one for each business area) approves Low-risk use "
                "cases locally, keeps the local register entries current and leads local "
                "training.",
            ),
            (
                "p",
                "**AI Owner** is accountable for one AI system end to end: purpose, risk "
                "assessment, controls, monitoring and retirement.",
            ),
            ("p", "**All users** follow Section 9, protect company data and report incidents."),
            (
                "table",
                [
                    "Activity",
                    "Board",
                    "AIGC",
                    "AI Gov. Office",
                    "Business AI Lead",
                    "AI Owner",
                    "CISO",
                    "DPO / Legal",
                ],
                [
                    ["Approve policy and risk appetite", "A", "R", "C", "C", "I", "C", "C"],
                    ["Register a use case", "–", "I", "C", "A", "R", "I", "I"],
                    ["Risk-classify a use case", "–", "A", "R", "C", "R", "C", "C"],
                    ["Approve Low-risk use", "–", "I", "C", "A", "R", "C", "C"],
                    ["Approve High-risk use", "I", "A", "R", "C", "R", "C", "C"],
                    ["Security assessment", "–", "I", "C", "I", "C", "A/R", "I"],
                    ["Privacy impact assessment", "–", "I", "C", "I", "C", "C", "A/R"],
                    ["Monitor in production", "–", "I", "C", "C", "A/R", "C", "C"],
                    ["Handle AI incident", "I", "A", "R", "C", "R", "R", "R"],
                ],
            ),
            ("note", "R = Responsible, A = Accountable, C = Consulted, I = Informed."),
        ],
    },
    {
        "id": "risk-classification",
        "title": "7. AI risk classification",
        "iso": "6.1.2 · 6.1.4 · A.5",
        "blocks": [
            (
                "p",
                "Every AI use case is placed in one of four tiers before use; the tier "
                "sets who approves it and which controls apply. The tiers align with the "
                "NIST AI RMF and ISO/IEC 23894.",
            ),
            (
                "table",
                ["Tier", "Typical {org} examples", "Approver", "Minimum controls"],
                [
                    [
                        "**Prohibited**",
                        "Emotion recognition of staff; social scoring of employees; covert or "
                        "manipulative techniques; untargeted scraping of facial images; any "
                        "use banned by law in the country concerned",
                        "Not permitted. No exceptions.",
                        "–",
                    ],
                    [
                        "**High**",
                        "AI that decides or materially shapes outcomes for users (access, "
                        "eligibility, moderation with legal effect); AI that can change "
                        "production systems; AI used in hiring, promotion, performance or "
                        "dismissal; AI agents with write access to code, infrastructure or "
                        "customer data; AI in products supplied to regulated or "
                        "critical-infrastructure customers",
                        "AIGC",
                        "Full impact assessment (risk, security, privacy, bias); documented "
                        "testing against acceptance criteria; human-in-the-loop; logging; "
                        "explainability; annual re-approval; vendor due diligence",
                    ],
                    [
                        "**Limited**",
                        "Customer-facing chatbots; AI-generated marketing and documentation; "
                        "forecasting; coding assistants with review; abuse detection that a "
                        "person reviews",
                        "Business AI Lead, with CISO and DPO consulted",
                        "Light assessment; disclosure that AI is involved; labelling of "
                        "AI-generated content; human-on-the-loop; quarterly performance check",
                    ],
                    [
                        "**Low**",
                        "Approved enterprise assistants for drafting, summarising, translation "
                        "and coding help on Internal data; meeting transcription with consent",
                        "Covered by the Approved AI Tools List",
                        "Use only approved tools and permitted data classes; user verifies outputs",
                    ],
                ],
            ),
            (
                "p",
                "**Escalation rules.** A use case moves up one tier if it processes "
                "sensitive personal data, Confidential data at scale, or data of "
                "customers in critical infrastructure. When two tiers seem to fit, the "
                "higher one applies. Any change in purpose, model, data or vendor "
                "triggers re-classification.",
            ),
        ],
    },
    {
        "id": "lifecycle",
        "title": "8. AI lifecycle requirements",
        "iso": "8.1 · A.6",
        "blocks": [
            (
                "p",
                "No AI system goes live, whether built, bought or switched on inside "
                "existing software, until it is registered, classified and approved for "
                "its tier.",
            ),
            (
                "ol",
                [
                    "**Intake.** The AI Owner submits the use case to the AI Governance "
                    "Office (in iso42001ready): purpose, expected benefit, users, data used, "
                    "vendor or model, and whether it touches people, products or production "
                    "systems.",
                    "**Classification.** The AI Governance Office assigns a tier (Section "
                    "7) within 10 working days and records it in the AI Use Case Register "
                    "(Annex A).",
                    "**Assessment.** Proportionate to the tier:security review by the CISO "
                    "(hosting, access, data flows, prompt-injection and data-leak risks, "
                    "production systems segregation);",
                    "privacy impact assessment by the DPO where personal data is used;",
                    "bias and fairness check where outcomes affect people;",
                    "technical validation where outcomes affect product quality or safety.",
                    "**Approval.** By the approver for the tier. Approval is for a stated "
                    "purpose, data scope and user group only.",
                    "**Build or buy.** Built systems follow {org}'s secure development "
                    "standard, with versioned data, models and prompts. Bought systems "
                    "follow Section 11.",
                    "**Testing.** Against documented acceptance criteria (accuracy, "
                    "false-reject and false-accept rates, robustness, security). High-risk "
                    "systems run in shadow mode alongside the existing process before "
                    "cut-over.",
                    "**Deployment.** With user training, disclosure where required, logging "
                    "switched on and a documented fallback to the manual process.",
                    "**Monitoring.** The AI Owner tracks performance, drift, incidents and "
                    "user feedback. High-risk systems are reviewed quarterly and "
                    "re-approved annually; Limited-risk annually.",
                    "**Change.** Any change to purpose, model version, training data, "
                    "vendor or integration goes back to step 2.",
                    "**Retirement.** Access is revoked, data and models are deleted or "
                    "archived per the retention schedule, and the register entry is "
                    "closed.",
                ],
            ),
        ],
    },
    {
        "id": "acceptable-use",
        "title": "9. Acceptable use of generative AI",
        "iso": "A.9.2 · A.9.3 · A.9.4",
        "blocks": [
            (
                "p",
                "Employees may use approved AI tools for everyday work on data those "
                "tools are approved for. They must check every output, and they remain "
                "responsible for anything they send, sign or build with it.",
            ),
            ("h3", "Which tools for which data"),
            (
                "table",
                [
                    "Data class",
                    "Public / free AI tools",
                    "Approved enterprise AI tools",
                    "Private or on-premises AI",
                ],
                [
                    ["Public", "Allowed", "Allowed", "Allowed"],
                    ["Internal", "Not allowed", "Allowed", "Allowed"],
                    [
                        "Confidential (source code, model weights, product roadmaps, customer "
                        "data, pricing, contracts)",
                        "Not allowed",
                        "Only if listed for Confidential in Annex B",
                        "Allowed if approved",
                    ],
                    [
                        "Restricted (personal data, sensitive personal data, credentials, "
                        "production systems configurations, data of customers in critical "
                        "infrastructure)",
                        "Not allowed",
                        "Not allowed unless the AIGC approves a specific use case",
                        "Only with AIGC approval",
                    ],
                ],
            ),
            ("p", "**Permitted** (with approved tools and permitted data):"),
            (
                "ul",
                [
                    "drafting, summarising, translating (including English and Chinese) and "
                    "proofreading;",
                    "research and brainstorming, with sources checked;",
                    "coding help, with code reviewed and scanned before merge;",
                    "analysing non-sensitive data and preparing presentations.",
                ],
            ),
            ("p", "**Restricted** (only through a registered, approved use case):"),
            (
                "ul",
                [
                    "any output shipped to production, used in a security decision, "
                    "customer contract or regulatory response;",
                    "AI meeting recorders and transcription (all participants must be told "
                    "and may object);",
                    "customer- or supplier-facing AI content;",
                    "AI agents with access to email, ERP, CRM, file stores or production systems;",
                    "AI in recruitment, performance or other HR decisions.",
                ],
            ),
            ("p", "**Prohibited:**"),
            (
                "ul",
                [
                    "entering Confidential or Restricted data into public or personal AI accounts;",
                    "using AI to generate or alter security attestations, audit logs, test "
                    "results, signatures or any compliance evidence;",
                    "connecting any AI tool to production platforms and infrastructure "
                    "without AIGC approval;",
                    "presenting AI-generated work as reviewed or verified when it was not;",
                    "creating deepfakes of real people, or content that is discriminatory, "
                    "defamatory or violates law or the Code of Conduct;",
                    "using AI to bypass security controls, or browser extensions and "
                    "plugins that are not on the Approved AI Tools List;",
                    "any use in the Prohibited tier of Section 7.",
                ],
            ),
            (
                "p",
                "**Verify before you rely.** AI can be confidently wrong. Check facts, "
                "figures, API documentation, security advisories and standards and code "
                "before use. Where AI materially contributed to a deliverable sent "
                "outside {org}, say so where the contract or customer requires it.",
            ),
        ],
    },
    {
        "id": "data-protection",
        "title": "10. Data protection and cybersecurity",
        "iso": "A.7 · A.4.3 · 6.1.3",
        "blocks": [
            (
                "p",
                "AI is treated as part of {org}'s attack surface and data estate: the "
                "same classification, privacy and security rules apply, plus the "
                "AI-specific controls below.",
            ),
            ("h3", "Personal data"),
            (
                "ul",
                [
                    "{org} complies with {privacy_laws}.",
                    "Personal data is used in AI only with a lawful basis, for a stated "
                    "purpose, and minimised or anonymised where possible.",
                    "A privacy impact assessment is required before any AI system processes "
                    "personal data at scale, profiles individuals or uses sensitive data.",
                    "Cross-border transfers (for example, employee or customer data sent to "
                    "an AI service hosted abroad) require DPO approval and a valid transfer "
                    "mechanism.",
                    "Individuals can ask whether AI was used in a decision about them and "
                    "request human review.",
                ],
            ),
            ("h3", "Data sovereignty and hosting"),
            (
                "ul",
                [
                    "Confidential and Restricted data is processed only in hosting "
                    "locations approved by the CISO and DPO, preferring in-country or "
                    "{org}-controlled environments.",
                    "Vendors may not use {org} prompts, files or outputs to train their "
                    "models. This must be switched off in settings and stated in the "
                    "contract.",
                ],
            ),
            ("h3", "Security controls"),
            (
                "ul",
                [
                    "{org} aligns AI controls with the Cybersecurity Law and Data Security Law.",
                    "Single sign-on, multi-factor authentication and role-based access for "
                    "all approved AI tools; no shared or personal accounts.",
                    "Logging of prompts, outputs and agent actions for High-risk systems, "
                    "retained per the records schedule.",
                    "Testing for AI-specific threats: prompt injection, data leakage, model "
                    "poisoning, insecure plugins and excessive agent permissions.",
                    "AI agents get least-privilege access and a human approval step before "
                    "any irreversible action.",
                    "No AI system may connect to production platforms and infrastructure "
                    "except through the segregated architecture approved by the CISO.",
                    "Shadow AI is detected through web filtering, CASB or DLP and blocked "
                    "where it presents risk.",
                ],
            ),
        ],
    },
    {
        "id": "third-party",
        "title": "11. Third-party and vendor AI",
        "iso": "A.10",
        "blocks": [
            (
                "p",
                "Buying AI does not transfer accountability: {org} remains responsible "
                "as deployer, so every AI product, and every AI feature added to an "
                "existing product, goes through Procurement, the AI Governance Office "
                "and the CISO before purchase or activation.",
            ),
            (
                "p",
                "**Due diligence before contract** covers what the AI does and on which "
                "model; where data is hosted and processed; whether company data is used "
                "for training; security certifications (for example ISO/IEC 27001, SOC "
                "2, ISO/IEC 42001); sub-processors; incident history; and the vendor's "
                "own AI governance.",
            ),
            ("p", "**Minimum contract terms:**"),
            (
                "ul",
                [
                    "no use of {org} data, prompts or outputs to train or improve vendor "
                    "models without written consent;",
                    "data location, retention and deletion on exit;",
                    "notification of security incidents and material model changes within "
                    "agreed timeframes;",
                    "audit and information rights;",
                    "confidentiality and protection of {org}'s IP;",
                    "clear ownership of outputs;",
                    "compliance with the AI, privacy and cybersecurity laws applicable to "
                    "the {org} entity.",
                ],
            ),
            (
                "p",
                "**Existing software.** When a current supplier (office suite, developer "
                "tools, CRM, HR and collaboration tools) enables new AI features, the "
                "system owner must register them and keep them switched off until "
                "approved.",
            ),
            (
                "p",
                "**{org} as a provider.** Where {org} supplies AI inside its own "
                "products or services (for example, AI features in software sold to "
                "customers), it acts as provider and must meet the documentation, "
                "transparency and conformity duties for that market.",
            ),
        ],
    },
    {
        "id": "entity-requirements",
        "title": "12. Business-specific requirements",
        "iso": "4.1 · 4.2 · 6.1",
        "blocks": [
            (
                "p",
                "The same policy applies everywhere, but the main risks differ by "
                "business and by country. Each Business AI Lead must address the points "
                "below in the local register within 6 months of approval.",
            ),
            (
                "table",
                ["Area", "Likely AI uses", "Key risks", "Specific requirements"],
                [
                    [
                        "Core business (technology)",
                        "Coding assistants; AI features in products; support automation; "
                        "analytics; security operations",
                        "Vulnerable or licensed code entering products; leakage of customer "
                        "data or code; harmful AI features in products",
                        "AI-written code is reviewed and scanned before merge; product AI "
                        "features follow this lifecycle as provider; customer data is never "
                        "used to train models without consent",
                    ],
                    [
                        "China (CN)",
                        "AI built, bought or used in China, or affecting people there",
                        "Algorithm filing and content rules; limits on data export",
                        "File algorithms and generative AI services with the CAC where "
                        "required; label AI-generated content (from 1 September 2025); "
                        "security assessment or standard contract for cross-border data "
                        "transfers; content controls for public-facing generative AI",
                    ],
                    [
                        "Group functions (HR, finance, procurement, IT, legal)",
                        "HR screening; spend analytics; contract review; IT service desk bots",
                        "Discrimination in hiring; incorrect financial or legal conclusions",
                        "HR AI is High-risk; AI in financial reporting or legal advice needs "
                        "reviewer sign-off; no AI-only hiring or dismissal decisions",
                    ],
                ],
            ),
            (
                "p",
                "**Regulatory watch.** No draft or phasing-in AI laws are tracked for "
                "these regions today. iso42001ready tracks these changes and the policy owner "
                "updates this policy within 90 days of a material change.",
            ),
        ],
    },
    {
        "id": "oversight",
        "title": "13. Oversight, incidents, training and compliance",
        "iso": "7.2 · 7.3 · 9.1 · 9.2 · 10.2 · A.8",
        "blocks": [
            (
                "p",
                "**Transparency.** People are told when they are interacting with an AI "
                "system or receiving AI-generated content, unless it is obvious. "
                "Customer-facing AI identifies itself. AI-generated images, audio and "
                "video are labelled.",
            ),
            (
                "p",
                "**Human oversight.** High-risk systems use human-in-the-loop; "
                "Limited-risk systems use at least human-on-the-loop. Every AI system "
                "has a documented way to override or stop it, and a manual fallback.",
            ),
            (
                "p",
                "**AI incidents.** Anyone who suspects an AI incident (data entered into "
                "the wrong tool, a harmful or wrong output that was acted on, an agent "
                "acting unexpectedly) reports it within 24 hours through the IT service "
                "desk or the security incident channel. The CISO and AI Owner contain "
                "it; the DPO assesses whether regulator or data-subject notification is "
                "required under {privacy_law}; the AIGC reviews root cause. Reporting in "
                "good faith is never penalised.",
            ),
            ("p", "**Training and AI literacy.**"),
            (
                "ul",
                [
                    "All staff complete AI awareness training within 3 months of approval "
                    "or joining, then annually.",
                    "Users of Limited- and High-risk systems, AI Owners and developers "
                    "complete role-specific training.",
                    "Board and executive members receive an annual AI risk briefing.",
                ],
            ),
            (
                "p",
                "**Metrics reported to the AIGC each quarter:** registered use cases by "
                "tier and entity; approvals and exceptions; shadow-AI detections; "
                "incidents; training completion; overdue reviews.",
            ),
            (
                "p",
                "**Compliance and audit.** Internal Audit includes AI governance in its "
                "risk-based plan. {org} aims to align its AI management system with "
                "ISO/IEC 42001 within {iso_months} months of approval and may seek "
                "certification.",
            ),
            (
                "p",
                "**Exceptions.** Requests go to the AI Governance Office with a business "
                "case, risk assessment and compensating controls. Only the AIGC may "
                "grant an exception, for no longer than 12 months. Prohibited uses "
                "cannot be excepted.",
            ),
            (
                "p",
                "**Breaches.** Breaches of this policy may lead to disciplinary action "
                "under each entity's employment rules and local law, up to termination, "
                "and to contract remedies for third parties.",
            ),
            (
                "p",
                "**Review.** The policy owner reviews this policy at least annually and "
                "after any significant incident, acquisition or regulatory change.",
            ),
        ],
    },
    {
        "id": "annex-a",
        "title": "Annex A – AI Use Case Register",
        "iso": "A.4.2 · A.6.2",
        "blocks": [
            (
                "table",
                [
                    "ID",
                    "Entity",
                    "Use case",
                    "AI Owner",
                    "Tool / model / vendor",
                    "Data classes",
                    "Tier",
                    "Approver and date",
                    "Next review",
                    "Status",
                ],
                [
                    [
                        "AI-CN-001",
                        "{org}",
                        "CV Screening Assistant",
                        "Named in iso42001ready",
                        "Recorded in iso42001ready",
                        "Restricted (personal data)",
                        "Limited",
                        "Business AI Lead",
                        "Annually",
                        "Registered",
                    ]
                ],
            ),
            (
                "p",
                "Generated from the AI systems registered in iso42001ready. The live register "
                "is kept in iso42001ready.",
            ),
        ],
    },
    {
        "id": "annex-b",
        "title": "Annex B – Approved AI Tools List",
        "iso": "A.4.4 · A.10.3",
        "blocks": [
            (
                "p",
                "No AI tools are approved yet. The AI Governance Office adds each tool "
                "here when it is approved.",
            ),
            ("p", "Any tool not in Annex B is not approved."),
        ],
    },
    {
        "id": "annex-c",
        "title": "Annex C – Regulatory and standards references",
        "iso": "4.2 · A.2.3",
        "blocks": [
            (
                "table",
                ["Reference", "Applies to"],
                [
                    [
                        "Interim Measures for Generative AI Services; algorithm recommendation "
                        "and deep synthesis rules; AI content labelling measures",
                        "{org}",
                    ],
                    ["PIPL; Cybersecurity Law; Data Security Law", "{org}"],
                    [
                        "ISO/IEC 42001, ISO/IEC 23894, ISO/IEC 27001",
                        "Whole organisation (good practice)",
                    ],
                ],
            )
        ],
    },
]
