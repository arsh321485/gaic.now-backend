"""
Documents opened from Teams cards: the AI policy (web page and Word), the full
compliance report and the ISO/IEC 42001 Statement of Applicability.

Cards link to them with signed, expiring URLs (one organisation and one document per
link), so a link only ever shows the organisation it was made for.
"""

import html
import io
import re

from django.conf import settings
from django.core import signing
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import policy, regulations, store
from .models import TeamsWorkspace

SALT = "gaic.now.teams.documents"
LINK_DAYS = 30
KINDS = ("policy", "policy-docx", "report", "soa", "register", "deadlines")


def url_for(tenant_id, kind):
    token = signing.dumps({"t": tenant_id, "k": kind}, salt=SALT, compress=True)
    return f"{settings.BACKEND_URL}/api/v1/teams/docs/{token}/"


def open_action(title, tenant_id, kind):
    """A card button that opens the document in the browser."""
    return {"type": "Action.OpenUrl", "title": title, "url": url_for(tenant_id, kind)}


# --- the web pages ----------------------------------------------------------------------

STYLE = """
:root{--ink:#0d1433;--sub:#5b6280;--line:#e3e6f0;--brand:#2140ff;--soft:#f4f6ff;--bg:#fff}
@media (prefers-color-scheme:dark){:root{--ink:#eef0ff;--sub:#a5abc8;--line:#2b3150;
--brand:#8c9dff;--soft:#161b33;--bg:#0b0f22}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:16px/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.page{max-width:960px;margin:0 auto;padding:32px 16px 64px}
.cover{border-bottom:3px solid var(--brand);padding-bottom:20px;margin-bottom:28px}
.k{color:var(--sub);font-size:14px}.o{font-size:20px;font-weight:600}
h1{font-size:32px;margin:8px 0}h2{font-size:22px;margin:36px 0 12px}
h3{font-size:17px;margin:20px 0 8px}.iso{display:inline-block;margin-left:10px;
font-size:12px;font-weight:500;color:var(--brand);background:var(--soft);
border-radius:999px;padding:2px 10px;vertical-align:middle}
.tw{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px;margin:12px 0}
th,td{border:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}
th{background:var(--soft)}.note,.foot{color:var(--sub);font-size:13px}
.foot{margin-top:40px;border-top:1px solid var(--line);padding-top:16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.tile{background:var(--soft);border-radius:12px;padding:14px}.tile b{display:block;
font-size:28px;color:var(--brand)}.edited{color:var(--sub);font-size:12px}
@media print{.page{padding:0}}
"""


def _inline(text):
    """Escape text and turn **bold** into <b>."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text))


def _table(head, rows):
    cells = "".join(f"<th>{_inline(h)}</th>" for h in head)
    body = "".join(
        "<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>" for row in rows
    )
    return (
        f'<div class="tw"><table><thead><tr>{cells}</tr></thead><tbody>{body}</tbody></table></div>'
    )


def _page(title, cover, main):
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{STYLE}</style></head><body>"
        f'<div class="page"><header class="cover">{cover}</header><main>{main}</main>'
        '<div class="foot">Prepared with iso42001ready · AI compliance, certification-ready. '
        "iso42001ready is not legal advice.</div></div></body></html>"
    )


def _blocks_html(blocks):
    parts = []
    for block in blocks:
        kind = block[0]
        if kind == "p":
            parts.append(f"<p>{_inline(block[1])}</p>")
        elif kind == "note":
            parts.append(f'<p class="note">{_inline(block[1])}</p>')
        elif kind == "h3":
            parts.append(f"<h3>{_inline(block[1])}</h3>")
        elif kind in ("ul", "ol", "levels"):
            tag = "ul" if kind == "ul" else "ol"
            items = "".join(f"<li>{_inline(item)}</li>" for item in block[1])
            parts.append(f"<{tag}>{items}</{tag}>")
        elif kind == "table":
            parts.append(_table(block[1], block[2]))
    return "".join(parts)


def _organisation(tenant_id):
    return store.workspace_data(tenant_id)


def _details(saved):
    return {**(saved.get("signup") or {}), **(saved.get("setup") or {})}


def policy_html(tenant_id):
    saved = _organisation(tenant_id)
    details = _details(saved)
    sections = policy.build(details, saved.get("systems", []), saved.get("policy_edits"))
    org = details.get("org") or "Your organisation"
    approved = saved.get("policy_approved")
    state = (
        f"Approved by {html.escape(approved['approver'])} on {approved['at'][:10]}"
        if approved
        else "Draft for approval"
    )
    cover = (
        f'<div class="k">Policy {html.escape(policy.policy_id(org))} · {state}</div>'
        f'<h1>AI Governance Policy</h1><div class="o">{html.escape(org)}</div>'
        f'<div class="k">Aligned to ISO/IEC 42001 · prepared with iso42001ready on '
        f"{timezone.localdate():%Y-%m-%d}</div>"
    )
    toc = "".join(f'<li><a href="#{s["id"]}">{_inline(s["title"])}</a></li>' for s in sections)
    main = f"<h2>Contents</h2><ol>{toc}</ol>" + "".join(
        f'<section id="{s["id"]}"><h2>{_inline(s["title"])}'
        f'<span class="iso">ISO 42001 {html.escape(s["iso"])}</span></h2>'
        + ('<p class="edited">Edited in iso42001ready</p>' if s["edited"] else "")
        + _blocks_html(s["blocks"])
        + "</section>"
        for s in sections
    )
    return _page(f"AI Governance Policy · {org}", cover, main)


def policy_docx(tenant_id):
    """The policy as a Word document (bytes)."""
    from docx import Document

    saved = _organisation(tenant_id)
    details = _details(saved)
    sections = policy.build(details, saved.get("systems", []), saved.get("policy_edits"))
    org = details.get("org") or "Your organisation"
    doc = Document()
    doc.add_heading("AI Governance Policy", 0)
    doc.add_paragraph(f"{org} · Policy {policy.policy_id(org)}")

    def runs(paragraph, text):
        for n, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
            if part:
                paragraph.add_run(part).bold = n % 2 == 1

    for section in sections:
        doc.add_heading(f"{section['title']}  (ISO 42001 {section['iso']})", 1)
        for block in section["blocks"]:
            kind = block[0]
            if kind in ("p", "note"):
                runs(doc.add_paragraph(), block[1])
            elif kind == "h3":
                doc.add_heading(block[1].replace("**", ""), 2)
            elif kind in ("ul", "ol", "levels"):
                style = "List Bullet" if kind == "ul" else "List Number"
                for item in block[1]:
                    runs(doc.add_paragraph(style=style), item)
            elif kind == "table":
                table = doc.add_table(rows=1, cols=len(block[1]))
                table.style = "Table Grid"
                for cell, head in zip(table.rows[0].cells, block[1], strict=True):
                    cell.text = head
                for row in block[2]:
                    for cell, value in zip(table.add_row().cells, row, strict=False):
                        runs(cell.paragraphs[0], value)
    doc.add_paragraph("Prepared with iso42001ready. iso42001ready is not legal advice.")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _state(tenant_id, saved):
    details = _details(saved)
    return {
        "tenant": tenant_id,
        "org": details.get("org", ""),
        "regions": details.get("regions", []),
    }


def report_html(tenant_id):
    from . import onboarding

    saved = _organisation(tenant_id)
    state = _state(tenant_id, saved)
    report = onboarding._compliance(state)
    org = state["org"] or "Your organisation"
    iso_percent, _ = report["iso"]
    cover = (
        f'<div class="k">Compliance report · generated {timezone.now():%Y-%m-%d %H:%M} UTC</div>'
        f"<h1>{report['percent']}% compliant</h1>"
        f'<div class="o">{html.escape(org)} · {onboarding._level(report["percent"])}</div>'
    )
    tiles = "".join(
        f'<div class="tile"><b>{n}</b>{label}</div>'
        for n, label in [
            (report["systems"], "AI systems"),
            (report["high_risk"], "High-risk systems"),
            (len(report["by_law"]), "Regulations in scope"),
            (len(report["open"]), "Open gaps"),
            (f"{iso_percent}%", "ISO/IEC 42001 readiness"),
        ]
    )
    by_law = []
    for name, percent in report["by_law"]:
        law = next((x for x in regulations.REGULATIONS if x["name"] == name), None)
        status = " ".join(regulations.STATUS[law["status"]]) if law else "🤝 Voluntary"
        regulator = law["regulator"] if law else "ISO/IEC (certifiable standard)"
        by_law.append([name, regulator, status, f"{percent}%"])
    actions = [
        [f"{a['icon']} {a['name']} ({a['code']})", a["applies"], str(a["closes"])]
        for a in report["open"]
    ]
    areas = [[name, f"{percent}%"] for name, percent in report["all_areas"]]
    main = (
        f'<div class="tiles">{tiles}</div>'
        "<h2>🌍 Compliance by regulation</h2>"
        + _table(["Regulation", "Regulator", "Status", "Score"], by_law)
        + "<h2>🧭 Compliance by control domain</h2>"
        + _table(["Domain", "Score"], areas)
        + "<h2>🎯 Open gaps, best first</h2>"
        + (
            _table(["Control", "Applies to", "Obligations closed"], actions)
            if actions
            else "<p>No open gaps. Every applicable control has evidence.</p>"
        )
    )
    return _page(f"iso42001ready Compliance Report – {org}", cover, main)


def soa_html(tenant_id):
    from . import onboarding

    saved = _organisation(tenant_id)
    state = _state(tenant_id, saved)
    evidence = onboarding._evidence(state)
    scores = onboarding._control_scores(evidence)
    percent, items = onboarding._iso_readiness(scores)
    org = state["org"] or "Your organisation"
    rows = []
    for ref, title, item_percent in items:
        codes = regulations.ISO_CONTROLS[ref]
        applicable = any(scores.get(code, 0.0) is not None for code in codes)
        status = (
            "✅ in place" if item_percent >= 80 else "🟨 partly" if item_percent else "❌ missing"
        )
        laws = sorted(
            {
                law["name"]
                for law in regulations.REGULATIONS
                for o in law["obligations"]
                if regulations.ISO_TO_CONTROL.get(o[2]) in codes
            }
        )
        rows.append(
            [
                ref,
                title,
                "Applicable" if applicable else "Not applicable",
                status if applicable else "–",
                ", ".join(codes),
                ", ".join(laws),
            ]
        )
    cover = (
        '<div class="k">ISO/IEC 42001 Statement of Applicability · not legal or '
        "certification advice</div>"
        f"<h1>{percent}% ready</h1>"
        f'<div class="o">{html.escape(org)} · {onboarding._readiness(percent)}</div>'
        f'<div class="k">Generated by iso42001ready on {timezone.localdate():%Y-%m-%d}</div>'
    )
    main = (
        "<h2>Management system clauses and Annex A controls</h2>"
        + _table(
            [
                "Clause",
                "Requirement",
                "Applicability",
                "Status",
                "iso42001ready controls",
                "Also required by",
            ],
            rows,
        )
        + '<p class="note">Estimate from the evidence recorded in iso42001ready. Certification is '
        "granted by an accredited body.</p>"
    )
    return _page(f"ISO/IEC 42001 readiness · {org}", cover, main)


# --- the view ---------------------------------------------------------------------------


# --- files: the AI system register (CSV) and the deadlines (calendar) ------------------


def _csv_cell(value):
    """A CSV cell; a leading = + - @ would run as a formula in Excel, so it is quoted."""
    text = str(value if value is not None else "")
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    return '"' + text.replace('"', '""') + '"'


def register_csv(tenant_id):
    from . import onboarding

    state = onboarding._rehydrate({"tenant": tenant_id})
    roles = {"deployer": "User", "provider": "Builder", "both": "Builder and user"}
    places = dict(onboarding.SYSTEM_REGIONS)
    table = [
        [
            "System",
            "What it does",
            "Owner",
            "Role",
            "Used in",
            "Risk tier",
            "Compliant %",
            "Laws and frameworks",
            "Review",
        ]
    ]
    for system, percent, tier, review, _ in onboarding._register_rows(state):
        laws = regulations.laws_for(system.get("regions") or [])
        table.append(
            [
                system.get("name"),
                system.get("purpose"),
                system.get("owner_name"),
                roles.get(system.get("role"), ""),
                "; ".join(places.get(r, r).split(" ", 1)[-1] for r in system.get("regions") or []),
                tier,
                percent,
                "; ".join([*(law["name"] for law in laws), regulations.ISO_NAME]),
                onboarding.REVIEW_WORDS.get(review, ""),
            ]
        )
    return "\ufeff" + "\r\n".join(",".join(_csv_cell(c) for c in row) for row in table) + "\r\n"


def _ics_text(value):
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _ics_fold(line):
    """Calendar lines longer than 75 characters continue on the next line, indented."""
    parts = [line[:73]]
    rest = line[73:]
    while rest:
        parts.append(" " + rest[:72])
        rest = rest[72:]
    return "\r\n".join(parts)


def deadlines_ics(tenant_id):
    from datetime import date, timedelta

    from . import onboarding

    state = onboarding._rehydrate({"tenant": tenant_id})
    reminders = state.get("reminders") or []
    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//iso42001ready//Deadlines//EN"]
    for day, law, what in onboarding._dates_ahead(state):
        start = date.fromisoformat(day)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{law['code']}-{day}@iso42001ready",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
            f"DTEND;VALUE=DATE:{start + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_ics_text(law['name'] + ': ' + what)}",
        ]
        for days in reminders:
            lines += [
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_ics_text(law['name'])}",
                f"TRIGGER:-P{int(days)}D",
                "END:VALARM",
            ]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"


FILES = {
    "register": (register_csv, "text/csv; charset=utf-8", "ai-system-register.csv"),
    "deadlines": (deadlines_ics, "text/calendar; charset=utf-8", "iso42001ready-deadlines.ics"),
}
# When each file was last downloaded, on the organisation's TeamsSignup.
DOWNLOADED = {"register": "register_downloaded_at", "deadlines": "calendar_downloaded_at"}


@require_GET
def document(request, token):
    try:
        claim = signing.loads(token, salt=SALT, max_age=LINK_DAYS * 24 * 3600)
    except signing.SignatureExpired:
        return HttpResponse(
            "This link has expired. Press the button on the iso42001ready card again.", status=410
        )
    except signing.BadSignature:
        return HttpResponse("Not found.", status=404)
    tenant_id, kind = claim.get("t", ""), claim.get("k")
    from . import onboarding

    onboarding._forget()  # read this organisation afresh
    if kind not in KINDS or not TeamsWorkspace.objects.filter(tenant_id=tenant_id).exists():
        return HttpResponse("Not found.", status=404)
    if kind in FILES:
        make, content_type, filename = FILES[kind]
        response = HttpResponse(make(tenant_id), content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        from . import onboarding

        onboarding._track(tenant_id, onboarding.JOB, **{DOWNLOADED[kind]: timezone.now()})
    elif kind == "policy-docx":
        response = HttpResponse(
            policy_docx(tenant_id),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Content-Disposition"] = 'attachment; filename="ai-governance-policy.docx"'
    else:
        page = {"policy": policy_html, "report": report_html, "soa": soa_html}[kind]
        response = HttpResponse(page(tenant_id), content_type="text/html; charset=utf-8")
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex"
    return response
