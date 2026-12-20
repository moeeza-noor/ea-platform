from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..core.deps import Ctx, require
from ..core.models import AuditLog, ChangeProposal, Snapshot
from ..ea import knowledge as kb
from ..ea import metamodel as mm
from ..services.repository import (
    Actor, RepoError, Repository, decide_proposal, entity_dict, proposal_dict, rel_dict,
)

router = APIRouter(prefix="/api", tags=["repository"])


def repo_for(ctx: Ctx) -> Repository:
    label = ctx.user.full_name + (" (consultant)" if ctx.via_consultant_grant else "")
    return Repository(ctx.db, ctx.tenant_id, Actor("user", ctx.user.id, label))


def _err(exc: Exception):
    raise HTTPException(422, str(exc))


@router.get("/metamodel")
def metamodel(ctx: Ctx = Depends(require("repo.read"))):
    return {**mm.metamodel_dict(), "industries": [{"key": p.key, "label": p.label} for p in kb.INDUSTRY_PACKS.values()],
            "frameworks": kb.FRAMEWORKS}


@router.get("/entities")
def list_entities(entity_type: str | None = None, domain: str | None = None, state: str | None = None,
                  status: str | None = None, q: str | None = None, include_inactive: bool = False,
                  ctx: Ctx = Depends(require("repo.read"))):
    repo = repo_for(ctx)
    ents = repo.find(entity_type=entity_type, state=state, include_inactive=include_inactive or status in ("rejected", "superseded"), search=q)
    if domain:
        ents = [e for e in ents if e.domain == domain]
    if status:
        ents = [e for e in ents if e.status == status]
    rels = repo.relationships()
    deg: dict[str, int] = {}
    for r in rels:
        deg[r.source_id] = deg.get(r.source_id, 0) + 1
        deg[r.target_id] = deg.get(r.target_id, 0) + 1
    return [{**entity_dict(e), "relationship_count": deg.get(e.id, 0)} for e in ents]


class EntityIn(BaseModel):
    entity_type: str
    name: str = Field(min_length=1, max_length=300)
    description: str = ""
    state: str = "as_is"
    lifecycle: str | None = None
    attributes: dict[str, Any] = {}
    owner: str = ""
    verified: bool = False


@router.post("/entities")
def create_entity(body: EntityIn, ctx: Ctx = Depends(require("repo.write"))):
    repo = repo_for(ctx)
    status = "verified" if body.verified and ctx.can("repo.approve") else "proposed"
    try:
        e = repo.create_entity(body.entity_type, body.name, attributes=body.attributes, description=body.description,
                               state=body.state, lifecycle=body.lifecycle, owner=body.owner, status=status,
                               confidence=1.0 if status == "verified" else 0.9, source="manual")
    except (RepoError, ValueError) as exc:
        _err(exc)
    ctx.db.commit()
    return entity_dict(e)


@router.get("/entities/{entity_id}")
def get_entity(entity_id: str, ctx: Ctx = Depends(require("repo.read"))):
    repo = repo_for(ctx)
    try:
        e = repo.get(entity_id)
    except RepoError:
        raise HTTPException(404, "Not found")
    rels = repo.relationships(e.id, include_inactive=True)
    names = {x.id: x for x in repo.find(include_inactive=True)}
    related = []
    for r in rels:
        other_id = r.target_id if r.source_id == e.id else r.source_id
        other = names.get(other_id)
        rt = mm.REL_TYPES[r.rel_type]
        related.append({**rel_dict(r), "direction": "out" if r.source_id == e.id else "in",
                        "label": rt.label if r.source_id == e.id else (rt.inverse_label or rt.label),
                        "other": {"id": other_id, "name": other.name if other else "?", "type": other.entity_type if other else "?",
                                  "status": other.status if other else None}})
    versions = [{"version": v.version, "summary": v.change_summary, "actor_type": v.actor_type, "actor_id": v.actor_id,
                 "created_at": v.created_at.isoformat(), "snapshot": v.snapshot} for v in repo.versions(e.id)]
    dupes = [entity_dict(d, False) for d in repo.find_duplicates(e.entity_type, e.name, e.state) if d.id != e.id]
    return {"entity": entity_dict(e), "relationships": related, "versions": versions, "possible_duplicates": dupes,
            "metamodel": next(t for t in mm.metamodel_dict()["entity_types"] if t["key"] == e.entity_type)}


class EntityPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    lifecycle: str | None = None
    owner: str | None = None
    attributes: dict[str, Any] | None = None
    remove_attributes: list[str] | None = None
    status: str | None = None


@router.patch("/entities/{entity_id}")
def patch_entity(entity_id: str, body: EntityPatch, ctx: Ctx = Depends(require("repo.write"))):
    repo = repo_for(ctx)
    changes = body.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"] in ("verified", "rejected") and not ctx.can("repo.approve"):
        raise HTTPException(403, "Only architects and administrators can verify or reject records")
    try:
        e = repo.update_entity(entity_id, changes=changes, summary="Edited manually")
    except RepoError as exc:
        _err(exc)
    ctx.db.commit()
    return entity_dict(e)


class StatusIn(BaseModel):
    status: str
    note: str = ""


@router.post("/entities/{entity_id}/status")
def set_status(entity_id: str, body: StatusIn, ctx: Ctx = Depends(require("repo.approve"))):
    repo = repo_for(ctx)
    try:
        e = repo.set_status(entity_id, body.status, body.note)
    except RepoError as exc:
        _err(exc)
    ctx.db.commit()
    return entity_dict(e)


class BulkStatusIn(BaseModel):
    ids: list[str]
    status: str


@router.post("/entities/bulk-status")
def bulk_status(body: BulkStatusIn, ctx: Ctx = Depends(require("repo.approve"))):
    repo = repo_for(ctx)
    done = 0
    for eid in body.ids[:500]:
        try:
            repo.set_status(eid, body.status, "Bulk review")
            done += 1
        except RepoError:
            pass
    ctx.db.commit()
    return {"updated": done}


@router.delete("/entities/{entity_id}")
def delete_entity(entity_id: str, ctx: Ctx = Depends(require("repo.delete"))):
    repo = repo_for(ctx)
    try:
        repo.delete_entity(entity_id)
    except RepoError:
        raise HTTPException(404, "Not found")
    ctx.db.commit()
    return {"ok": True}


@router.get("/relationships")
def list_relationships(ctx: Ctx = Depends(require("repo.read"))):
    return [rel_dict(r) for r in repo_for(ctx).relationships()]


class RelIn(BaseModel):
    source_id: str
    target_id: str
    rel_type: str
    state: str = "as_is"
    attributes: dict[str, Any] = {}


@router.post("/relationships")
def create_relationship(body: RelIn, ctx: Ctx = Depends(require("repo.write"))):
    repo = repo_for(ctx)
    status = "verified" if ctx.can("repo.approve") else "proposed"
    try:
        r = repo.create_relationship(body.source_id, body.target_id, body.rel_type, state=body.state,
                                     attributes=body.attributes, status=status, confidence=1.0, source="manual")
    except RepoError as exc:
        _err(exc)
    ctx.db.commit()
    return rel_dict(r)


class RelPatch(BaseModel):
    status: str | None = None
    attributes: dict[str, Any] | None = None


@router.patch("/relationships/{rel_id}")
def patch_relationship(rel_id: str, body: RelPatch, ctx: Ctx = Depends(require("repo.write"))):
    if body.status in ("verified", "rejected") and not ctx.can("repo.approve"):
        raise HTTPException(403, "Only architects and administrators can verify or reject relationships")
    try:
        r = repo_for(ctx).update_relationship(rel_id, body.model_dump(exclude_unset=True))
    except RepoError as exc:
        _err(exc)
    ctx.db.commit()
    return rel_dict(r)


@router.delete("/relationships/{rel_id}")
def delete_relationship(rel_id: str, ctx: Ctx = Depends(require("repo.delete"))):
    try:
        repo_for(ctx).delete_relationship(rel_id)
    except RepoError:
        raise HTTPException(404, "Not found")
    ctx.db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ proposals (human-in-the-loop)

@router.get("/proposals")
def list_proposals(status: str | None = None, limit: int = Query(100, le=500), ctx: Ctx = Depends(require("repo.read"))):
    q = select(ChangeProposal).where(ChangeProposal.tenant_id == ctx.tenant_id)
    if status == "open":
        q = q.where(ChangeProposal.status.in_(["pending", "partially_approved"]))
    elif status:
        q = q.where(ChangeProposal.status == status)
    return [proposal_dict(p) for p in ctx.db.scalars(q.order_by(ChangeProposal.created_at.desc()).limit(limit))]


@router.get("/proposals/{pid}")
def get_proposal(pid: str, ctx: Ctx = Depends(require("repo.read"))):
    p = ctx.db.scalar(select(ChangeProposal).where(ChangeProposal.tenant_id == ctx.tenant_id, ChangeProposal.id == pid))
    if not p:
        raise HTTPException(404, "Not found")
    return proposal_dict(p)


class DecisionIn(BaseModel):
    decisions: dict[str, str] = {}
    all: str | None = None  # approve | reject


@router.post("/proposals/{pid}/decide")
def decide(pid: str, body: DecisionIn, ctx: Ctx = Depends(require("repo.approve"))):
    p = ctx.db.scalar(select(ChangeProposal).where(ChangeProposal.tenant_id == ctx.tenant_id, ChangeProposal.id == pid))
    if not p:
        raise HTTPException(404, "Not found")
    decisions = dict(body.decisions)
    if body.all in ("approve", "reject"):
        for op in p.operations:
            if op["decision"] in ("pending", "applied_as_draft"):
                decisions.setdefault(op["id"], body.all)
    repo = repo_for(ctx)
    try:
        decide_proposal(repo, p, decisions, ctx.user.id)
    except (RepoError, KeyError) as exc:
        ctx.db.rollback()
        _err(exc)
    ctx.db.commit()
    return proposal_dict(p)


# ------------------------------------------------------------------ audit & snapshots

@router.get("/audit")
def audit(limit: int = Query(200, le=1000), object_id: str | None = None, actor_type: str | None = None,
          ctx: Ctx = Depends(require("audit.read"))):
    q = select(AuditLog).where(AuditLog.tenant_id == ctx.tenant_id)
    if object_id:
        q = q.where(AuditLog.object_id == object_id)
    if actor_type:
        q = q.where(AuditLog.actor_type == actor_type)
    return [{"id": a.id, "actor_type": a.actor_type, "actor_label": a.actor_label, "action": a.action, "object_type": a.object_type,
             "object_id": a.object_id, "summary": a.summary, "created_at": a.created_at.isoformat(), "before": a.before, "after": a.after}
            for a in ctx.db.scalars(q.order_by(AuditLog.created_at.desc()).limit(limit))]


class SnapshotIn(BaseModel):
    label: str = Field(min_length=1, max_length=200)


def _repo_state(repo: Repository) -> dict:
    return {"entities": [entity_dict(e, False) for e in repo.find(include_inactive=True)],
            "relationships": [rel_dict(r) for r in repo.relationships(include_inactive=True)]}


@router.post("/snapshots")
def create_snapshot(body: SnapshotIn, ctx: Ctx = Depends(require("repo.write"))):
    repo = repo_for(ctx)
    s = Snapshot(tenant_id=ctx.tenant_id, label=body.label, data=_repo_state(repo), created_by=ctx.user.id)
    ctx.db.add(s)
    repo.audit("snapshot.create", "snapshot", None, f"Snapshot '{body.label}'")
    ctx.db.commit()
    return {"id": s.id, "label": s.label, "created_at": s.created_at.isoformat()}


@router.get("/snapshots")
def list_snapshots(ctx: Ctx = Depends(require("repo.read"))):
    return [{"id": s.id, "label": s.label, "created_at": s.created_at.isoformat(), "entities": len(s.data.get("entities", []))}
            for s in ctx.db.scalars(select(Snapshot).where(Snapshot.tenant_id == ctx.tenant_id).order_by(Snapshot.created_at.desc()))]


@router.get("/snapshots/compare")
def compare(base: str, target: str = "current", ctx: Ctx = Depends(require("repo.read"))):
    def load(sid):
        if sid == "current":
            return _repo_state(repo_for(ctx))
        s = ctx.db.scalar(select(Snapshot).where(Snapshot.tenant_id == ctx.tenant_id, Snapshot.id == sid))
        if not s:
            raise HTTPException(404, "Snapshot not found")
        return s.data
    a, b = load(base), load(target)
    ea, eb = {e["id"]: e for e in a["entities"]}, {e["id"]: e for e in b["entities"]}
    changed = []
    for i in set(ea) & set(eb):
        x, y = ea[i], eb[i]
        diffs = {k: [x.get(k), y.get(k)] for k in ("name", "status", "lifecycle", "state") if x.get(k) != y.get(k)}
        ad = {k: [x["attributes"].get(k), y["attributes"].get(k)] for k in set(x["attributes"]) | set(y["attributes"])
              if x["attributes"].get(k) != y["attributes"].get(k) and k != "extra"}
        if diffs or ad:
            changed.append({"id": i, "name": y["name"], "type": y["entity_type"], "fields": diffs, "attributes": ad})
    return {"added": [eb[i] for i in set(eb) - set(ea)], "removed": [ea[i] for i in set(ea) - set(eb)], "changed": changed,
            "relationships_added": len({r["id"] for r in b["relationships"]} - {r["id"] for r in a["relationships"]}),
            "relationships_removed": len({r["id"] for r in a["relationships"]} - {r["id"] for r in b["relationships"]})}
