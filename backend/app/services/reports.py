"""EA deliverables generated from the live repository.

Every report states its data basis: how many records are verified vs
unverified, and marks unverified information explicitly.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone

from ..ea import metamodel as mm
from . import analysis
from .repository import Repository, entity_dict

REPORT_TYPES = {
    "enterprise_assessment": ("Enterprise Architecture Assessment", ["summary", "completeness", "findings", "capabilities", "applications", "technology", "integrations", "information", "objectives", "roadmap"]),
    "executive_summary": ("Executive Summary", ["summary", "completeness", "findings_top", "objectives", "roadmap"]),
    "business_capability": ("Business Capability Assessment", ["summary", "capabilities", "findings_business"]),
    "application_inventory": ("Application Inventory", ["applications"]),
    "application_portfolio": ("Application Portfolio Analysis", ["summary", "portfolio", "time", "applications", "findings_application"]),
    "application_rationalization": ("Application Rationalization Report", ["portfolio", "time", "findings_application"]),
    "technology_inventory": ("Technology Inventory", ["technology"]),
    "technology_assessment": ("Technology Assessment", ["tech_summary", "technology", "findings_technology"]),
    "technology_rationalization": ("Technology Rationalization Report", ["tech_summary", "findings_technology"]),
    "information_assessment": ("Information Architecture Assessment", ["information", "findings_information"]),
    "integration_landscape": ("Integration Landscape", ["integrations", "findings_integration"]),
    "gap_analysis": ("Architecture Gap Analysis", ["findings", "capability_reference"]),
    "target_architecture": ("Target Architecture Document", ["objectives", "to_be", "roadmap"]),
    "transformation_roadmap": ("Transformation Roadmap", ["objectives", "roadmap"]),
}

CLASS_LABEL = {"confirmed_gap": "Confirmed gap", "potential_gap": "Potential gap", "benchmark_observation": "Industry benchmark",
               "missing_information": "Missing information", "ai_recommendation": "AI recommendation"}


def collect(repo: Repository, tenant_name: str, report_type: str) -> dict:
    if report_type not in REPORT_TYPES:
        raise ValueError("Unknown report type")
    title, sections = REPORT_TYPES[report_type]
    ov = analysis.overview(repo)
    fnds = analysis.findings(repo)
    apps = analysis.application_portfolio(repo)
    tech = analysis.technology_portfolio(repo)
    integ = analysis.integration_view(repo)
    info = analysis.information_view(repo)
    capmap = analysis.capability_map(repo)
    objectives = [entity_dict(e) for e in repo.find(entity_type="objective")]
    initiatives = [entity_dict(e) for e in repo.find(entity_type="initiative")]
    to_be = [entity_dict(e) for e in repo.find(state="to_be") if e.entity_type not in ("objective", "initiative")]
    return {"title": title, "type": report_type, "sections": sections, "tenant": tenant_name,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "overview": ov, "findings": fnds,
            "apps": apps, "tech": tech, "integ": integ, "info": info, "capmap": capmap,
            "objectives": objectives, "initiatives": initiatives, "to_be": to_be}


def _attr(e: dict, k: str) -> str:
    v = e.get("attributes", {}).get(k)
    return "" if v in (None, "") else str(v).replace("_", " ")


def _status(e: dict) -> str:
    return "Verified" if e.get("status") == "verified" else "UNVERIFIED (" + e.get("status", "").replace("_", " ") + ")"


def tables(d: dict) -> list[tuple[str, list[str], list[list[str]]]]:
    """Section → (heading, columns, rows). Shared by PDF, Excel and PowerPoint renderers."""
    out = []
    s = set(d["sections"])
    c = d["overview"]["counts"]
    if "summary" in s:
        out.append(("Key figures", ["Measure", "Value"], [
            ["Applications", c["applications"]], ["Business capabilities", c["business_capabilities"]],
            ["Technology components", c["technology_components"]], ["Integrations", c["integrations"]],
            ["Data entities", c["data_entities"]], ["Strategic objectives", c["objectives"]],
            ["Open gaps (findings)", c["open_gaps"]], ["Modernisation opportunities", c["modernization_opportunities"]],
            ["Verified records", c["verified"]], ["Unverified records", c["unverified"]]]))
    if "completeness" in s:
        comp = d["overview"]["completeness"]
        out.append(("Architecture completeness", ["Domain", "Records", "Attribute completeness", "Score"],
                    [[k.title(), v["records"], f"{round(v['completeness'] * 100)}%", f"{round(v['score'] * 100)}%"] for k, v in comp["domains"].items()]
                    + [["Overall", "", "", f"{round(comp['overall'] * 100)}%"]]))
    def fnd_rows(fs):
        return [[f["title"], CLASS_LABEL[f["classification"]], f["severity"], f"{int(f['confidence'] * 100)}%", f["explanation"],
                 f["recommendation"], ", ".join(e["name"] for e in f["evidence"][:6])] for f in fs]
    fcols = ["Finding", "Classification", "Severity", "Confidence", "Explanation", "Recommendation", "Evidence"]
    if "findings" in s:
        out.append(("Findings and gaps", fcols, fnd_rows(d["findings"])))
    if "findings_top" in s:
        out.append(("Top findings", fcols, fnd_rows(d["findings"][:8])))
    for dom in ("business", "application", "technology", "information", "integration"):
        if f"findings_{dom}" in s:
            out.append((f"{dom.title()} findings", fcols, fnd_rows([f for f in d["findings"] if f["domain"] == dom])))
    if "capabilities" in s:
        rows = []
        for l1 in d["capmap"]["tree"]:
            for ch in l1["children"]:
                rows.append([l1["name"], ch["name"], ", ".join(a["name"] for a in ch["applications"]) or "— none recorded —",
                             "Verified" if ch["status"] == "verified" else "Unverified"])
        out.append(("Business capability map", ["L1 capability", "Capability", "Supporting applications", "Status"], rows))
    if "capability_reference" in s:
        rows = [[r["l1"], ", ".join(r["not_captured"])] for r in d["capmap"]["reference_not_captured"]]
        out.append((f"Reference capabilities not yet captured ({d['capmap']['framework']})", ["Area", "Capabilities"], rows))
    if "applications" in s:
        out.append(("Application inventory", ["Application", "Category", "Vendor", "Deployment", "Criticality", "Lifecycle", "Business owner", "Status"],
                    [[a["name"], _attr(a, "category"), _attr(a, "vendor"), _attr(a, "deployment"), _attr(a, "criticality"),
                      (a.get("lifecycle") or "").replace("_", " "), _attr(a, "business_owner"), _status(a)] for a in d["apps"]["applications"]]))
    if "portfolio" in s:
        p = d["apps"]
        rows = [["By " + k.replace("by_", "").replace("_", " "), "; ".join(f"{kk}: {vv}" for kk, vv in v.items())]
                for k, v in p.items() if k.startswith("by_") and k != "by_capability"]
        out.append(("Portfolio distribution", ["Dimension", "Distribution"], rows))
    if "time" in s:
        out.append(("TIME assessment (suggestions require human approval)", ["Application", "Current", "Suggested", "Rationale"],
                    [[t["name"], t["current"] or "—", t["suggested"] or "insufficient data", t["rationale"]] for t in d["apps"]["time"]]))
    if "tech_summary" in s:
        t = d["tech"]
        out.append(("Technology summary", ["Measure", "Value"], [
            ["Technology components", t["total"]], ["End-of-life components", len(t["end_of_life"])],
            ["Database engines", t["standardization"]["database_engines"]], ["Operating systems", t["standardization"]["operating_systems"]],
            ["Cloud-hosted applications", t["cloud_vs_on_prem"]["cloud"]], ["On-premises applications", t["cloud_vs_on_prem"]["on_premises"]]]))
    if "technology" in s:
        out.append(("Technology inventory", ["Component", "Type", "Vendor", "Version", "Support status", "End of support", "Status"],
                    [[t["name"], mm.ENTITY_TYPES[t["entity_type"]].label, _attr(t, "vendor"), _attr(t, "version"),
                      t["support_status"].replace("_", " "), t["end_of_support"] or "", _status(t)] for t in d["tech"]["technologies"]]))
    if "integrations" in s:
        out.append(("Integration landscape", ["Source", "Target", "Type", "Protocol", "Frequency", "Status"],
                    [[i["source"], i["target"], i["type"].replace("_", " "), str(i.get("protocol", "")).replace("_", " "),
                      str(i.get("frequency", "")).replace("_", " "), i["status"]] for i in d["integ"]["integrations"]]))
    if "information" in s:
        out.append(("Data entities", ["Data entity", "System of record", "Owner", "Classification", "Status"],
                    [[x["name"], ", ".join(x["masters"]) or _attr(x, "master_system"), _attr(x, "data_owner"), _attr(x, "classification"), _status(x)]
                     for x in d["info"]["data_entities"]]))
    if "objectives" in s:
        out.append(("Strategic objectives (TO-BE)", ["Objective", "Theme", "Driver", "KPI", "Timeframe", "Status"],
                    [[o["name"], _attr(o, "theme"), _attr(o, "driver"), _attr(o, "kpi"), _attr(o, "timeframe"), _status(o)] for o in d["objectives"]]))
    if "to_be" in s:
        out.append(("Target-state elements", ["Element", "Type", "Status"],
                    [[e["name"], mm.ENTITY_TYPES[e["entity_type"]].label, _status(e)] for e in d["to_be"]]))
    if "roadmap" in s:
        rows = sorted(d["initiatives"], key=lambda i: (_attr(i, "phase") or "z", _attr(i, "priority")))
        out.append(("Transformation roadmap", ["Initiative", "Phase", "Horizon", "Priority", "Complexity", "Responsible", "Approval"],
                    [[i["name"], _attr(i, "phase"), _attr(i, "horizon"), _attr(i, "priority"), _attr(i, "complexity"),
                      _attr(i, "responsible"), _attr(i, "approval") or "draft"] for i in rows]))
    return out


def data_basis(d: dict) -> str:
    c = d["overview"]["counts"]
    return (f"Data basis: {c['total_records']} repository records, of which {c['verified']} are verified and "
            f"{c['unverified']} are unverified (proposed by AI, import or users and not yet validated). "
            f"Rows marked UNVERIFIED and all findings classified other than 'Confirmed gap' should be validated before decisions are taken.")


def executive_narrative(d: dict) -> list[str]:
    c = d["overview"]["counts"]
    comp = d["overview"]["completeness"]["overall"]
    fc = d["overview"]["findings_by_classification"]
    lines = [f"{d['tenant']}'s architecture repository currently describes {c['applications']} applications, "
             f"{c['business_capabilities']} business capabilities, {c['technology_components']} technology components and "
             f"{c['integrations']} integrations. Overall architecture completeness is {round(comp * 100)}%."]
    if d["findings"]:
        lines.append(f"The analysis produced {len(d['findings'])} findings: {fc.get('confirmed_gap', 0)} confirmed gaps, "
                     f"{fc.get('potential_gap', 0)} potential gaps, {fc.get('ai_recommendation', 0)} recommendations, "
                     f"{fc.get('benchmark_observation', 0)} industry benchmark observations and {fc.get('missing_information', 0)} missing-information items.")
        high = [f["title"] for f in d["findings"] if f["severity"] == "high"][:4]
        if high:
            lines.append("High-severity items: " + "; ".join(high) + ".")
    if d["objectives"]:
        lines.append("Strategic objectives captured: " + "; ".join(o["name"] for o in d["objectives"][:6]) + ".")
    return lines


# ------------------------------------------------------------------------- renderers

def render_pdf(d: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm as MM
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * MM, rightMargin=14 * MM, topMargin=14 * MM, bottomMargin=14 * MM,
                            title=f"{d['title']} — {d['tenant']}")
    ss = getSampleStyleSheet()
    navy = colors.HexColor("#0b1736")
    accent = colors.HexColor("#5b6cff")
    h1 = ParagraphStyle("h1", parent=ss["Title"], textColor=navy, alignment=0, fontSize=24, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=accent, spaceBefore=10)
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.5, leading=13)
    cell = ParagraphStyle("c", parent=ss["BodyText"], fontSize=7.5, leading=9.5)
    note = ParagraphStyle("n", parent=body, textColor=colors.HexColor("#8a4b00"), backColor=colors.HexColor("#fff4e0"), borderPadding=5)

    def esc(x):
        return str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story = [Paragraph(esc(d["title"]), h1),
             Paragraph(f"{esc(d['tenant'])} · generated {d['generated_at']} · Virtual Enterprise Architect", body), Spacer(1, 6),
             Paragraph(esc(data_basis(d)), note), Spacer(1, 8)]
    if "summary" in d["sections"] or "findings_top" in d["sections"]:
        story.append(Paragraph("Management summary", h2))
        for line in executive_narrative(d):
            story.append(Paragraph(esc(line), body))
    for heading, cols, rows in tables(d):
        story.append(Paragraph(esc(heading), h2))
        if not rows:
            story.append(Paragraph("No information recorded yet — this section will populate as discovery progresses.", body))
            continue
        data = [[Paragraph(f"<b>{esc(c)}</b>", cell) for c in cols]] + [[Paragraph(esc(v), cell) for v in r] for r in rows[:400]]
        width = doc.width / len(cols)
        t = Table(data, repeatRows=1, colWidths=[width] * len(cols))
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8ebff")),
                               ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c9cde0")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f8fc")])]))
        story.append(t)
    story += [PageBreak(), Paragraph("Appendix — method", h2), Paragraph(
        "Findings are produced by deterministic, documented rules over the repository (see the Analysis module). Each references "
        "evidence records and a classification. AI-inferred records (e.g. capability mappings from the product catalog) are proposed with "
        "reduced confidence and are never treated as verified until approved by a person.", body)]
    doc.build(story)
    return buf.getvalue()


def render_xlsx(d: dict, repo: Repository | None = None) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append([d["title"]])
    ws["A1"].font = Font(size=16, bold=True, color="0B1736")
    ws.append([f"{d['tenant']} · {d['generated_at']}"])
    ws.append([data_basis(d)])
    for line in executive_narrative(d):
        ws.append([line])
    ws.column_dimensions["A"].width = 140
    hdr_fill = PatternFill("solid", fgColor="E8EBFF")
    for heading, cols, rows in tables(d):
        name = heading[:28].replace("/", "-").replace("(", "").replace(")", "")
        sh = wb.create_sheet(name)
        sh.append(cols)
        for c in sh[1]:
            c.font, c.fill = Font(bold=True), hdr_fill
        for r in rows:
            sh.append([v if isinstance(v, (int, float)) else str(v) for v in r])
        for i, col in enumerate(cols, start=1):
            sh.column_dimensions[openpyxl.utils.get_column_letter(i)].width = min(60, max(14, len(col) + 4))
        for row in sh.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        sh.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_pptx(d: dict) -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    navy, accent, white = RGBColor(0x0B, 0x17, 0x36), RGBColor(0x5B, 0x6C, 0xFF), RGBColor(0xFF, 0xFF, 0xFF)
    blank = prs.slide_layouts[6]

    def slide(title: str):
        s = prs.slides.add_slide(blank)
        bg = s.background.fill
        bg.solid()
        bg.fore_color.rgb = navy
        tb = s.shapes.add_textbox(Inches(0.6), Inches(0.4), Inches(12), Inches(0.9)).text_frame
        tb.text = title
        tb.paragraphs[0].runs[0].font.size = Pt(30)
        tb.paragraphs[0].runs[0].font.bold = True
        tb.paragraphs[0].runs[0].font.color.rgb = white
        return s

    def bullets(s, lines, top=1.5, size=16):
        tf = s.shapes.add_textbox(Inches(0.7), Inches(top), Inches(12), Inches(5.5)).text_frame
        tf.word_wrap = True
        for i, line in enumerate(lines):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text = "• " + line
            p.runs[0].font.size = Pt(size)
            p.runs[0].font.color.rgb = RGBColor(0xDD, 0xE2, 0xFF)
            p.space_after = Pt(8)

    s = slide(d["title"])
    bullets(s, [d["tenant"], d["generated_at"], data_basis(d)], top=2.2, size=18)
    s = slide("Executive summary")
    bullets(s, executive_narrative(d))
    c = d["overview"]["counts"]
    s = slide("Architecture at a glance")
    metrics = [("Applications", c["applications"]), ("Capabilities", c["business_capabilities"]), ("Technology", c["technology_components"]),
               ("Integrations", c["integrations"]), ("Open gaps", c["open_gaps"]), ("Completeness", f"{round(d['overview']['completeness']['overall'] * 100)}%")]
    for i, (label, val) in enumerate(metrics):
        x = Inches(0.7 + (i % 3) * 4.1)
        y = Inches(1.7 + (i // 3) * 2.6)
        box = s.shapes.add_shape(1, x, y, Inches(3.8), Inches(2.2))
        box.fill.solid()
        box.fill.fore_color.rgb = RGBColor(0x15, 0x24, 0x52)
        box.line.color.rgb = accent
        tf = box.text_frame
        tf.text = str(val)
        tf.paragraphs[0].runs[0].font.size = Pt(44)
        tf.paragraphs[0].runs[0].font.bold = True
        tf.paragraphs[0].runs[0].font.color.rgb = white
        p = tf.add_paragraph()
        p.text = label
        p.runs[0].font.size = Pt(16)
        p.runs[0].font.color.rgb = RGBColor(0xA9, 0xB4, 0xFF)
    if d["findings"]:
        s = slide("Key findings")
        bullets(s, [f"[{CLASS_LABEL[f['classification']]} · {f['severity']}] {f['title']}" for f in d["findings"][:8]], size=15)
    if d["objectives"]:
        s = slide("Strategic objectives (target state)")
        bullets(s, [o["name"] + ("" if o["status"] == "verified" else "  (unverified)") for o in d["objectives"][:8]])
    if d["initiatives"]:
        s = slide("Transformation roadmap")
        by_phase: dict[str, list[str]] = {}
        for i in d["initiatives"]:
            by_phase.setdefault(_attr(i, "phase") or "unphased", []).append(i["name"])
        for col, (phase, names) in enumerate(sorted(by_phase.items())[:3]):
            tf = s.shapes.add_textbox(Inches(0.7 + col * 4.2), Inches(1.6), Inches(4), Inches(5.5)).text_frame
            tf.word_wrap = True
            tf.text = phase.replace("_", " ").title()
            tf.paragraphs[0].runs[0].font.size = Pt(20)
            tf.paragraphs[0].runs[0].font.color.rgb = accent
            for n in names[:8]:
                p = tf.add_paragraph()
                p.text = "• " + n
                p.runs[0].font.size = Pt(13)
                p.runs[0].font.color.rgb = white
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def render_csv(d: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    for heading, cols, rows in tables(d):
        w.writerow([f"# {heading}"])
        w.writerow(cols)
        w.writerows(rows)
        w.writerow([])
    return buf.getvalue().encode("utf-8-sig")


def repository_xlsx(repo: Repository) -> bytes:
    """Full repository export: one sheet per entity type + relationships."""
    import openpyxl
    from openpyxl.styles import Font

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    ents = repo.find(include_inactive=True)
    by_type: dict[str, list] = {}
    for e in ents:
        by_type.setdefault(e.entity_type, []).append(e)
    names = {e.id: e.name for e in ents}
    for t, lst in by_type.items():
        et = mm.ENTITY_TYPES[t]
        sh = wb.create_sheet(et.plural[:30])
        attr_names = [a.name for a in et.attrs]
        sh.append(["id", "name", "state", "status", "lifecycle", "confidence", "source", "version", "description"] + attr_names)
        for c in sh[1]:
            c.font = Font(bold=True)
        for e in lst:
            sh.append([e.id, e.name, e.state, e.status, e.lifecycle or "", e.confidence, e.source, e.version, e.description]
                      + [str(e.attributes.get(a, "")) for a in attr_names])
    sh = wb.create_sheet("Relationships")
    sh.append(["id", "source", "relationship", "target", "state", "status", "confidence", "attributes"])
    for r in repo.relationships(include_inactive=True):
        sh.append([r.id, names.get(r.source_id, r.source_id), r.rel_type, names.get(r.target_id, r.target_id), r.state, r.status,
                   r.confidence, str(r.attributes or {})])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def repository_csv(repo: Repository, entity_type: str | None) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    ents = repo.find(entity_type=entity_type, include_inactive=True)
    attr_names = sorted({k for e in ents for k in (e.attributes or {}) if k != "extra"})
    w.writerow(["id", "entity_type", "name", "state", "status", "lifecycle", "confidence", "source"] + attr_names)
    for e in ents:
        w.writerow([e.id, e.entity_type, e.name, e.state, e.status, e.lifecycle or "", e.confidence, e.source]
                   + [e.attributes.get(a, "") for a in attr_names])
    return buf.getvalue().encode("utf-8-sig")
