"""Excel/CSV inventory import and document text extraction.

Imports never write verified facts: they produce a change proposal whose new
records are drafts (status 'proposed') and whose changes to verified records
wait for approval. Spreadsheet cells and document text are untrusted input.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from xml.etree import ElementTree

from ..ea import knowledge as kb
from ..ea import metamodel as mm
from ..agents.orchestrator import match_option
from .repository import Repository, create_proposal, normalize, proposal_dict

MAX_ROWS = 5000

COLUMN_SYNONYMS: dict[str, list[str]] = {
    "name": ["name", "application", "application name", "app", "app name", "system", "system name", "technology",
             "component", "title", "asset", "asset name", "server name", "hostname", "capability", "capability name", "entity"],
    "entity_type": ["entity type", "record type", "element type", "kind", "object type"],
    "description": ["description", "purpose", "notes", "comments", "summary", "function description"],
    "vendor": ["vendor", "supplier", "manufacturer", "provider", "publisher"],
    "product": ["product", "edition", "product name"],
    "version": ["version", "release", "os version", "software version"],
    "category": ["category", "application type", "app type", "application category", "function", "domain", "type"],
    "deployment": ["deployment", "hosting", "deployment model", "hosted", "hosting model", "location type"],
    "criticality": ["criticality", "business criticality", "tier", "importance", "criticality tier"],
    "business_owner": ["business owner", "owner", "app owner", "application owner", "product owner"],
    "technical_owner": ["technical owner", "it owner", "tech owner", "technical contact", "support team"],
    "users": ["users", "number of users", "user count", "no of users", "# users"],
    "annual_cost": ["annual cost", "cost", "tco", "yearly cost", "annual run cost", "license cost"],
    "lifecycle": ["lifecycle", "lifecycle status", "status", "life cycle", "state"],
    "sourcing": ["sourcing", "source", "build/buy", "build or buy", "cots/custom"],
    "time_classification": ["time", "time classification", "gartner time"],
    "os": ["os", "operating system"],
    "location": ["location", "data center", "datacenter", "site", "region"],
    "environment": ["environment", "env"],
    "cpu": ["cpu", "cores", "vcpu", "cpu cores"],
    "ram_gb": ["ram", "memory", "ram gb", "memory gb"],
    "infra_type": ["infrastructure type", "server type", "asset type", "device type"],
    "tech_category": ["technology category", "tech category", "technology type"],
    "capabilities": ["capabilities", "business capability", "business capabilities", "supports capability", "capability supported"],
    "hosted_on": ["hosted on", "server", "servers", "host", "runs on server", "infrastructure"],
    "runs_on": ["runs on", "database", "db", "platform", "technology stack", "tech stack"],
    "integrates_with": ["integrates with", "interfaces", "integrations", "connected systems", "interfaces with"],
    "data_owner": ["data owner"], "classification": ["classification", "data classification", "sensitivity"],
    "master_system": ["master system", "system of record", "source system"],
}

LIFECYCLE_MAP = [(r"retired|decommission|sunsetted|inactive|end of life|\beol\b|switched off", "retired"),
                 (r"phas|sunset|retiring|deprecat|legacy", "phasing_out"),
                 (r"plan|future|pipeline|proposed", "planned"),
                 (r"develop|build|implement|pilot", "in_development"),
                 (r"active|live|production|in use|operational|current", "active")]

SHEET_TYPES = [(r"app", "application"), (r"capab", "business_capability"), (r"server|infra|hardware|host", "infrastructure"),
               (r"tech|software|platform", "technology"), (r"data", "data_entity"), (r"process", "business_process"),
               (r"integrat|interface", "interface"), (r"cloud", "cloud_service"), (r"database|db", "database")]


def _norm_header(h) -> str:
    return re.sub(r"\s+", " ", str(h or "").strip().lower().replace("_", " "))


def map_columns(headers: list[str]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    used: set[str] = set()
    for exact in (True, False):
        for i, h in enumerate(headers):
            if i in mapping:
                continue
            nh = _norm_header(h)
            if not nh:
                continue
            for field, syns in COLUMN_SYNONYMS.items():
                if field in used:
                    continue
                if (exact and nh in syns) or (not exact and any(s in nh for s in syns if len(s) > 3)):
                    mapping[i] = field
                    used.add(field)
                    break
    return mapping


def read_table(filename: str, content: bytes) -> list[dict]:
    """Return a list of sheets: {name, headers, rows}."""
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheets = []
        for ws in wb.worksheets:
            rows = []
            for r in ws.iter_rows(values_only=True):
                if len(rows) > MAX_ROWS:
                    break
                rows.append(["" if v is None else str(v).strip() for v in r])
            rows = [r for r in rows if any(c for c in r)]
            if rows:
                sheets.append({"name": ws.title, "headers": rows[0], "rows": rows[1:]})
        return sheets
    if name.endswith((".csv", ".txt")):
        text = content.decode("utf-8-sig", errors="replace")
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|") if text.strip() else csv.excel
        rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)][:MAX_ROWS + 1]
        return [{"name": filename, "headers": rows[0], "rows": rows[1:]}] if rows else []
    raise ValueError("Unsupported spreadsheet format (use .xlsx or .csv)")


def guess_type(sheet_name: str, mapping: dict[int, str], headers: list[str]) -> str:
    for pat, t in SHEET_TYPES:
        if re.search(pat, sheet_name.lower()):
            return t
    hs = " ".join(_norm_header(h) for h in headers)
    for pat, t in SHEET_TYPES:
        if re.search(pat, hs):
            return t
    return "application"


def preview(filename: str, content: bytes) -> dict:
    sheets = read_table(filename, content)
    out = []
    for s in sheets:
        mapping = map_columns(s["headers"])
        out.append({"sheet": s["name"], "headers": s["headers"], "row_count": len(s["rows"]),
                    "mapping": {str(i): f for i, f in mapping.items()},
                    "suggested_type": guess_type(s["name"], mapping, s["headers"]),
                    "sample": s["rows"][:8], "has_name_column": "name" in mapping.values()})
    return {"filename": filename, "sheets": out, "entity_types": list(mm.ENTITY_TYPES)}


def _convert(field: str, value: str, et: mm.EntityType):
    a = et.attr(field)
    if a and a.options:
        return match_option(value, a.options) or value
    return value


def build_operations(repo: Repository, filename: str, content: bytes, choices: dict[str, dict]) -> tuple[list[dict], dict]:
    """choices: sheet name → {entity_type, mapping: {col_index: field}, skip: bool}."""
    sheets = read_table(filename, content)
    ops: list[dict] = []
    stats = {"rows": 0, "created": 0, "updated": 0, "skipped": 0, "relationships": 0}
    refs: dict[str, str] = {}
    n = 0

    def endpoint(name: str, default_type: str) -> str | None:
        nonlocal n
        key = name.lower().strip()
        if not key:
            return None
        if key in refs:
            return refs[key]
        for e in repo.find():
            if e.normalized_name == normalize(name):
                refs[key] = e.id
                return e.id
        prods = kb.find_products(name)
        etype = prods[0][0].entity_type if prods else default_type
        nm = prods[0][0].name if prods else name.strip()
        if nm.lower() in refs:
            return refs[nm.lower()]
        n += 1
        ref = f"imp:{n}"
        attrs = {"catalog_key": prods[0][0].key, "vendor": prods[0][0].vendor} if prods else {}
        if etype == "business_capability":
            attrs["level"] = "L2"
        ops.append({"kind": "create_entity", "ref": ref, "agent": "import", "payload": {
            "entity_type": etype, "name": nm, "attributes": attrs, "confidence": 0.6, "source": "import",
            "source_ref": {"filename": filename, "derived": True}}})
        refs[key] = refs[nm.lower()] = ref
        return ref

    for s in sheets:
        choice = choices.get(s["name"], {})
        if choice.get("skip"):
            continue
        mapping = {int(k): v for k, v in (choice.get("mapping") or {str(i): f for i, f in map_columns(s["headers"]).items()}).items() if v}
        default_type = choice.get("entity_type") or guess_type(s["name"], mapping, s["headers"])
        if "name" not in mapping.values():
            raise ValueError(f"Sheet '{s['name']}' has no column mapped to 'name'")
        for row_no, row in enumerate(s["rows"], start=2):
            stats["rows"] += 1
            rec = {mapping[i]: (row[i] if i < len(row) else "") for i in mapping}
            name = (rec.get("name") or "").strip()[:300]
            if not name:
                stats["skipped"] += 1
                continue
            etype = default_type
            if rec.get("entity_type"):
                candidate = rec["entity_type"].strip().lower().replace(" ", "_")
                if candidate in mm.ENTITY_TYPES:
                    etype = candidate
            et = mm.ENTITY_TYPES[etype]
            attrs: dict = {}
            lifecycle = None
            for field, value in rec.items():
                value = (value or "").strip()
                if not value or field in ("name", "entity_type", "capabilities", "hosted_on", "runs_on", "integrates_with"):
                    continue
                if field == "lifecycle":
                    lifecycle = next((lc for pat, lc in LIFECYCLE_MAP if re.search(pat, value.lower())), None)
                    continue
                if field == "description":
                    continue
                if et.attr(field) or field in mm.RESERVED_ATTRS:
                    attrs[field] = _convert(field, value, et)
                else:
                    attrs.setdefault("extra", {})[field] = value
            prods = kb.find_products(name)
            if prods and etype == prods[0][0].entity_type:
                p = prods[0][0]
                attrs.setdefault("vendor", p.vendor)
                attrs.setdefault("catalog_key", p.key)
                if etype == "application":
                    attrs.setdefault("category", p.category)
            existing = next((e for e in repo.find(entity_type=etype) if e.normalized_name == normalize(name)), None)
            if existing:
                diff = {k: v for k, v in attrs.items() if existing.attributes.get(k) != v}
                changes = {"attributes": diff} if diff else {}
                if lifecycle and lifecycle != existing.lifecycle:
                    changes["lifecycle"] = lifecycle
                if rec.get("description") and rec["description"] != existing.description:
                    changes["description"] = rec["description"]
                if changes:
                    ops.append({"kind": "update_entity", "entity_id": existing.id, "agent": "import", "payload": changes,
                                "summary": f"Import {filename} row {row_no}"})
                    stats["updated"] += 1
                refs[name.lower()] = existing.id
                src = existing.id
            else:
                n += 1
                ref = f"imp:{n}"
                payload = {"entity_type": etype, "name": name, "attributes": attrs, "description": rec.get("description", ""),
                           "confidence": 0.8, "source": "import", "source_ref": {"filename": filename, "sheet": s["name"], "row": row_no}}
                if lifecycle:
                    payload["lifecycle"] = lifecycle
                ops.append({"kind": "create_entity", "ref": ref, "agent": "import", "payload": payload})
                refs[name.lower()] = ref
                src = ref
                stats["created"] += 1
            for field, rel, ttype in (("capabilities", "supports", "business_capability"), ("hosted_on", "hosted_on", "infrastructure"),
                                      ("runs_on", "runs_on", "technology"), ("integrates_with", "integrates_with", "application")):
                if etype not in ("application", "application_component") and field != "hosted_on":
                    continue
                for target in re.split(r"[;,\n]|\s+/\s+", rec.get(field) or ""):
                    target = target.strip()
                    if not target:
                        continue
                    tid = endpoint(target, ttype)
                    if tid:
                        ops.append({"kind": "create_relationship", "agent": "import", "payload": {
                            "source_id": src, "target_id": tid, "rel_type": rel, "confidence": 0.75, "source": "import",
                            "source_ref": {"filename": filename, "sheet": s["name"], "row": row_no}}})
                        stats["relationships"] += 1
    return ops, stats


def commit_import(repo: Repository, filename: str, content: bytes, choices: dict, user_id: str) -> dict:
    ops, stats = build_operations(repo, filename, content, choices)
    if not ops:
        return {"proposal": None, "stats": stats}
    p = create_proposal(repo, f"Spreadsheet import: {filename}", "import", ops, agent="import",
                        origin_ref={"filename": filename, **stats}, created_by=user_id)
    return {"proposal": proposal_dict(p), "stats": stats}


# --------------------------------------------------------------------------- documents

def extract_document_text(filename: str, content: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(content))
        return "\n".join((page.extract_text() or "") for page in reader.pages[:200])
    if name.endswith(".docx"):
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            xml = z.read("word/document.xml")
        root = ElementTree.fromstring(xml)
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paras = []
        for p in root.iter(f"{ns}p"):
            paras.append("".join(t.text or "" for t in p.iter(f"{ns}t")))
        return "\n".join(paras)
    if name.endswith((".txt", ".md")):
        return content.decode("utf-8", errors="replace")
    if name.endswith(".pptx"):
        from pptx import Presentation
        prs = Presentation(io.BytesIO(content))
        return "\n".join(sh.text_frame.text for slide in prs.slides for sh in slide.shapes if sh.has_text_frame)
    raise ValueError("Unsupported document type (PDF, DOCX, PPTX, TXT, MD)")
