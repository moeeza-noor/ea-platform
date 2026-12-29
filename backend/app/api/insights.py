from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from ..core.deps import Ctx, require
from ..core.models import Conversation
from ..services import analysis, diagrams, reports
from ..services.platform import record_usage
from ..services.repository import RepoError, create_proposal, entity_dict, proposal_dict
from .repository import repo_for

router = APIRouter(prefix="/api", tags=["insights"])


def _pending_questions(ctx: Ctx) -> int:
    return sum(len((c.context or {}).get("pending", [])) for c in ctx.db.scalars(
        select(Conversation).where(Conversation.tenant_id == ctx.tenant_id)))


@router.get("/dashboards/overview")
def overview(ctx: Ctx = Depends(require("repo.read"))):
    data = analysis.overview(repo_for(ctx))
    data["pending_questions"] = _pending_questions(ctx)
    return data


@router.get("/dashboards/applications")
def apps(ctx: Ctx = Depends(require("repo.read"))):
    return analysis.application_portfolio(repo_for(ctx))


@router.get("/dashboards/technology")
def tech(ctx: Ctx = Depends(require("repo.read"))):
    return analysis.technology_portfolio(repo_for(ctx))


@router.get("/dashboards/information")
def info(ctx: Ctx = Depends(require("repo.read"))):
    return analysis.information_view(repo_for(ctx))


@router.get("/dashboards/integration")
def integ(ctx: Ctx = Depends(require("repo.read"))):
    return analysis.integration_view(repo_for(ctx))


@router.get("/dashboards/discovery")
def discovery(ctx: Ctx = Depends(require("repo.read"))):
    return analysis.discovery_progress(repo_for(ctx), _pending_questions(ctx))


@router.get("/dashboards/capabilities")
def capabilities(state: str = "as_is", ctx: Ctx = Depends(require("repo.read"))):
    return analysis.capability_map(repo_for(ctx), state)


@router.get("/diagrams/{view}")
def diagram(view: str, state: str = "as_is", focus: str | None = None, depth: int = Query(2, ge=1, le=4),
            include_unverified: bool = True, ctx: Ctx = Depends(require("repo.read"))):
    try:
        return diagrams.build_view(repo_for(ctx), view, state, focus, depth, include_unverified)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.get("/analysis/findings")
def findings(ctx: Ctx = Depends(require("repo.read"))):
    repo = repo_for(ctx)
    fnds = analysis.findings(repo)
    # validation status comes from promoted gap records
    gaps = {e.source_ref.get("finding_id"): e for e in repo.find(entity_type="gap", include_inactive=True) if e.source_ref}
    for f in fnds:
        g = gaps.get(f["id"])
        if g:
            f["validation_status"] = {"verified": "validated", "rejected": "dismissed"}.get(g.status, "under_review")
            f["gap_id"] = g.id
    return {"findings": fnds, "completeness": analysis.completeness_by_domain(repo)}


class PromoteIn(BaseModel):
    finding_id: str
    decision: str = "validate"  # validate | dismiss | review


@router.post("/analysis/findings/promote")
def promote(body: PromoteIn, ctx: Ctx = Depends(require("analysis.run"))):
    """Record a finding as an architecture gap (validated, dismissed or under review) with links to its evidence."""
    repo = repo_for(ctx)
    f = next((x for x in analysis.findings(repo) if x["id"] == body.finding_id), None)
    if not f:
        raise HTTPException(404, "Finding no longer applies (the repository changed)")
    existing = next((e for e in repo.find(entity_type="gap", include_inactive=True) if (e.source_ref or {}).get("finding_id") == f["id"]), None)
    status = {"validate": "verified", "dismiss": "rejected", "review": "pending_validation"}.get(body.decision)
    if not status:
        raise HTTPException(422, "decision must be validate, dismiss or review")
    if existing:
        repo.set_status(existing.id, status, f"Finding {body.decision}d")
        gap = existing
    else:
        gap = repo.create_entity("gap", f["title"][:300], description=f["explanation"], state="as_is", status=status,
                                 attributes={"gap_type": f["domain"] if f["domain"] in ("capability", "application", "information", "integration", "technology", "security") else "application",
                                             "severity": f["severity"], "evidence": "; ".join(e["name"] for e in f["evidence"]),
                                             "classification": f["classification"]},
                                 confidence=f["confidence"], source="inference", source_ref={"finding_id": f["id"], "rule": f["rule"]},
                                 allow_duplicate=True)
        for ev in f["evidence"][:20]:
            try:
                repo.create_relationship(gap.id, ev["id"], "affects", status="verified" if status == "verified" else "proposed", source="inference")
            except RepoError:
                pass
    ctx.db.commit()
    return entity_dict(gap)


@router.get("/analysis/portfolio")
def portfolio(ctx: Ctx = Depends(require("repo.read"))):
    a = analysis.application_portfolio(repo_for(ctx))
    return {"time": a["time"], "redundant": a["redundant"], "legacy": a["legacy"]}


class InitiativeGenIn(BaseModel):
    finding_ids: list[str] | None = None


@router.post("/roadmap/generate")
def generate_roadmap(body: InitiativeGenIn, ctx: Ctx = Depends(require("analysis.run"))):
    repo = repo_for(ctx)
    ops = analysis.generate_initiatives(repo, body.finding_ids)
    if not ops:
        return {"proposal": None, "message": "No gaps that translate into initiatives were found."}
    p = create_proposal(repo, "Roadmap draft generated from analysis findings", "analysis", ops, agent="roadmap", created_by=ctx.user.id)
    record_usage(ctx.db, ctx.tenant, ctx.user.id, "analysis", 0)
    ctx.db.commit()
    return {"proposal": proposal_dict(p)}


@router.get("/roadmap")
def roadmap(ctx: Ctx = Depends(require("repo.read"))):
    repo = repo_for(ctx)
    inits = repo.find(entity_type="initiative")
    links = {}
    names = {e.id: e for e in repo.find()}
    for r in repo.relationships():
        if r.rel_type in ("addresses", "depends_on") and r.source_id in {i.id for i in inits}:
            other = names.get(r.target_id)
            if other:
                links.setdefault(r.source_id, []).append({"type": r.rel_type, "id": other.id, "name": other.name, "entity_type": other.entity_type})
    return {"initiatives": [{**entity_dict(i), "links": links.get(i.id, [])} for i in inits],
            "objectives": [entity_dict(o) for o in repo.find(entity_type="objective")]}


class ApprovalIn(BaseModel):
    approval: str  # approved | rejected | draft


@router.post("/roadmap/{initiative_id}/approval")
def approve_initiative(initiative_id: str, body: ApprovalIn, ctx: Ctx = Depends(require("roadmap.approve"))):
    if body.approval not in ("approved", "rejected", "draft"):
        raise HTTPException(422, "Invalid approval")
    repo = repo_for(ctx)
    try:
        e = repo.get(initiative_id)
        if e.entity_type != "initiative":
            raise HTTPException(404, "Not an initiative")
        status = {"approved": "verified", "rejected": "rejected", "draft": "proposed"}[body.approval]
        repo.update_entity(e.id, changes={"attributes": {"approval": body.approval}, "status": status},
                           summary=f"Roadmap decision: {body.approval}")
    except RepoError:
        raise HTTPException(404, "Not found")
    ctx.db.commit()
    return entity_dict(e)


@router.get("/reports")
def report_types(ctx: Ctx = Depends(require("reports.export"))):
    return [{"key": k, "title": v[0], "formats": ["pdf", "xlsx", "pptx", "csv"]} for k, v in reports.REPORT_TYPES.items()]


MEDIA = {"pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation", "csv": "text/csv"}


@router.get("/reports/{report_type}")
def render_report(report_type: str, format: str = "pdf", ctx: Ctx = Depends(require("reports.export"))):
    if format not in MEDIA:
        raise HTTPException(422, "Unsupported format")
    repo = repo_for(ctx)
    try:
        data = reports.collect(repo, ctx.tenant.name, report_type)
    except ValueError:
        raise HTTPException(404, "Unknown report")
    body = {"pdf": reports.render_pdf, "xlsx": reports.render_xlsx, "pptx": reports.render_pptx, "csv": reports.render_csv}[format](data)
    repo.audit("report.export", "report", None, f"Exported {data['title']} ({format})")
    record_usage(ctx.db, ctx.tenant, ctx.user.id, "report", 0)
    ctx.db.commit()
    fname = re.sub(r"[^\w]+", "_", f"{ctx.tenant.name}_{data['title']}")[:100] + f".{format}"
    return Response(body, media_type=MEDIA[format], headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/repository.xlsx")
def export_repository_xlsx(ctx: Ctx = Depends(require("reports.export"))):
    repo = repo_for(ctx)
    body = reports.repository_xlsx(repo)
    repo.audit("repository.export", "repository", None, "Exported repository (xlsx)")
    ctx.db.commit()
    return Response(body, media_type=MEDIA["xlsx"], headers={"Content-Disposition": 'attachment; filename="repository.xlsx"'})


@router.get("/export/repository.csv")
def export_repository_csv(entity_type: str | None = None, ctx: Ctx = Depends(require("reports.export"))):
    body = reports.repository_csv(repo_for(ctx), entity_type)
    return Response(body, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="repository.csv"'})
