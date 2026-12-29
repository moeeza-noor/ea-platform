"""Semantic search over the current workspace's documents and repository records."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from ..core.deps import Ctx, require
from ..retrieval import index, service
from ..retrieval.embeddings import EmbeddingError, get_embedder

router = APIRouter(prefix="/api/search", tags=["search"])

SCOPES = {"all": ("document", "entity"), "documents": ("document",), "records": ("entity",)}


@router.get("")
def search(q: str = Query(..., min_length=2, max_length=500), scope: str = "all", limit: int = Query(10, ge=1, le=30),
           ctx: Ctx = Depends(require("repo.read"))):
    if scope not in SCOPES:
        raise HTTPException(422, f"scope must be one of {', '.join(SCOPES)}")
    try:
        results = service.retrieve(ctx.db, ctx.tenant_id, q, kinds=SCOPES[scope], limit=limit)
    except EmbeddingError as exc:
        raise HTTPException(503, f"Semantic search is unavailable: {exc}")
    ctx.db.commit()
    return {"query": q, "scope": scope, "results": results}


@router.get("/status")
def search_status(ctx: Ctx = Depends(require("repo.read"))):
    try:
        embedder = get_embedder()
    except EmbeddingError as exc:
        return {"available": False, "error": str(exc)}
    return {"available": True, **index.status(ctx.db, ctx.tenant_id, embedder)}


@router.post("/reindex")
def reindex(ctx: Ctx = Depends(require("workspace.manage"))):
    """Rebuild missing or stale passages now (also done automatically on search and by the worker)."""
    try:
        result = service.refresh(ctx.db, ctx.tenant_id)
    except EmbeddingError as exc:
        raise HTTPException(503, f"Semantic search is unavailable: {exc}")
    ctx.db.commit()
    return result
