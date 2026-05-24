"""Render a Tester review PDF from the LLM's structured findings."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from PIL import Image as PILImage
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    Image,
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

NAVY = HexColor("#0F2A4A")
ACCENT = HexColor("#2563EB")
RED = HexColor("#B91C1C")
AMBER = HexColor("#B45309")
GREEN = HexColor("#15803D")
GREY = HexColor("#475569")
LIGHT = HexColor("#F1F5F9")
RED_BG = HexColor("#FEE2E2")
AMB_BG = HexColor("#FEF3C7")
GRN_BG = HexColor("#DCFCE7")

_styles_cache: dict | None = None


def _styles():
    global _styles_cache
    if _styles_cache is not None:
        return _styles_cache
    s = getSampleStyleSheet()
    s.add(ParagraphStyle(name="Title1", parent=s["Title"],
                         fontName="Helvetica-Bold", fontSize=26, leading=30,
                         textColor=NAVY, spaceAfter=8, alignment=TA_LEFT))
    s.add(ParagraphStyle(name="Subtitle1", parent=s["Normal"],
                         fontName="Helvetica", fontSize=12, leading=15,
                         textColor=GREY, spaceAfter=20))
    s.add(ParagraphStyle(name="H2x", parent=s["Heading2"],
                         fontName="Helvetica-Bold", fontSize=13, leading=16,
                         textColor=NAVY, spaceBefore=10, spaceAfter=6))
    s.add(ParagraphStyle(name="H3x", parent=s["Heading3"],
                         fontName="Helvetica-Bold", fontSize=11, leading=14,
                         textColor=NAVY, spaceBefore=8, spaceAfter=4))
    s.add(ParagraphStyle(name="Bodyx", parent=s["BodyText"],
                         fontName="Helvetica", fontSize=10.5, leading=15,
                         textColor=black, spaceAfter=6))
    s.add(ParagraphStyle(name="BulletItem", parent=s["BodyText"],
                         fontName="Helvetica", fontSize=10.5, leading=15,
                         textColor=black, leftIndent=14, bulletIndent=2, spaceAfter=4))
    s.add(ParagraphStyle(name="CellBody", parent=s["BodyText"],
                         fontName="Helvetica", fontSize=9, leading=12,
                         textColor=black, spaceAfter=0, wordWrap="CJK"))
    s.add(ParagraphStyle(name="CellBodyBold", parent=s["BodyText"],
                         fontName="Helvetica-Bold", fontSize=9, leading=12,
                         textColor=NAVY, spaceAfter=0, wordWrap="CJK"))
    # Header-row text — white on NAVY. A separate style is required because
    # Paragraph carries its own color and ignores the table's TEXTCOLOR cmd.
    s.add(ParagraphStyle(name="CellHeader", parent=s["BodyText"],
                         fontName="Helvetica-Bold", fontSize=9, leading=12,
                         textColor=white, spaceAfter=0, wordWrap="CJK"))
    s.add(ParagraphStyle(name="Caption", parent=s["Normal"],
                         fontName="Helvetica-Oblique", fontSize=9, leading=11,
                         textColor=GREY, spaceAfter=10, alignment=TA_CENTER))
    s.add(ParagraphStyle(name="Evidence", parent=s["Normal"],
                         fontName="Courier", fontSize=8.5, leading=11,
                         textColor=HexColor("#1E293B"),
                         backColor=LIGHT, borderPadding=6, spaceAfter=8))
    _styles_cache = s
    return s


def _heading_bar(text: str, color):
    s = _styles()
    return Table(
        [[Paragraph(f'<font color="white"><b>{text}</b></font>', s["H2x"])]],
        colWidths=[16 * cm],
        style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), color),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]),
    )


def _bullets(items: list[str]):
    s = _styles()
    safe = [i for i in items if i]
    if not safe:
        return Paragraph("<i>(none)</i>", s["Bodyx"])
    return ListFlowable(
        [ListItem(Paragraph(t, s["BulletItem"]), leftIndent=14) for t in safe],
        bulletType="bullet", start="•", bulletFontSize=10.5,
    )


def _fit_image(path: Path, max_w_cm: float = 15.5, max_h_cm: float = 18.0):
    with PILImage.open(path) as im:
        w, h = im.size
    ratio = min((max_w_cm * cm) / w, (max_h_cm * cm) / h)
    return Image(str(path), width=w * ratio, height=h * ratio)


def _screenshot(path: Path, caption: str):
    s = _styles()
    return KeepTogether([
        _fit_image(path),
        Spacer(1, 4),
        Paragraph(caption, s["Caption"]),
    ])


def _esc(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _cell(text: str, bold: bool = False) -> Paragraph:
    """Cell content as a Paragraph so ReportLab wraps within the column width."""
    style_name = "CellBodyBold" if bold else "CellBody"
    return Paragraph(_esc(text) if text else "&nbsp;", _styles()[style_name])


def _hcell(text: str) -> Paragraph:
    """Header-row cell — white text for navy-background headers."""
    return Paragraph(_esc(text) if text else "&nbsp;", _styles()["CellHeader"])


def _cell_html(html: str) -> Paragraph:
    """Cell content with safe pre-built HTML (e.g. bullet lists)."""
    return Paragraph(html, _styles()["CellBody"])


def _findings_section(story, title: str, color, items: list[dict]):
    if not items:
        return
    story.append(_heading_bar(title, color))
    story.append(Spacer(1, 8))
    s = _styles()
    for it in items:
        story.append(Paragraph(_esc(it.get("title", "Untitled")), s["H3x"]))
        if it.get("detail"):
            story.append(Paragraph(_esc(it["detail"]), s["Bodyx"]))
        if it.get("evidence"):
            story.append(Paragraph(f"<i>Evidence:</i> {_esc(it['evidence'])}", s["Bodyx"]))
        if it.get("fix"):
            story.append(Paragraph(f"<b>Fix:</b> {_esc(it['fix'])}", s["Bodyx"]))
        story.append(Spacer(1, 6))


STATUS_STYLE = {
    "PASS":       (GRN_BG, GREEN),
    "PARTIAL":    (AMB_BG, AMBER),
    "FAIL":       (RED_BG, RED),
    "NOT TESTED": (LIGHT, GREY),
}


def _scoreboard_table(rows: list[dict]) -> Table:
    if not rows:
        return Paragraph("<i>(no items)</i>", _styles()["Bodyx"])
    data = [[_hcell("Item"), _hcell("Status"), _hcell("Notes")]]
    for r in rows:
        data.append([
            _cell(r.get("item", "")),
            r.get("status", "NOT TESTED"),  # short string — keep flat so badge styling applies
            _cell(r.get("notes", "")),
        ])
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("GRID", (0, 0), (-1, -1), 0.25, HexColor("#CBD5E1")),
        ("ALIGN", (1, 1), (1, -1), "CENTER"),
        ("VALIGN", (1, 1), (1, -1), "MIDDLE"),
    ]
    for i, r in enumerate(rows, start=1):
        status = (r.get("status") or "NOT TESTED").upper()
        if status not in STATUS_STYLE:
            status = "NOT TESTED"
        bg, fg = STATUS_STYLE[status]
        style.append(("BACKGROUND", (1, i), (1, i), bg))
        style.append(("TEXTCOLOR", (1, i), (1, i), fg))
        style.append(("FONT", (1, i), (1, i), "Helvetica-Bold", 9))
    return Table(data, colWidths=[5.0 * cm, 2.4 * cm, 8.6 * cm], style=TableStyle(style))


def _roadmap_table(rows: list[dict]) -> Table:
    if not rows:
        return Paragraph("<i>(none)</i>", _styles()["Bodyx"])
    data = [[_hcell("Priority"), _hcell("Theme"), _hcell("Items")]]
    for r in rows:
        items_html = "<br/>".join(f"• {_esc(i)}" for i in (r.get("items") or []))
        data.append([
            _cell(r.get("priority", ""), bold=True),
            _cell(r.get("theme", "")),
            _cell_html(items_html) if items_html else _cell(""),
        ])
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("GRID", (0, 0), (-1, -1), 0.25, HexColor("#CBD5E1")),
    ]
    priority_bg = {"P0": RED_BG, "P1": AMB_BG, "P2": HexColor("#DBEAFE")}
    for i, r in enumerate(rows, start=1):
        bg = priority_bg.get((r.get("priority") or "").upper())
        if bg:
            style.append(("BACKGROUND", (0, i), (-1, i), bg))
    return Table(data, colWidths=[2.2 * cm, 3.6 * cm, 10.2 * cm], style=TableStyle(style))


def _role_summary_table(roles: list[dict]) -> Table | None:
    if not roles:
        return None
    data = [[
        _hcell("Role"), _hcell("Sidebar items"),
        _hcell("OK"), _hcell("Blocked"), _hcell("Empty"),
        _hcell("Hidden"), _hcell("Errors"),
    ]]
    for r in roles:
        sidebar_n = len(r.get("sidebar", []))
        statuses: dict[str, int] = {}
        hidden = 0
        for rt in r.get("routes", []):
            st = rt.get("status", "?")
            statuses[st] = statuses.get(st, 0) + 1
            if st == "ok" and not rt.get("in_sidebar"):
                hidden += 1
        data.append([
            _cell(r.get("label", "?")),
            str(sidebar_n),
            str(statuses.get("ok", 0)),
            str(statuses.get("blocked", 0)),
            str(statuses.get("empty", 0)),
            str(hidden),
            str(statuses.get("error", 0)),
        ])
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("FONT", (1, 1), (-1, -1), "Helvetica", 9),
        ("ALIGN", (1, 1), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.25, HexColor("#CBD5E1")),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    return Table(data, colWidths=[4.0 * cm, 2.6 * cm, 1.5 * cm, 1.8 * cm, 1.6 * cm, 1.6 * cm, 1.6 * cm],
                 style=TableStyle(style))


def build_pdf(out_path: Path, *, title: str, target_url: str, brief: str,
              test_notes: str = "",
              capture_summary: dict, findings: dict, job_dir: Path) -> Path:
    s = _styles()
    story = []

    # Cover
    story.append(Paragraph(f"{_esc(title)} — Platform Review", s["Title1"]))
    story.append(Paragraph(
        f"Independent role-by-role walk-through of <b>{_esc(target_url)}</b>. "
        "Generated by tester.mandazi.online — Playwright capture + Claude analysis.",
        s["Subtitle1"]
    ))
    meta_rows = [
        [_cell("Generated", bold=True),    _cell(datetime.now(timezone.utc).strftime("%d %B %Y, %H:%M UTC"))],
        [_cell("Target", bold=True),       _cell(target_url)],
        [_cell("Roles tested", bold=True), _cell(", ".join(r.get("label", "?") for r in capture_summary.get("roles", [])))],
        [_cell("Routes", bold=True),       _cell(str(len(capture_summary.get("all_routes", []))))],
    ]
    meta = Table(
        meta_rows,
        colWidths=[3.5 * cm, 12.5 * cm],
        style=TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), LIGHT),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, HexColor("#CBD5E1")),
        ]),
    )
    story.append(meta)
    story.append(Spacer(1, 12))

    # Free-text fields live outside the meta table so they can split across pages.
    story.append(Paragraph("Brief", s["H3x"]))
    for para in (brief or "(none provided)").split("\n\n"):
        if para.strip():
            story.append(Paragraph(_esc(para.strip()), s["Bodyx"]))
    if test_notes:
        story.append(Spacer(1, 6))
        story.append(Paragraph("This run", s["H3x"]))
        for para in test_notes.split("\n\n"):
            if para.strip():
                story.append(Paragraph(_esc(para.strip()), s["Bodyx"]))
    story.append(Spacer(1, 12))

    # Executive summary
    story.append(_heading_bar("EXECUTIVE SUMMARY", NAVY))
    story.append(Spacer(1, 8))
    exec_summary = findings.get("executive_summary") or "(no summary provided)"
    for para in exec_summary.split("\n\n"):
        if para.strip():
            story.append(Paragraph(_esc(para.strip()), s["Bodyx"]))

    # Role summary stats
    role_tbl = _role_summary_table(capture_summary.get("roles", []))
    if role_tbl is not None:
        story.append(Spacer(1, 12))
        story.append(Paragraph("Per-role access matrix", s["H3x"]))
        story.append(role_tbl)

    story.append(PageBreak())

    # Scoreboard
    story.append(_heading_bar("SCOREBOARD", NAVY))
    story.append(Spacer(1, 8))
    story.append(_scoreboard_table(findings.get("scoreboard", [])))

    # Good
    story.append(Spacer(1, 14))
    story.append(_heading_bar("WHAT'S GOOD", GREEN))
    story.append(Spacer(1, 8))
    story.append(_bullets([_esc(b) for b in findings.get("good", [])]))

    story.append(PageBreak())

    # Findings
    _findings_section(story, "P0 — FIX BEFORE EXTERNAL USE", RED, findings.get("p0_findings", []))
    _findings_section(story, "P1 — FIX BEFORE PAID PILOT", AMBER, findings.get("p1_findings", []))
    _findings_section(story, "P2 — POLISH", ACCENT, findings.get("p2_findings", []))

    # Missing
    story.append(_heading_bar("WHAT'S MISSING", AMBER))
    story.append(Spacer(1, 8))
    story.append(_bullets([_esc(b) for b in findings.get("missing", [])]))

    story.append(PageBreak())

    # Roadmap
    story.append(_heading_bar("ROADMAP", ACCENT))
    story.append(Spacer(1, 8))
    story.append(_roadmap_table(findings.get("roadmap", [])))

    # Closing
    story.append(Spacer(1, 16))
    story.append(_heading_bar("CLOSING", NAVY))
    story.append(Spacer(1, 8))
    closing = findings.get("closing", "")
    if closing:
        story.append(Paragraph(_esc(closing), s["Bodyx"]))

    # Appendix: per-role screenshots (login landing for each)
    story.append(PageBreak())
    story.append(_heading_bar("APPENDIX — SCREENSHOTS", NAVY))
    story.append(Spacer(1, 8))
    for idx, role in enumerate(capture_summary.get("roles", [])):
        label = role.get("label", f"role-{idx}")
        role_dir_name = f"role-{idx:02d}-" + _slug_for_dir(label)
        landing = job_dir / role_dir_name / "screenshots" / "00-after-login.png"
        if landing.exists():
            story.append(Paragraph(f"{label} — landing page", s["H3x"]))
            try:
                story.append(_screenshot(landing, f"{label} ({role.get('username','')})"))
            except Exception as e:
                story.append(Paragraph(f"[could not embed screenshot: {e}]", s["Bodyx"]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(GREY)
        canvas.drawString(2 * cm, 1.2 * cm, f"{title} — generated by tester.mandazi.online")
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(out_path), pagesize=A4,
        leftMargin=2 * cm, rightMargin=2 * cm,
        topMargin=2 * cm, bottomMargin=2 * cm,
        title=f"{title} Platform Review", author="Tester",
    )
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out_path


def _slug_for_dir(text: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "page"
