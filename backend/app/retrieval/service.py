"""Retrieval as used by the API and the agents: keep the index current, search, and resolve each hit to its
source record or document so answers can cite it."""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.models import Document, Entity
from . import index
from .embeddings import Embedder, EmbeddingError, get_embedder

log = logging.getLogger("ea.retrieval")


def refresh(db: Session, tenant_id: str, embedder: Embedder | None = None) -> dict:
    """Index what is missing or stale for this tenant. Cheap when nothing changed."""
    embedder = embedder or get_embedder()
    ents = index.sync_entities(db, tenant_id, embedder)
    docs = index.sync_documents(db, tenant_id, embedder)
    return {"records": ents, "document_passages": docs}


def retrieve(db: Session, tenant_id: str, query: str, kinds=("document", "entity"), limit: int = 8,
             embedder: Embedder | None = None) -> list[dict]:
    embedder = embedder or get_embedder()
    refresh(db, tenant_id, embedder)
    hits = index.search(db, tenant_id, query, embedder, kinds=kinds, limit=limit)
    doc_ids = {h.source_id for h in hits if h.kind == "document"}
    ent_ids = {h.source_id for h in hits if h.kind == "entity"}
    docs = {d.id: d for d in db.scalars(select(Document).where(Document.tenant_id == tenant_id, Document.id.in_(doc_ids)))} if doc_ids else {}
    ents = {e.id: e for e in db.scalars(select(Entity).where(Entity.tenant_id == tenant_id, Entity.id.in_(ent_ids)))} if ent_ids else {}
    out = []
    for h in hits:
        d = h.to_dict()
        if h.kind == "document":
            doc = docs.get(h.source_id)
            if not doc:
                continue
            d["source"] = {"type": "document", "id": doc.id, "filename": doc.filename, "passage": h.chunk_index + 1}
            prefix = f"[{doc.filename}] "
            d["text"] = h.text[len(prefix):] if h.text.startswith(prefix) else h.text
            d["snippet"] = index.snippet(d["text"], query)
        else:
            e = ents.get(h.source_id)
            if not e:
                continue
            d["source"] = {"type": "record", "id": e.id, "name": e.name, "entity_type": e.entity_type,
                           "state": e.state, "status": e.status}
            d["snippet"] = index.snippet(index.record_details(h.text), query, 220)
        out.append(d)
    return out


def safe_retrieve(db: Session, tenant_id: str, query: str, **kw) -> list[dict]:
    """For agents: retrieval must never break a conversation turn."""
    try:
        return retrieve(db, tenant_id, query, **kw)
    except EmbeddingError as exc:
        log.warning("Retrieval unavailable: %s", exc)
        return []


def index_new_document(db: Session, tenant_id: str, doc: Document) -> dict:
    """Index an uploaded document right away. On failure the worker retries later."""
    try:
        n = index.index_document(db, tenant_id, doc, get_embedder())
        return {"indexed": True, "passages": n}
    except EmbeddingError as exc:
        log.warning("Document %s not indexed yet: %s", doc.id, exc)
        return {"indexed": False, "error": str(exc)[:200]}
