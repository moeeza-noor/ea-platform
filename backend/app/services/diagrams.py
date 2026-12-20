"""Architecture views generated from repository data (nodes/edges for the visualisation engine)."""
from __future__ import annotations

from ..ea import metamodel as mm
from .repository import Repository

VIEWS = {
    "landscape": {"label": "Application landscape", "types": {"application", "application_component", "integration_platform"},
                  "rels": {"integrates_with", "flows_data_to"}, "group_by": "category"},
    "app_capability": {"label": "Application ↔ capability mapping", "types": {"application", "application_component", "business_capability"},
                       "rels": {"supports", "part_of"}},
    "integration": {"label": "Integration architecture", "types": {"application", "application_component", "integration_platform", "interface"},
                    "rels": {"integrates_with", "flows_data_to", "exposes", "consumes"}},
    "information": {"label": "Information flows & lineage", "types": {"application", "data_entity", "data_store", "integration_platform"},
                    "rels": {"flows_data_to", "masters", "stores"}},
    "technology": {"label": "Technology architecture", "types": {"application", "technology", "database", "integration_platform", "cloud_service", "infrastructure"},
                   "rels": {"runs_on", "hosted_on"}},
    "infrastructure": {"label": "Infrastructure topology", "types": {"infrastructure", "cloud_service", "database", "technology"},
                       "rels": {"hosted_on", "runs_on", "depends_on", "part_of"}},
    "strategy": {"label": "Strategy & transformation", "types": {"objective", "initiative", "gap", "risk", "business_capability", "application"},
                 "rels": {"addresses", "affects", "realizes", "replaces"}},
    "dependency": {"label": "Dependencies (all)", "types": None, "rels": None},
}


def build_view(repo: Repository, view: str, state: str = "as_is", focus: str | None = None, depth: int = 2,
               include_unverified: bool = True) -> dict:
    if view not in VIEWS:
        raise ValueError("Unknown view")
    spec = VIEWS[view]
    ents = repo.find()
    if state in ("as_is", "to_be"):
        ents = [e for e in ents if e.state == state or (state == "to_be" and view == "strategy")]
    if not include_unverified:
        ents = [e for e in ents if e.status == "verified"]
    if spec["types"]:
        ents = [e for e in ents if e.entity_type in spec["types"]]
    ids = {e.id for e in ents}
    rels = [r for r in repo.relationships() if r.source_id in ids and r.target_id in ids
            and (spec["rels"] is None or r.rel_type in spec["rels"])
            and (state == "both" or r.state == state or view == "strategy")]
    if focus:
        keep = {focus}
        frontier = {focus}
        allrels = [r for r in repo.relationships() if r.source_id in ids | {focus} and r.target_id in ids | {focus}]
        for _ in range(max(1, depth)):
            nxt = set()
            for r in allrels:
                if r.source_id in frontier:
                    nxt.add(r.target_id)
                if r.target_id in frontier:
                    nxt.add(r.source_id)
            frontier = nxt - keep
            keep |= nxt
        allents = {e.id: e for e in repo.find()}
        ents = [allents[i] for i in keep if i in allents]
        ids = {e.id for e in ents}
        rels = [r for r in allrels if r.source_id in ids and r.target_id in ids]
    # landscape: drop isolated capabilities, but keep isolated apps (they are part of the landscape)
    if view == "app_capability":
        linked = {r.source_id for r in rels} | {r.target_id for r in rels}
        ents = [e for e in ents if e.entity_type != "business_capability" or e.id in linked]
    groups = {}
    nodes = []
    for e in ents:
        group = None
        if spec.get("group_by") and not focus:
            g = e.attributes.get(spec["group_by"]) or "Uncategorised"
            group = f"group:{g}"
            groups[group] = g
        nodes.append({"id": e.id, "label": e.name, "type": e.entity_type, "domain": e.domain, "status": e.status,
                      "state": e.state, "lifecycle": e.lifecycle, "parent": group,
                      "criticality": e.attributes.get("criticality"), "category": e.attributes.get("category") or e.attributes.get("tech_category"),
                      "level": e.attributes.get("level")})
    nodes += [{"id": gid, "label": label, "type": "group", "isGroup": True} for gid, label in groups.items()]
    edges = [{"id": r.id, "source": r.source_id, "target": r.target_id, "type": r.rel_type,
              "label": mm.REL_TYPES[r.rel_type].label, "status": r.status, "state": r.state,
              "protocol": (r.attributes or {}).get("protocol"), "frequency": (r.attributes or {}).get("frequency")} for r in rels]
    return {"view": view, "label": spec["label"], "state": state, "nodes": nodes, "edges": edges,
            "views": [{"key": k, "label": v["label"]} for k, v in VIEWS.items()]}
