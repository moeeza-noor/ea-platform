"""Architecture repository service — the single write path for EA data.

Every mutation:
* is scoped to one tenant,
* validates against the metamodel,
* bumps the entity version and stores a snapshot,
* writes an audit entry identifying the human or agent actor.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..core.models import AuditLog, ChangeProposal, Entity, EntityVersion, Relationship, now
from ..ea import metamodel as mm


class RepoError(ValueError):
    pass


@dataclass
class Actor:
    type: str  # user | agent | system
    id: str | None
    label: str


def normalize(name: str) -> str:
    n = name.lower().strip()
    n = re.sub(r"[^\w\s/&+.-]", "", n)
    n = re.sub(r"\s+", " ", n)
    return n


def entity_dict(e: Entity, with_completeness: bool = True) -> dict:
    d = {
        "id": e.id, "entity_type": e.entity_type, "domain": e.domain, "name": e.name,
        "description": e.description, "state": e.state, "status": e.status, "lifecycle": e.lifecycle,
        "attributes": e.attributes or {}, "confidence": e.confidence, "source": e.source,
        "source_ref": e.source_ref or {}, "owner": e.owner, "version": e.version,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "updated_at": e.updated_at.isoformat() if e.updated_at else None,
        "verified_at": e.verified_at.isoformat() if e.verified_at else None,
    }
    if with_completeness:
        d["completeness"] = mm.completeness(e.entity_type, e.attributes or {})
        d["missing"] = [a.name for a in mm.missing_key_attributes(e.entity_type, e.attributes or {})]
    return d


def rel_dict(r: Relationship) -> dict:
    return {
        "id": r.id, "source_id": r.source_id, "target_id": r.target_id, "rel_type": r.rel_type,
        "state": r.state, "status": r.status, "attributes": r.attributes or {}, "confidence": r.confidence,
        "source": r.source, "created_at": r.created_at.isoformat() if r.created_at else None,
    }


class Repository:
    def __init__(self, db: Session, tenant_id: str, actor: Actor):
        if not tenant_id:
            raise RepoError("tenant required")
        self.db = db
        self.tenant_id = tenant_id
        self.actor = actor

    # ------------------------------------------------------------------ audit
    def audit(self, action: str, object_type: str, object_id: str | None, summary: str,
              before: dict | None = None, after: dict | None = None) -> None:
        self.db.add(AuditLog(
            tenant_id=self.tenant_id, actor_type=self.actor.type, actor_id=self.actor.id,
            actor_label=self.actor.label, action=action, object_type=object_type, object_id=object_id,
            summary=summary, before=before, after=after,
        ))

    # ------------------------------------------------------------------ queries
    def q_entities(self):
        return select(Entity).where(Entity.tenant_id == self.tenant_id)

    def get(self, entity_id: str) -> Entity:
        e = self.db.scalar(self.q_entities().where(Entity.id == entity_id))
        if not e:
            raise RepoError("Entity not found")
        return e

    def find(self, entity_type: str | None = None, state: str | None = None, include_inactive: bool = False,
             search: str | None = None) -> list[Entity]:
        q = self.q_entities()
        if entity_type:
            q = q.where(Entity.entity_type == entity_type)
        if state:
            q = q.where(Entity.state == state)
        if not include_inactive:
            q = q.where(Entity.status.notin_(["rejected", "superseded"]))
        if search:
            like = f"%{search.lower()}%"
            q = q.where(or_(Entity.normalized_name.like(like), Entity.description.ilike(like)))
        return list(self.db.scalars(q.order_by(Entity.entity_type, Entity.name)))

    def find_duplicates(self, entity_type: str, name: str, state: str = "as_is", threshold: float = 0.88) -> list[Entity]:
        norm = normalize(name)
        out = []
        for e in self.find(entity_type=entity_type, state=state):
            if e.normalized_name == norm:
                out.insert(0, e)
                continue
            ratio = SequenceMatcher(None, e.normalized_name, norm).ratio()
            if ratio >= threshold:
                out.append(e)
        return out

    def relationships(self, entity_id: str | None = None, include_inactive: bool = False) -> list[Relationship]:
        q = select(Relationship).where(Relationship.tenant_id == self.tenant_id)
        if entity_id:
            q = q.where(or_(Relationship.source_id == entity_id, Relationship.target_id == entity_id))
        if not include_inactive:
            q = q.where(Relationship.status.notin_(["rejected", "superseded"]))
        return list(self.db.scalars(q))

    def versions(self, entity_id: str) -> list[EntityVersion]:
        self.get(entity_id)
        return list(self.db.scalars(select(EntityVersion).where(
            EntityVersion.tenant_id == self.tenant_id, EntityVersion.entity_id == entity_id
        ).order_by(EntityVersion.version.desc())))

    # ------------------------------------------------------------------ mutations
    def _snapshot(self, e: Entity, summary: str) -> None:
        self.db.add(EntityVersion(
            tenant_id=self.tenant_id, entity_id=e.id, version=e.version,
            snapshot=entity_dict(e, with_completeness=False), change_summary=summary,
            actor_type=self.actor.type, actor_id=self.actor.id,
        ))

    def create_entity(self, entity_type: str, name: str, *, attributes: dict | None = None, description: str = "",
                      state: str = "as_is", status: str = "proposed", lifecycle: str | None = None,
                      confidence: float = 0.7, source: str = "manual", source_ref: dict | None = None,
                      owner: str = "", allow_duplicate: bool = False) -> Entity:
        et = mm.entity_type(entity_type)
        name = (name or "").strip()
        if not name or len(name) > 300:
            raise RepoError("Name is required (max 300 characters)")
        if state not in mm.STATES:
            raise RepoError("Invalid state")
        if status not in mm.STATUSES:
            raise RepoError("Invalid status")
        if lifecycle and lifecycle not in mm.LIFECYCLES:
            raise RepoError("Invalid lifecycle")
        if not allow_duplicate:
            dupes = [d for d in self.find_duplicates(entity_type, name, state) if d.normalized_name == normalize(name)]
            if dupes:
                raise RepoError(f"A {et.label.lower()} named '{dupes[0].name}' already exists")
        if et.lifecycle and not lifecycle:
            lifecycle = "active" if state == "as_is" else "planned"
        e = Entity(
            tenant_id=self.tenant_id, entity_type=entity_type, domain=et.domain, name=name,
            normalized_name=normalize(name), description=description or "", state=state, status=status,
            lifecycle=lifecycle, attributes=mm.clean_attributes(entity_type, attributes or {}),
            confidence=max(0.0, min(1.0, confidence)), source=source, source_ref=source_ref or {},
            owner=owner or "", version=1, created_by=self.actor.id if self.actor.type == "user" else None,
        )
        if status == "verified":
            e.verified_by, e.verified_at = self.actor.id, now()
        self.db.add(e)
        self.db.flush()
        self._snapshot(e, "Created")
        self.audit("entity.create", entity_type, e.id, f"Created {et.label.lower()} '{name}' ({status})",
                   after=entity_dict(e, False))
        return e

    def update_entity(self, entity_id: str, *, changes: dict, summary: str = "") -> Entity:
        e = self.get(entity_id)
        before = entity_dict(e, False)
        changed: list[str] = []
        if "name" in changes and changes["name"] and changes["name"] != e.name:
            e.name = changes["name"].strip()
            e.normalized_name = normalize(e.name)
            changed.append("name")
        for f in ("description", "owner"):
            if f in changes and changes[f] is not None and changes[f] != getattr(e, f):
                setattr(e, f, changes[f])
                changed.append(f)
        if "lifecycle" in changes and changes["lifecycle"] != e.lifecycle:
            if changes["lifecycle"] and changes["lifecycle"] not in mm.LIFECYCLES:
                raise RepoError("Invalid lifecycle")
            e.lifecycle = changes["lifecycle"]
            changed.append("lifecycle")
        if "status" in changes and changes["status"] != e.status:
            if changes["status"] not in mm.STATUSES:
                raise RepoError("Invalid status")
            e.status = changes["status"]
            if e.status == "verified":
                e.verified_by, e.verified_at = self.actor.id, now()
            changed.append("status")
        if "confidence" in changes and changes["confidence"] is not None:
            e.confidence = max(0.0, min(1.0, float(changes["confidence"])))
        if "attributes" in changes and changes["attributes"]:
            merged = dict(e.attributes or {})
            incoming = mm.clean_attributes(e.entity_type, changes["attributes"])
            extra = merged.get("extra", {})
            if "extra" in incoming:
                extra = {**extra, **incoming.pop("extra")}
            for k, v in incoming.items():
                if merged.get(k) != v:
                    merged[k] = v
                    changed.append(k)
            for k in changes.get("remove_attributes", []) or []:
                if k in merged:
                    merged.pop(k)
                    changed.append(k)
            if extra:
                merged["extra"] = extra
            e.attributes = merged
        if not changed:
            return e
        e.version += 1
        e.updated_at = now()
        self.db.flush()
        text = summary or f"Updated {', '.join(changed)}"
        self._snapshot(e, text)
        self.audit("entity.update", e.entity_type, e.id, f"{e.name}: {text}", before=before, after=entity_dict(e, False))
        return e

    def set_status(self, entity_id: str, status: str, note: str = "") -> Entity:
        e = self.update_entity(entity_id, changes={"status": status}, summary=note or f"Status → {status}")
        # relationships of rejected entities are rejected too
        if status == "rejected":
            for r in self.relationships(entity_id):
                r.status = "rejected"
        return e

    def delete_entity(self, entity_id: str) -> None:
        e = self.get(entity_id)
        self.audit("entity.delete", e.entity_type, e.id, f"Deleted '{e.name}'", before=entity_dict(e, False))
        self.db.delete(e)

    def create_relationship(self, source_id: str, target_id: str, rel_type: str, *, state: str = "as_is",
                            status: str = "proposed", attributes: dict | None = None, confidence: float = 0.6,
                            source: str = "manual", source_ref: dict | None = None) -> Relationship:
        if source_id == target_id:
            raise RepoError("A relationship needs two different elements")
        s, t = self.get(source_id), self.get(target_id)
        try:
            mm.validate_relationship(rel_type, s.entity_type, t.entity_type)
        except ValueError as exc:
            raise RepoError(str(exc))
        existing = self.db.scalar(select(Relationship).where(
            Relationship.tenant_id == self.tenant_id, Relationship.source_id == source_id,
            Relationship.target_id == target_id, Relationship.rel_type == rel_type, Relationship.state == state,
            Relationship.status.notin_(["rejected", "superseded"]),
        ))
        if existing:
            return existing
        r = Relationship(tenant_id=self.tenant_id, source_id=source_id, target_id=target_id, rel_type=rel_type,
                         state=state, status=status, attributes=attributes or {}, confidence=confidence,
                         source=source, source_ref=source_ref or {},
                         created_by=self.actor.id if self.actor.type == "user" else None)
        self.db.add(r)
        self.db.flush()
        label = mm.REL_TYPES[rel_type].label
        self.audit("relationship.create", "relationship", r.id, f"{s.name} {label} {t.name} ({status})", after=rel_dict(r))
        return r

    def update_relationship(self, rel_id: str, changes: dict) -> Relationship:
        r = self.db.scalar(select(Relationship).where(Relationship.tenant_id == self.tenant_id, Relationship.id == rel_id))
        if not r:
            raise RepoError("Relationship not found")
        before = rel_dict(r)
        for f in ("status", "state", "confidence"):
            if f in changes and changes[f] is not None:
                setattr(r, f, changes[f])
        if changes.get("attributes"):
            r.attributes = {**(r.attributes or {}), **changes["attributes"]}
        self.db.flush()
        self.audit("relationship.update", "relationship", r.id, "Relationship updated", before=before, after=rel_dict(r))
        return r

    def delete_relationship(self, rel_id: str) -> None:
        r = self.db.scalar(select(Relationship).where(Relationship.tenant_id == self.tenant_id, Relationship.id == rel_id))
        if not r:
            raise RepoError("Relationship not found")
        self.audit("relationship.delete", "relationship", r.id, "Relationship deleted", before=rel_dict(r))
        self.db.delete(r)


# ====================================================================== proposals

def op_needs_approval(repo: Repository, op: dict) -> bool:
    """New drafts are written immediately as 'proposed'. Changes to verified data wait for approval."""
    kind = op["kind"]
    if kind in ("create_entity", "create_relationship"):
        return False
    if kind == "update_relationship":
        r = repo.db.get(Relationship, op.get("relationship_id"))
        return not r or r.tenant_id != repo.tenant_id or r.status == "verified"
    target = op.get("entity_id")
    if not target:
        return True
    try:
        e = repo.get(target)
    except RepoError:
        return True
    return e.status == "verified" or kind in ("supersede", "change_lifecycle")


def apply_operation(repo: Repository, op: dict, ref_map: dict[str, str]) -> dict:
    """Apply one proposal operation. `ref_map` resolves temporary refs (e.g. 'new:0') to ids."""
    kind = op["kind"]
    p = op.get("payload", {})

    def rid(v):
        return ref_map.get(v, v) if isinstance(v, str) else v

    if kind == "create_entity":
        existing = repo.find_duplicates(p["entity_type"], p["name"], p.get("state", "as_is"))
        exact = [e for e in existing if e.normalized_name == normalize(p["name"])]
        if exact:
            e = exact[0]
            if p.get("attributes"):
                repo.update_entity(e.id, changes={"attributes": p["attributes"]}, summary="Enriched from conversation")
        else:
            e = repo.create_entity(
                p["entity_type"], p["name"], attributes=p.get("attributes"), description=p.get("description", ""),
                state=p.get("state", "as_is"), status="proposed", lifecycle=p.get("lifecycle"),
                confidence=p.get("confidence", 0.7), source=p.get("source", "conversation"),
                source_ref=p.get("source_ref", {}), allow_duplicate=True,
            )
        if op.get("ref"):
            ref_map[op["ref"]] = e.id
        return {"entity_id": e.id}
    if kind == "update_entity":
        e = repo.update_entity(rid(op["entity_id"]), changes=p, summary=op.get("summary", ""))
        return {"entity_id": e.id}
    if kind == "change_lifecycle":
        e = repo.update_entity(rid(op["entity_id"]), changes={"lifecycle": p["lifecycle"], **({"attributes": p["attributes"]} if p.get("attributes") else {})},
                               summary=op.get("summary", f"Lifecycle → {p['lifecycle']}"))
        return {"entity_id": e.id}
    if kind == "supersede":
        old_id, new_id = rid(op["entity_id"]), rid(p["replacement_id"])
        old = repo.update_entity(old_id, changes={"lifecycle": "retired", "status": "superseded"},
                                 summary=op.get("summary", "Superseded"))
        moved = 0
        if new_id:
            for r in repo.relationships(old_id):
                if r.rel_type == "replaces":
                    continue
                s = new_id if r.source_id == old_id else r.source_id
                t = new_id if r.target_id == old_id else r.target_id
                if s == t:
                    continue
                try:
                    repo.create_relationship(s, t, r.rel_type, state=r.state, status="proposed",
                                             attributes=r.attributes, confidence=r.confidence * 0.9,
                                             source="inference", source_ref={"carried_from": r.id})
                    moved += 1
                except RepoError:
                    pass
                r.status = "superseded"
            repo.create_relationship(new_id, old_id, "replaces", state="as_is", status="proposed",
                                     source="conversation", confidence=0.9)
        return {"entity_id": old.id, "relationships_moved": moved}
    if kind == "create_relationship":
        r = repo.create_relationship(rid(p["source_id"]), rid(p["target_id"]), p["rel_type"],
                                     state=p.get("state", "as_is"), attributes=p.get("attributes"),
                                     confidence=p.get("confidence", 0.6), source=p.get("source", "conversation"),
                                     source_ref=p.get("source_ref", {}))
        return {"relationship_id": r.id}
    if kind == "update_relationship":
        r = repo.update_relationship(rid(op["relationship_id"]), p)
        return {"relationship_id": r.id}
    if kind == "set_status":
        e = repo.set_status(rid(op["entity_id"]), p["status"])
        return {"entity_id": e.id}
    raise RepoError(f"Unknown operation: {kind}")


def describe_operation(repo: "Repository", op: dict, names: dict[str, str]) -> str:
    """Human-readable label for a proposed operation (shown in review queues)."""
    p = op.get("payload", {}) or {}

    def nm(ref):
        if not ref:
            return "?"
        if ref in names:
            return names[ref]
        e = repo.db.get(Entity, ref)
        return e.name if e and e.tenant_id == repo.tenant_id else str(ref)

    kind = op.get("kind")
    if kind == "create_entity":
        et = mm.ENTITY_TYPES.get(p.get("entity_type", ""))
        return f"Add {(et.label if et else p.get('entity_type', 'record')).lower()} '{p.get('name')}'" + (" (TO-BE)" if p.get("state") == "to_be" else "")
    if kind == "update_entity":
        fields = sorted(set(p) - {"attributes"}) + sorted((p.get("attributes") or {}).keys())
        return f"Update {nm(op.get('entity_id'))}: {', '.join(f.replace('_', ' ') for f in fields) or 'details'}"
    if kind == "change_lifecycle":
        return f"Set lifecycle of {nm(op.get('entity_id'))} to {str(p.get('lifecycle', '')).replace('_', ' ')}"
    if kind == "supersede":
        return f"Supersede {nm(op.get('entity_id'))} with {nm(p.get('replacement_id'))}"
    if kind == "create_relationship":
        rt = mm.REL_TYPES.get(p.get("rel_type", ""))
        return f"{nm(p.get('source_id'))} {rt.label if rt else p.get('rel_type')} {nm(p.get('target_id'))}"
    if kind == "update_relationship":
        return f"Update integration details: {', '.join((p.get('attributes') or {}).keys()) or 'attributes'}"
    if kind == "set_status":
        return f"Set status of {nm(op.get('entity_id'))} to {p.get('status')}"
    return str(kind)


def create_proposal(repo: Repository, title: str, origin: str, operations: list[dict], *, agent: str = "",
                    origin_ref: dict | None = None, created_by: str | None = None) -> ChangeProposal:
    """Persist a proposal and immediately apply operations that only create drafts."""
    ref_map: dict[str, str] = {}
    names = {op["ref"]: op.get("payload", {}).get("name", "") for op in operations if op.get("ref")}
    for op in operations:
        op.setdefault("label", describe_operation(repo, op, names))
    for i, op in enumerate(operations):
        op.setdefault("id", f"op{i}")
        op.setdefault("decision", "pending")
        op["requires_approval"] = op_needs_approval(repo, op)
        if not op["requires_approval"]:
            try:
                op["result"] = apply_operation(repo, op, ref_map)
                op["decision"] = "applied_as_draft"
            except (RepoError, KeyError, ValueError) as exc:
                op["decision"] = "failed"
                op["error"] = str(exc)
    # resolve any refs used by deferred ops
    for op in operations:
        if op["decision"] == "pending":
            if op.get("entity_id") in ref_map:
                op["entity_id"] = ref_map[op["entity_id"]]
            pl = op.get("payload", {})
            for k in ("source_id", "target_id", "replacement_id"):
                if pl.get(k) in ref_map:
                    pl[k] = ref_map[pl[k]]
    p = ChangeProposal(tenant_id=repo.tenant_id, title=title[:300], origin=origin, origin_ref=origin_ref or {},
                       operations=operations, agent=agent, created_by=created_by,
                       status=_proposal_status(operations))
    repo.db.add(p)
    repo.db.flush()
    repo.audit("proposal.create", "proposal", p.id, f"{title} ({len(operations)} operations)")
    return p


def _proposal_status(ops: list[dict]) -> str:
    if not ops:
        return "approved"
    decisions = {o["decision"] for o in ops}
    if decisions & {"pending", "applied_as_draft"}:
        return "partially_approved" if decisions & {"applied", "rejected"} else "pending"
    if "applied" not in decisions:
        return "rejected"
    return "approved"


def decide_proposal(repo: Repository, proposal: ChangeProposal, decisions: dict[str, str], decided_by: str) -> ChangeProposal:
    """decisions: op_id → 'approve' | 'reject'. Approving a draft verifies it; rejecting it rejects the record."""
    ops = [dict(o) for o in proposal.operations]
    ref_map: dict[str, str] = {}
    for op in ops:
        choice = decisions.get(op["id"])
        if not choice:
            continue
        if choice not in ("approve", "reject"):
            raise RepoError("Decision must be approve or reject")
        if op["decision"] == "applied_as_draft":
            res = op.get("result", {})
            if choice == "approve":
                if res.get("entity_id"):
                    repo.set_status(res["entity_id"], "verified", "Verified via proposal approval")
                if res.get("relationship_id"):
                    repo.update_relationship(res["relationship_id"], {"status": "verified"})
                op["decision"] = "applied"
            else:
                if res.get("entity_id"):
                    repo.set_status(res["entity_id"], "rejected", "Rejected via proposal review")
                if res.get("relationship_id"):
                    repo.update_relationship(res["relationship_id"], {"status": "rejected"})
                op["decision"] = "rejected"
        elif op["decision"] == "pending":
            if choice == "approve":
                op["result"] = apply_operation(repo, op, ref_map)
                op["decision"] = "applied"
            else:
                op["decision"] = "rejected"
        op["decided_by"] = decided_by
        op["decided_at"] = datetime.now(timezone.utc).isoformat()
    proposal.operations = ops
    proposal.status = _proposal_status(ops)
    proposal.decided_by = decided_by
    proposal.decided_at = now()
    repo.db.flush()
    repo.audit("proposal.decide", "proposal", proposal.id,
               f"Decisions on '{proposal.title}': " + ", ".join(f"{k}={v}" for k, v in decisions.items()))
    return proposal


def proposal_dict(p: ChangeProposal) -> dict:
    return {
        "id": p.id, "title": p.title, "origin": p.origin, "origin_ref": p.origin_ref, "status": p.status,
        "operations": p.operations, "agent": p.agent, "created_at": p.created_at.isoformat() if p.created_at else None,
        "decided_at": p.decided_at.isoformat() if p.decided_at else None,
    }
