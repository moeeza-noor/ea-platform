"""Evidence-based architecture analysis and dashboard aggregation.

Every finding states the rule that produced it, the evidence (repository
records), the business objective it relates to (when any), expected impact,
confidence and a classification:

* ``confirmed_gap``        – derived only from verified records
* ``potential_gap``        – derived from at least one unverified record
* ``benchmark_observation``– comparison with an industry reference pack
* ``missing_information``  – the repository lacks data needed to judge
* ``ai_recommendation``    – a suggested action, always requiring human approval
"""
from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from ..ea import knowledge as kb
from ..ea import metamodel as mm
from .repository import Repository, entity_dict

APP_TYPES = {"application", "application_component"}
TECH_TYPES = {"technology", "database", "infrastructure", "cloud_service", "integration_platform", "security_control"}
INTEGRATION_RELS = {"integrates_with", "flows_data_to"}


class Snapshot:
    """In-memory view of one tenant's repository for a single analysis pass."""

    def __init__(self, repo: Repository, state: str | None = "as_is"):
        self.repo = repo
        self.all = repo.find()
        self.entities = [e for e in self.all if state is None or e.state == state]
        self.by_id = {e.id: e for e in self.all}
        self.rels = [r for r in repo.relationships() if r.source_id in self.by_id and r.target_id in self.by_id]
        self.state = state

    def of(self, *types: str):
        return [e for e in self.entities if e.entity_type in types]

    def active_apps(self):
        return [e for e in self.of(*APP_TYPES) if e.lifecycle not in ("retired",)]

    def out(self, eid: str, rel_type: str | None = None):
        return [r for r in self.rels if r.source_id == eid and (rel_type is None or r.rel_type == rel_type)]

    def inc(self, eid: str, rel_type: str | None = None):
        return [r for r in self.rels if r.target_id == eid and (rel_type is None or r.rel_type == rel_type)]


def _fid(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12]


def _ev(e) -> dict:
    return {"id": e.id, "name": e.name, "type": e.entity_type, "status": e.status}


def _classify(evidence_entities) -> str:
    return "confirmed_gap" if evidence_entities and all(e.status == "verified" for e in evidence_entities) else "potential_gap"


def _industry(repo: Repository) -> str | None:
    orgs = repo.find(entity_type="organization")
    for o in orgs:
        if o.attributes.get("industry"):
            return o.attributes["industry"]
    return None


def _objectives(snap_all: list, theme: str):
    return [e for e in snap_all if e.entity_type == "objective" and e.attributes.get("theme") == theme]


def findings(repo: Repository) -> list[dict]:
    snap = Snapshot(repo, "as_is")
    today = date.today().isoformat()
    soon = (date.today() + timedelta(days=730)).isoformat()
    industry = _industry(repo)
    out: list[dict] = []

    def add(rule, title, classification, severity, domain, explanation, evidence, recommendation="",
            confidence=0.7, objective=None, impact=""):
        out.append({
            "id": _fid(rule, *sorted(x["id"] for x in evidence), title), "rule": rule, "title": title,
            "classification": classification, "severity": severity, "domain": domain,
            "explanation": explanation, "evidence": evidence, "recommendation": recommendation,
            "impact": impact, "confidence": round(confidence, 2),
            "objective": {"id": objective.id, "name": objective.name} if objective else None,
            "validation_status": "unvalidated",
        })

    apps = snap.active_apps()
    # 1. functional redundancy: several active apps supporting the same capability
    cap_apps: dict[str, list] = defaultdict(list)
    for a in apps:
        for r in snap.out(a.id, "supports"):
            cap_apps[r.target_id].append(a)
    std_obj = (_objectives(snap.repo.find(), "standardization") or [None])[0]
    for cap_id, cap_list in cap_apps.items():
        uniq = {a.id: a for a in cap_list}
        if len(uniq) >= 2 and cap_id in snap.by_id:
            cap = snap.by_id[cap_id]
            names = ", ".join(sorted(a.name for a in uniq.values()))
            add("functional_redundancy", f"Overlapping applications for {cap.name}", _classify(list(uniq.values()) + [cap]),
                "medium", "application",
                f"{len(uniq)} active applications ({names}) are recorded as supporting the capability '{cap.name}'.",
                [_ev(cap)] + [_ev(a) for a in uniq.values()],
                "Assess whether the overlap is intentional (e.g. different business units) or a consolidation candidate.",
                0.75, std_obj, "Lower licence and support cost, simpler integration landscape.")
    # same category without capability mapping
    by_cat: dict[str, list] = defaultdict(list)
    for a in apps:
        cat = a.attributes.get("category")
        if cat:
            by_cat[cat].append(a)
    covered = {frozenset(a.id for a in v) for v in cap_apps.values()}
    for cat, lst in by_cat.items():
        if len(lst) >= 2 and frozenset(a.id for a in lst) not in covered and cat not in ("Collaboration", "BI", "DevOps"):
            add("category_overlap", f"Multiple {cat} applications", _classify(lst), "medium", "application",
                f"{len(lst)} active applications are categorised as {cat}: {', '.join(a.name for a in lst)}.",
                [_ev(a) for a in lst], "Confirm whether these serve distinct scopes; otherwise evaluate consolidation.",
                0.65, std_obj)

    # 2. technology lifecycle
    for t in snap.of("technology", "database", "integration_platform"):
        attrs = t.attributes
        prod = kb.product(attrs.get("catalog_key", ""))
        status, eos = attrs.get("support_status"), attrs.get("end_of_support")
        if not eos and prod and attrs.get("version"):
            status, eos = kb.lifecycle_status(prod, attrs.get("version"), today)
        if eos and eos < today:
            dependents = [snap.by_id[r.source_id] for r in snap.inc(t.id) if r.rel_type in ("runs_on", "hosted_on") and r.source_id in snap.by_id]
            critical = [d for d in dependents if d.attributes.get("criticality") in ("mission_critical", "business_critical")]
            add("technology_eol", f"{t.name} {attrs.get('version', '')} is past end of support".strip(), _classify([t]),
                "high" if critical else "medium", "technology",
                f"Vendor support for {t.name} version {attrs.get('version')} ended on {eos}."
                + (f" Critical dependents: {', '.join(d.name for d in critical)}." if critical else ""),
                [_ev(t)] + [_ev(d) for d in dependents], "Plan an upgrade or migration; assess security exposure meanwhile.",
                0.85, None, "Reduced security and operational risk.")
        elif eos and eos < soon:
            add("technology_eos_soon", f"{t.name} {attrs.get('version', '')} reaches end of support on {eos}".strip(),
                _classify([t]), "low", "technology", f"Support ends within 24 months ({eos}).", [_ev(t)],
                "Include the upgrade in the roadmap.", 0.8)
        elif not attrs.get("version") and t.entity_type in ("technology", "database") and prod and prod.eol:
            add("technology_version_unknown", f"Version of {t.name} is unknown", "missing_information", "low", "technology",
                f"{t.name} has published end-of-support dates per version, but no version is recorded, so lifecycle risk cannot be assessed.",
                [_ev(t)], "Capture the version in use.", 0.9)
    for a in apps:
        prod = kb.product(a.attributes.get("catalog_key", ""))
        if prod and prod.eol:
            for ver, eos in prod.eol.items():
                if eos < soon:
                    add("application_eos", f"{a.name} faces vendor end of mainstream maintenance ({eos})", _classify([a]),
                        "high" if eos < today else "medium", "application",
                        f"The vendor has announced end of mainstream maintenance for {prod.name} {ver} on {eos}.",
                        [_ev(a)], f"Define the successor strategy for {a.name}.", 0.8)
                    break

    # 3. application ↔ capability alignment
    for a in apps:
        if not snap.out(a.id, "supports"):
            add("app_without_capability", f"{a.name} is not mapped to any business capability", "missing_information", "low",
                "business", f"No 'supports' relationship links {a.name} to a business capability, so its business value cannot be assessed.",
                [_ev(a)], "Map the application to the capabilities it supports.", 0.9)
    for c in snap.of("business_capability"):
        if c.attributes.get("level") == "L1":
            continue
        if not snap.inc(c.id, "supports") and not snap.inc(c.id, "part_of"):
            add("capability_without_app", f"No application supports {c.name}", _classify([c]), "medium", "business",
                f"The capability '{c.name}' is recorded but no application is linked to it. It may be manual, outsourced or not yet captured.",
                [_ev(c)], "Confirm how this capability is delivered today.", 0.6)

    # 4. industry benchmark
    if industry and industry in kb.INDUSTRY_PACKS:
        pack = kb.INDUSTRY_PACKS[industry]
        cats = {a.attributes.get("category") for a in apps}
        for typical in pack.typical_categories:
            if typical not in cats:
                caps = kb.CATEGORY_CAPABILITIES.get(typical, [])
                add("industry_benchmark", f"No {typical} application recorded", "benchmark_observation", "low", "business",
                    f"{pack.label} organisations typically run a {typical} solution"
                    + (f" (supporting {', '.join(caps[:3])})" if caps else "") + ". None is recorded yet — it may simply not have been captured.",
                    [], f"Confirm whether a {typical} solution exists and capture it, or record the capability gap.", 0.5)

    # 5. integration
    int_rels = [r for r in snap.rels if r.rel_type in INTEGRATION_RELS]
    degree = Counter()
    for r in int_rels:
        degree[r.source_id] += 1
        degree[r.target_id] += 1
    platforms = snap.of("integration_platform")
    for eid, d in degree.items():
        if d >= 5 and eid in snap.by_id:
            e = snap.by_id[eid]
            add("integration_hub", f"{e.name} is an integration hotspot ({d} interfaces)", "potential_gap", "medium", "integration",
                f"{e.name} participates in {d} integrations; changes to it have a wide blast radius.",
                [_ev(e)], "Consider decoupling through an API or event layer.", 0.7)
    if len(int_rels) >= 4 and not platforms:
        add("point_to_point", "Point-to-point integration landscape", "potential_gap", "medium", "integration",
            f"{len(int_rels)} integrations are recorded and no integration platform (API gateway, ESB, iPaaS, broker).",
            [_ev(snap.by_id[r.source_id]) for r in int_rels[:6]], "Evaluate an integration platform to reduce coupling.", 0.6)
    missing_protocol = [r for r in int_rels if not (r.attributes or {}).get("protocol")]
    if missing_protocol:
        ev = []
        for r in missing_protocol[:8]:
            ev += [_ev(snap.by_id[r.source_id]), _ev(snap.by_id[r.target_id])]
        add("integration_details_missing", f"{len(missing_protocol)} integrations lack technical details", "missing_information",
            "low", "integration", "Protocol/frequency is unknown for these integrations, so complexity cannot be assessed.",
            list({e["id"]: e for e in ev}.values()), "Capture protocol, frequency and data exchanged.", 0.9)

    # 6. information
    for d in snap.of("data_entity"):
        masters = snap.inc(d.id, "masters")
        if not masters and not d.attributes.get("master_system"):
            add("data_no_master", f"No system of record for {d.name} data", _classify([d]), "medium", "information",
                f"No application is recorded as master for '{d.name}'.", [_ev(d)], "Define the system of record and data owner.", 0.7)
        elif len(masters) > 1:
            srcs = [snap.by_id[m.source_id] for m in masters]
            add("data_multiple_masters", f"{d.name} data is mastered in {len(masters)} systems", _classify(srcs + [d]), "high",
                "information", f"Multiple systems claim to master {d.name}: {', '.join(s.name for s in srcs)} — a likely source of inconsistency.",
                [_ev(d)] + [_ev(s) for s in srcs], "Agree a single system of record and synchronisation pattern.", 0.75)
        if not d.attributes.get("data_owner"):
            add("data_no_owner", f"{d.name} data has no owner", "missing_information", "low", "information",
                f"No business data owner is recorded for '{d.name}'.", [_ev(d)], "Assign a data owner.", 0.9)
    for a in apps:
        if a.attributes.get("category") in ("CRM", "ERP", "Core Banking", "HCM", "HRIS") and not any(r.rel_type in INTEGRATION_RELS for r in snap.out(a.id) + snap.inc(a.id)):
            add("isolated_core_app", f"{a.name} has no recorded integrations", "missing_information", "low", "integration",
                f"{a.name} is a {a.attributes.get('category')} system; such systems normally exchange data with others. Either integrations exist but are not captured, or it is a data silo.",
                [_ev(a)], "Capture its upstream and downstream integrations.", 0.6)

    # 7. strategy alignment
    for o in [e for e in snap.repo.find(state="to_be") if e.entity_type == "objective"]:
        theme = o.attributes.get("theme")
        if theme == "standardization":
            dbs = {t.name for t in snap.of("technology", "database") if t.attributes.get("tech_category") == "database" or t.entity_type == "database"}
            if len(dbs) >= 2:
                add("objective_db_standardization", f"{len(dbs)} database technologies in use", "ai_recommendation", "medium", "technology",
                    f"The objective '{o.name}' aims at standardisation; the AS-IS landscape uses {', '.join(sorted(dbs))}.",
                    [_ev(t) for t in snap.of("technology", "database") if t.name in dbs] + [_ev(o)],
                    "Define database standards and a convergence path.", 0.6, o)
        if theme == "cloud_adoption":
            onprem = [a for a in apps if a.attributes.get("deployment") == "on_premises"]
            if onprem:
                add("objective_cloud", f"{len(onprem)} applications still on-premises", "ai_recommendation", "medium", "technology",
                    f"The objective '{o.name}' targets cloud adoption; these applications are recorded as on-premises.",
                    [_ev(a) for a in onprem] + [_ev(o)], "Assess each for rehost/replatform/replace (cloud suitability).", 0.6, o)
        if not snap.repo.relationships(o.id):
            add("objective_without_initiative", f"No initiative addresses '{o.name}'", "missing_information", "low", "transformation",
                "The objective has no linked initiative or capability yet.", [_ev(o)], "Define initiatives in the roadmap.", 0.8, o)

    # 8. completeness hotspots
    incomplete = [e for e in snap.entities if e.entity_type in ("application", "technology", "interface", "data_entity")
                  and mm.completeness(e.entity_type, e.attributes) < 0.5]
    if incomplete:
        add("low_completeness", f"{len(incomplete)} records are less than half complete", "missing_information", "low", "governance",
            "Key attributes (owner, deployment, criticality, version …) are missing; analysis quality depends on them.",
            [_ev(e) for e in incomplete[:12]], "Continue discovery with the Architecture Agent.", 0.95)

    sev = {"high": 0, "medium": 1, "low": 2}
    cls = {"confirmed_gap": 0, "potential_gap": 1, "ai_recommendation": 2, "benchmark_observation": 3, "missing_information": 4}
    out.sort(key=lambda f: (sev[f["severity"]], cls[f["classification"]]))
    return out


def completeness_by_domain(repo: Repository) -> dict:
    snap = Snapshot(repo, None)
    per: dict[str, list[float]] = defaultdict(list)
    for e in snap.entities:
        per[e.domain].append(mm.completeness(e.entity_type, e.attributes))
    # integrations are mostly relationships: each counts as a record, complete when protocol and frequency are known
    for r in snap.rels:
        if r.rel_type in INTEGRATION_RELS:
            attrs = r.attributes or {}
            per["integration"].append(sum(1 for k in ("protocol", "frequency") if attrs.get(k)) / 2)
    domains = {}
    for d in ["business", "application", "information", "integration", "technology"]:
        vals = per.get(d, [])
        domains[d] = {"records": len(vals), "completeness": round(sum(vals) / len(vals), 3) if vals else 0.0}
    # discovery coverage: does the domain have any records at all (weights 40%) + attribute completeness (60%)
    for d, v in domains.items():
        v["score"] = round((0.4 if v["records"] else 0) + 0.6 * v["completeness"], 3)
    overall = round(sum(v["score"] for v in domains.values()) / len(domains), 3)
    return {"overall": overall, "domains": domains}


def overview(repo: Repository) -> dict:
    allents = repo.find(include_inactive=True)
    active = [e for e in allents if e.status not in ("rejected", "superseded")]
    rels = repo.relationships()
    as_is = [e for e in active if e.state == "as_is"]
    count = Counter(e.entity_type for e in as_is)
    fnds = findings(repo)
    return {
        "counts": {
            "business_capabilities": count["business_capability"],
            "applications": count["application"] + count["application_component"],
            "technology_components": sum(count[t] for t in TECH_TYPES),
            "integrations": sum(1 for r in rels if r.rel_type in INTEGRATION_RELS and r.state == "as_is"),
            "data_entities": count["data_entity"],
            "objectives": sum(1 for e in active if e.entity_type == "objective"),
            "initiatives": sum(1 for e in active if e.entity_type == "initiative"),
            "risks": count["risk"] + sum(1 for f in fnds if f["severity"] == "high"),
            "open_gaps": count["gap"] + sum(1 for f in fnds if f["classification"] in ("confirmed_gap", "potential_gap")),
            "modernization_opportunities": sum(1 for f in fnds if f["rule"] in ("technology_eol", "application_eos", "functional_redundancy", "category_overlap", "objective_cloud", "objective_db_standardization")),
            "total_records": len(active),
            "unverified": sum(1 for e in active if e.status in ("proposed", "pending_validation")),
            "verified": sum(1 for e in active if e.status == "verified"),
        },
        "status_breakdown": dict(Counter(e.status for e in allents)),
        "domain_breakdown": dict(Counter(e.domain for e in as_is)),
        "completeness": completeness_by_domain(repo),
        "top_findings": fnds[:6],
        "findings_by_classification": dict(Counter(f["classification"] for f in fnds)),
        "industry": _industry(repo),
    }


def application_portfolio(repo: Repository) -> dict:
    snap = Snapshot(repo, "as_is")
    apps = snap.of(*APP_TYPES)
    caps = defaultdict(list)
    for a in apps:
        for r in snap.out(a.id, "supports"):
            if r.target_id in snap.by_id:
                caps[snap.by_id[r.target_id].name].append(a.name)
    fnds = findings(repo)
    redundant_ids = {e["id"] for f in fnds if f["rule"] in ("functional_redundancy", "category_overlap") for e in f["evidence"] if e["type"] in APP_TYPES}
    legacy = [a for a in apps if a.lifecycle == "phasing_out" or a.attributes.get("time_classification") in ("migrate", "eliminate")
              or any(f["rule"] == "application_eos" and any(ev["id"] == a.id for ev in f["evidence"]) for f in fnds)]

    def c(key, default="unknown"):
        return dict(Counter((a.attributes.get(key) or default) for a in apps))

    return {
        "total": len(apps),
        "by_category": c("category"), "by_deployment": c("deployment"), "by_sourcing": c("sourcing"),
        "by_vendor": c("vendor"), "by_criticality": c("criticality"),
        "by_lifecycle": dict(Counter(a.lifecycle or "unknown" for a in apps)),
        "by_capability": {k: v for k, v in sorted(caps.items(), key=lambda kv: -len(kv[1]))},
        "critical": [entity_dict(a) for a in apps if a.attributes.get("criticality") == "mission_critical"],
        "redundant": [entity_dict(a) for a in apps if a.id in redundant_ids],
        "legacy": [entity_dict(a) for a in legacy],
        "time": time_assessment(snap, fnds),
        "applications": [entity_dict(a) for a in apps],
    }


def time_assessment(snap: Snapshot, fnds: list[dict]) -> list[dict]:
    """Suggested Gartner TIME classification. Always a suggestion until a human sets time_classification."""
    risky = {e["id"] for f in fnds if f["rule"] in ("technology_eol", "application_eos") for e in f["evidence"]}
    redundant = {e["id"] for f in fnds if f["rule"] in ("functional_redundancy", "category_overlap") for e in f["evidence"]}
    out = []
    for a in snap.active_apps():
        crit = a.attributes.get("criticality")
        value = 2 if crit in ("mission_critical", "business_critical") else 1 if crit == "business_operational" else 0 if crit == "administrative" else None
        deps = [snap.by_id[r.target_id] for r in snap.out(a.id) if r.rel_type in ("runs_on", "hosted_on") and r.target_id in snap.by_id]
        fit_bad = a.id in risky or any(d.id in risky for d in deps) or a.lifecycle == "phasing_out"
        if value is None:
            suggestion, why = None, "Business criticality unknown — capture it to classify."
        elif fit_bad and value >= 1:
            suggestion, why = "migrate", "Valuable to the business but on unsupported or ageing technology."
        elif fit_bad:
            suggestion, why = "eliminate", "Low business value and poor technical fit."
        elif a.id in redundant and value <= 1:
            suggestion, why = "eliminate", "Overlaps with other applications and has limited business value."
        elif value >= 2:
            suggestion, why = "invest", "High business value with no known technical issues."
        else:
            suggestion, why = "tolerate", "Adequate technical fit with moderate business value."
        out.append({"id": a.id, "name": a.name, "current": a.attributes.get("time_classification"),
                    "suggested": suggestion, "rationale": why, "status": a.status})
    return out


def technology_portfolio(repo: Repository) -> dict:
    snap = Snapshot(repo, "as_is")
    tech = snap.of(*TECH_TYPES)
    today = date.today().isoformat()
    rows = []
    for t in tech:
        prod = kb.product(t.attributes.get("catalog_key", ""))
        status, eos = t.attributes.get("support_status"), t.attributes.get("end_of_support")
        if not eos:
            status, eos = kb.lifecycle_status(prod, t.attributes.get("version"), today)
        if eos:  # derive from the date so a stored status never goes stale
            soon = (date.fromisoformat(today) + timedelta(days=365)).isoformat()
            status = "end_of_life" if eos < today else "end_of_support_soon" if eos <= soon else (status if status != "end_of_life" else "supported")
        rows.append({**entity_dict(t), "support_status": status or "unknown", "end_of_support": eos})
    apps = snap.of(*APP_TYPES)
    dep = Counter(a.attributes.get("deployment") or "unknown" for a in apps)
    cloud_footprint = {"cloud": dep.get("public_cloud", 0) + dep.get("saas", 0) + dep.get("private_cloud", 0),
                       "on_premises": dep.get("on_premises", 0), "hybrid": dep.get("hybrid", 0), "unknown": dep.get("unknown", 0)}
    dbs = [r for r in rows if r["attributes"].get("tech_category") == "database" or r["entity_type"] == "database"]
    oses = [r for r in rows if r["attributes"].get("tech_category") == "operating_system"]
    return {
        "total": len(tech),
        "by_type": dict(Counter(t.entity_type for t in tech)),
        "by_category": dict(Counter(t.attributes.get("tech_category") or t.attributes.get("category") or t.entity_type for t in tech)),
        "by_vendor": dict(Counter(t.attributes.get("vendor") or "unknown" for t in tech)),
        "by_support_status": dict(Counter(r["support_status"] for r in rows)),
        "databases": dbs, "operating_systems": oses,
        "end_of_life": [r for r in rows if r["support_status"] == "end_of_life"],
        "cloud_vs_on_prem": cloud_footprint,
        "cloud_providers": dict(Counter(t.attributes.get("provider") or "other" for t in tech if t.entity_type == "cloud_service")),
        "standardization": {"database_engines": len({r["name"] for r in dbs}), "operating_systems": len({r["name"] for r in oses})},
        "technologies": rows,
    }


def information_view(repo: Repository) -> dict:
    snap = Snapshot(repo, "as_is")
    data = snap.of("data_entity")
    stores = snap.of("data_store")
    flows = [r for r in snap.rels if r.rel_type == "flows_data_to"]
    producers = Counter(r.source_id for r in flows)
    consumers = Counter(r.target_id for r in flows)
    fnds = [f for f in findings(repo) if f["domain"] == "information" or f["rule"] == "isolated_core_app"]
    return {
        "data_entities": [{**entity_dict(d), "masters": [snap.by_id[r.source_id].name for r in snap.inc(d.id, "masters")]} for d in data],
        "data_stores": [entity_dict(s) for s in stores],
        "flows": len(flows),
        "top_producers": [{"name": snap.by_id[i].name, "count": c} for i, c in producers.most_common(8) if i in snap.by_id],
        "top_consumers": [{"name": snap.by_id[i].name, "count": c} for i, c in consumers.most_common(8) if i in snap.by_id],
        "ownership": {"with_owner": sum(1 for d in data if d.attributes.get("data_owner")), "without_owner": sum(1 for d in data if not d.attributes.get("data_owner"))},
        "silos": [f for f in fnds if f["rule"] == "isolated_core_app"],
        "issues": [f for f in fnds if f["rule"] != "isolated_core_app"],
    }


def integration_view(repo: Repository) -> dict:
    snap = Snapshot(repo, "as_is")
    rels = [r for r in snap.rels if r.rel_type in INTEGRATION_RELS]
    degree = Counter()
    for r in rels:
        degree[r.source_id] += 1
        degree[r.target_id] += 1
    complexity = []
    for eid, d in degree.most_common():
        if eid in snap.by_id:
            e = snap.by_id[eid]
            protocols = {(r.attributes or {}).get("protocol") for r in rels if eid in (r.source_id, r.target_id)} - {None}
            score = d * 2 + len(protocols)
            complexity.append({"id": eid, "name": e.name, "interfaces": d, "protocols": sorted(protocols),
                               "complexity": "high" if score >= 10 else "medium" if score >= 5 else "low"})
    return {
        "total": len(rels),
        "by_type": dict(Counter(r.rel_type for r in rels)),
        "by_protocol": dict(Counter((r.attributes or {}).get("protocol") or "unknown" for r in rels)),
        "by_frequency": dict(Counter((r.attributes or {}).get("frequency") or "unknown" for r in rels)),
        "platforms": [entity_dict(p) for p in snap.of("integration_platform")],
        "apis": [entity_dict(i) for i in snap.of("interface")],
        "complexity": complexity,
        "integrations": [{"id": r.id, "source": snap.by_id[r.source_id].name, "target": snap.by_id[r.target_id].name,
                          "type": r.rel_type, "status": r.status, **(r.attributes or {})} for r in rels],
    }


def discovery_progress(repo: Repository, pending_questions: int = 0) -> dict:
    allents = repo.find(include_inactive=True)
    by_day_captured = Counter()
    by_day_verified = Counter()
    for e in allents:
        if e.created_at:
            by_day_captured[e.created_at.date().isoformat()] += 1
        if e.verified_at:
            by_day_verified[e.verified_at.date().isoformat()] += 1
    days = sorted(set(by_day_captured) | set(by_day_verified))
    series, cap_total, ver_total = [], 0, 0
    for d in days:
        cap_total += by_day_captured[d]
        ver_total += by_day_verified[d]
        series.append({"date": d, "captured": cap_total, "verified": ver_total})
    active = [e for e in allents if e.status not in ("rejected", "superseded")]
    missing = []
    for e in active:
        for a in mm.missing_key_attributes(e.entity_type, e.attributes):
            missing.append({"entity_id": e.id, "entity": e.name, "type": e.entity_type, "attribute": a.name, "label": a.label})
    return {
        "captured": len(active), "verified": sum(1 for e in active if e.status == "verified"),
        "proposed": sum(1 for e in active if e.status in ("proposed", "pending_validation")),
        "rejected": sum(1 for e in allents if e.status == "rejected"),
        "pending_questions": pending_questions, "missing_attributes": len(missing),
        "missing": missing[:200], "completeness": completeness_by_domain(repo), "series": series,
    }


def capability_map(repo: Repository, state: str = "as_is") -> dict:
    """Hierarchical capability map with application coverage, plus industry reference capabilities not yet captured."""
    snap = Snapshot(repo, state)
    caps = snap.of("business_capability")
    industry = _industry(repo)
    parents = {}
    for r in snap.rels:
        if r.rel_type == "part_of" and r.source_id in snap.by_id and r.target_id in snap.by_id:
            parents[r.source_id] = r.target_id
    l1s: dict[str, dict] = {}
    for c in caps:
        if c.attributes.get("level") == "L1" or (c.id not in parents and any(parents.get(x.id) == c.id for x in caps)):
            l1s[c.id] = {"id": c.id, "name": c.name, "status": c.status, "children": []}
    unparented = {"id": None, "name": "Other capabilities", "status": None, "children": []}
    for c in caps:
        if c.id in l1s:
            continue
        apps = [snap.by_id[r.source_id] for r in snap.inc(c.id, "supports") if r.source_id in snap.by_id]
        node = {"id": c.id, "name": c.name, "status": c.status, "criticality": c.attributes.get("criticality"),
                "maturity": c.attributes.get("maturity"),
                "applications": [{"id": a.id, "name": a.name, "status": a.status} for a in apps]}
        (l1s.get(parents.get(c.id)) or unparented)["children"].append(node)
    tree = list(l1s.values()) + ([unparented] if unparented["children"] else [])
    reference = []
    pack = kb.INDUSTRY_PACKS.get(industry or "generic")
    have = {c.normalized_name for c in caps}
    for l1, l2s in pack.capabilities.items():
        missing = [n for n in l2s if n.lower() not in have]
        if missing:
            reference.append({"l1": l1, "not_captured": missing})
    return {"industry": industry, "framework": pack.label, "tree": tree, "reference_not_captured": reference}


def generate_initiatives(repo: Repository, finding_ids: list[str] | None = None) -> list[dict]:
    """Translate findings into draft initiative operations (to-be state). Humans approve them."""
    fnds = [f for f in findings(repo) if f["classification"] in ("confirmed_gap", "potential_gap", "ai_recommendation")]
    if finding_ids:
        fnds = [f for f in fnds if f["id"] in finding_ids]
    templates = {
        "technology_eol": ("Upgrade or replace {subject}", "technology", "phase_1", "short_term", "high", "medium"),
        "application_eos": ("Define and execute successor for {subject}", "application", "phase_1", "medium_term", "high", "high"),
        "functional_redundancy": ("Consolidate applications supporting {subject}", "application", "phase_2", "medium_term", "medium", "medium"),
        "category_overlap": ("Rationalise {subject}", "application", "phase_2", "medium_term", "medium", "medium"),
        "point_to_point": ("Introduce an integration platform", "integration", "phase_2", "medium_term", "medium", "high"),
        "integration_hub": ("Decouple integrations around {subject}", "integration", "phase_3", "long_term", "low", "high"),
        "data_multiple_masters": ("Establish a single system of record for {subject}", "information", "phase_1", "short_term", "high", "medium"),
        "data_no_master": ("Define master data ownership for {subject}", "information", "phase_1", "short_term", "medium", "low"),
        "objective_cloud": ("Cloud migration wave for on-premises applications", "technology", "phase_2", "medium_term", "medium", "high"),
        "objective_db_standardization": ("Database standardisation programme", "technology", "phase_2", "medium_term", "medium", "medium"),
        "capability_without_app": ("Enable {subject}", "business", "phase_3", "long_term", "low", "medium"),
    }
    ops, seen = [], set()
    for i, f in enumerate(fnds):
        tpl = templates.get(f["rule"])
        if not tpl:
            continue
        subject = f["evidence"][0]["name"] if f["evidence"] else ""
        name = tpl[0].format(subject=subject)
        if name in seen:
            continue
        seen.add(name)
        ref = f"init:{i}"
        ops.append({"kind": "create_entity", "ref": ref, "agent": "roadmap", "payload": {
            "entity_type": "initiative", "name": name, "state": "to_be", "source": "inference", "confidence": f["confidence"] * 0.8,
            "description": f["explanation"],
            "attributes": {"justification": f["recommendation"] or f["explanation"], "phase": tpl[2], "horizon": tpl[3],
                           "priority": tpl[4], "complexity": tpl[5], "current_problem": f["title"],
                           "target_outcome": f.get("impact") or "", "approval": "draft", "category": tpl[1]},
            "source_ref": {"finding_id": f["id"], "rule": f["rule"]}}})
        if f.get("objective"):
            ops.append({"kind": "create_relationship", "agent": "roadmap", "payload": {
                "source_id": ref, "target_id": f["objective"]["id"], "rel_type": "addresses", "state": "to_be", "source": "inference"}})
    return ops
