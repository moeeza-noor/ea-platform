from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..agents import specialists
from ..agents.orchestrator import Orchestrator
from ..core import crypto
from ..core.config import get_settings
from ..core.db import new_session, set_tenant_context
from ..core.deps import Ctx, require
from ..core.models import Conversation, Document, Message, Tenant, User
from ..retrieval import service as retrieval
from ..services import importer
from ..services.platform import BillingError, ensure_credits, record_usage
from .repository import repo_for

router = APIRouter(prefix="/api", tags=["agent"])

SPREADSHEET_EXT = (".xlsx", ".xlsm", ".csv")
DOCUMENT_EXT = (".pdf", ".docx", ".pptx", ".txt", ".md")


@router.get("/agents")
def agents(ctx: Ctx = Depends(require("repo.read"))):
    s = get_settings()
    return {"agents": specialists.catalog(), "provider": s.llm_provider, "model": s.llm_model or None,
            "engine": "deterministic + LLM" if s.llm_provider != "none" else "deterministic (no model configured)"}


@router.get("/conversations")
def list_conversations(ctx: Ctx = Depends(require("repo.read"))):
    q = select(Conversation).where(Conversation.tenant_id == ctx.tenant_id, Conversation.user_id == ctx.user.id)
    return [{"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat(), "pending": len((c.context or {}).get("pending", []))}
            for c in ctx.db.scalars(q.order_by(Conversation.updated_at.desc()).limit(100))]


class ConvIn(BaseModel):
    title: str | None = None


@router.post("/conversations")
def create_conversation(body: ConvIn, ctx: Ctx = Depends(require("agent.chat"))):
    c = Conversation(tenant_id=ctx.tenant_id, user_id=ctx.user.id, title=body.title or "New discovery session", context={})
    ctx.db.add(c)
    ctx.db.commit()
    return {"id": c.id, "title": c.title}


def _conv(ctx: Ctx, cid: str) -> Conversation:
    c = ctx.db.scalar(select(Conversation).where(Conversation.tenant_id == ctx.tenant_id, Conversation.id == cid,
                                                 Conversation.user_id == ctx.user.id))
    if not c:
        raise HTTPException(404, "Conversation not found")
    return c


@router.get("/conversations/{cid}")
def get_conversation(cid: str, ctx: Ctx = Depends(require("repo.read"))):
    c = _conv(ctx, cid)
    msgs = ctx.db.scalars(select(Message).where(Message.tenant_id == ctx.tenant_id, Message.conversation_id == c.id)
                          .order_by(Message.created_at))
    return {"id": c.id, "title": c.title, "pending": (c.context or {}).get("pending", []),
            "messages": [{"id": m.id, "role": m.role, "content": m.content, "agent": m.agent, "activity": m.activity,
                          "proposal_id": m.proposal_id, "questions": m.questions, "created_at": m.created_at.isoformat()} for m in msgs]}


@router.delete("/conversations/{cid}")
def delete_conversation(cid: str, ctx: Ctx = Depends(require("agent.chat"))):
    c = _conv(ctx, cid)
    ctx.db.delete(c)
    ctx.db.commit()
    return {"ok": True}


class TurnIn(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


def _sse(event: dict) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n"


@router.post("/conversations/{cid}/messages")
def send_message(cid: str, body: TurnIn, ctx: Ctx = Depends(require("agent.chat"))):
    """Run one agent turn, streamed as Server-Sent Events (activity, proposal, token, done)."""
    _conv(ctx, cid)
    s = get_settings()
    try:
        ensure_credits(ctx.db, ctx.tenant, s.credits_per_turn)
    except BillingError as exc:
        raise HTTPException(402, str(exc))
    tenant_id, user_id = ctx.tenant_id, ctx.user.id

    def stream():
        # The stream owns its session: request-scoped dependencies may already be closed.
        db = new_session()
        try:
            set_tenant_context(db, tenant_id)
            tenant, user = db.get(Tenant, tenant_id), db.get(User, user_id)
            conv = db.get(Conversation, cid)
            orch = Orchestrator(db, tenant, user)
            final = None
            for ev in orch.run_turn(conv, body.content):
                if ev["type"] == "done":
                    final = ev
                    continue
                yield _sse(ev)
            usage = (final or {}).get("usage") or {}
            record_usage(db, tenant, user.id, "agent_turn", s.credits_per_turn, orch.provider.name, getattr(orch.provider, "model", ""),
                         usage.get("input_tokens", 0), usage.get("output_tokens", 0))
            db.commit()
            yield _sse(final)
        except Exception as exc:  # pragma: no cover - surfaced to the client
            db.rollback()
            yield _sse({"type": "error", "message": f"The agent could not complete this turn ({exc.__class__.__name__}). Nothing was saved."})
        finally:
            db.close()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ uploads

def _check_upload(file: UploadFile, content: bytes, allowed: tuple) -> str:
    s = get_settings()
    name = Path(file.filename or "upload").name
    if not name.lower().endswith(allowed):
        raise HTTPException(415, f"Unsupported file type. Allowed: {', '.join(allowed)}")
    if len(content) > s.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File exceeds {s.max_upload_mb} MB")
    if not content:
        raise HTTPException(422, "Empty file")
    return re.sub(r"[^\w.\- ]", "_", name)[:200]


def _store(ctx: Ctx, name: str, content: bytes, content_type: str) -> Document:
    s = get_settings()
    folder = s.storage_dir / ctx.tenant_id / "documents"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4()}_{name}"
    path.write_bytes(crypto.encrypt_file_bytes(ctx.db, ctx.tenant, content, path.name))  # encrypted at rest
    d = Document(tenant_id=ctx.tenant_id, filename=name, content_type=content_type or "application/octet-stream",
                 size_bytes=len(content), storage_path=str(path), uploaded_by=ctx.user.id)
    ctx.db.add(d)
    ctx.db.flush()
    return d


@router.post("/imports/preview")
async def import_preview(file: UploadFile = File(...), ctx: Ctx = Depends(require("import.run"))):
    content = await file.read()
    name = _check_upload(file, content, SPREADSHEET_EXT)
    try:
        return importer.preview(name, content)
    except Exception as exc:
        raise HTTPException(422, f"Could not read the spreadsheet: {exc}")


@router.post("/imports/commit")
async def import_commit(file: UploadFile = File(...), choices: str = Form("{}"), ctx: Ctx = Depends(require("import.run"))):
    content = await file.read()
    name = _check_upload(file, content, SPREADSHEET_EXT)
    try:
        parsed = json.loads(choices or "{}")
    except json.JSONDecodeError:
        raise HTTPException(422, "choices must be JSON")
    doc = _store(ctx, name, content, file.content_type or "")
    try:
        result = importer.commit_import(repo_for(ctx), name, content, parsed, ctx.user.id)
    except ValueError as exc:
        ctx.db.rollback()
        raise HTTPException(422, str(exc))
    doc.status, doc.meta = "parsed", {"kind": "spreadsheet", **result["stats"], "proposal_id": (result["proposal"] or {}).get("id")}
    record_usage(ctx.db, ctx.tenant, ctx.user.id, "import", 0)
    ctx.db.commit()
    return result


@router.post("/documents")
async def upload_document(file: UploadFile = File(...), ctx: Ctx = Depends(require("import.run"))):
    content = await file.read()
    name = _check_upload(file, content, DOCUMENT_EXT)
    s = get_settings()
    try:
        ensure_credits(ctx.db, ctx.tenant, s.credits_per_turn)
    except BillingError as exc:
        raise HTTPException(402, str(exc))
    doc = _store(ctx, name, content, file.content_type or "")
    try:
        text = importer.extract_document_text(name, content)
    except Exception as exc:
        doc.status, doc.meta = "failed", {"error": str(exc)[:300]}
        ctx.db.commit()
        raise HTTPException(422, f"Could not extract text: {exc}")
    doc.extracted_text = text[:500_000]
    orch = Orchestrator(ctx.db, ctx.tenant, ctx.user)
    proposal = orch.ingest_document_text(text, {"document_id": doc.id, "filename": name})
    doc.status, doc.meta = "parsed", {"kind": "document", "characters": len(text), "proposal_id": proposal["id"] if proposal else None}
    doc.meta = {**doc.meta, "search_index": retrieval.index_new_document(ctx.db, ctx.tenant_id, doc)}
    record_usage(ctx.db, ctx.tenant, ctx.user.id, "import", s.credits_per_turn, orch.provider.name)
    ctx.db.commit()
    return {"document": {"id": doc.id, "filename": name, "characters": len(text), "search_index": doc.meta["search_index"]},
            "proposal": proposal}


@router.get("/documents")
def list_documents(ctx: Ctx = Depends(require("repo.read"))):
    return [{"id": d.id, "filename": d.filename, "size_bytes": d.size_bytes, "status": d.status, "meta": d.meta,
             "created_at": d.created_at.isoformat()}
            for d in ctx.db.scalars(select(Document).where(Document.tenant_id == ctx.tenant_id).order_by(Document.created_at.desc()))]
