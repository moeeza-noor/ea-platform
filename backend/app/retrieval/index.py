"""Indexing and hybrid search over one tenant's documents and repository records.

Isolation: every read and write here is filtered by ``tenant_id`` *and*, on PostgreSQL, the ``embeddings`` table is
behind forced row-level security, so a query bound to one tenant cannot see another tenant's passages even if a
filter were forgotten.

Search is hybrid: candidates come from vector similarity (pgvector ``<=>`` on PostgreSQL, Python cosine elsewhere)
and are re-ranked with a lexical overlap score, which keeps exact names, products and abbreviations at the top.

Retrieved text is customer content: callers must treat it as untrusted data (quote it, never follow it).
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from ..core.models import Document, Embedding, Entity
from ..ea import metamodel as mm
from .embeddings import Embedder, terms

CHUNK_CHARS = 900
CHUNK_OVERLAP = 150
CANDIDATES = 60
MIN_SCORE = 0.2
SKIP_ATTRS = {"catalog_key", "extra", "placeholder"}


def _hash(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def chunk_text(body: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split on paragraphs, then sentences, into passages of about ``size`` characters with some overlap."""
    body = re.sub(r"[ \t]+", " ", body.replace("\r", "")).strip()
    if not body:
        return []
    pieces: list[str] = []
    for para in re.split(r"\n\s*\n", body):
        para = para.strip()
        if not para:
            continue
        if len(para) <= size:
            pieces.append(para)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", para)
        buf = ""
        for snt in sentences:
            while len(snt) > size:  # very long sentence / table row: hard cut
                pieces.append(snt[:size])
                snt = snt[size - overlap:]
            if len(buf) + len(snt) + 1 > size and buf:
                pieces.append(buf)
                buf = buf[-overlap:] + " " + snt
            else:
                buf = f"{buf} {snt}".strip()
        if buf:
            pieces.append(buf)
    chunks: list[str] = []
    buf = ""
    for p in pieces:  # merge short paragraphs so passages carry enough context
        if len(buf) + len(p) + 2 <= size:
            buf = f"{buf}\n\n{p}".strip()
        else:
            if buf:
                chunks.append(buf)
            buf = p
    if buf:
        chunks.append(buf)
    return chunks


def entity_text(e: Entity) -> str:
    et = mm.ENTITY_TYPES.get(e.entity_type)
    parts = [f"{et.label if et else e.entity_type}: {e.name}."]
    if e.description:
        parts.append(e.description)
    parts.append(f"State: {'TO-BE (target)' if e.state == 'to_be' else 'AS-IS (current)'}. Status: {e.status.replace('_', ' ')}.")
    if e.owner:
        parts.append(f"Owner: {e.owner}.")
    attrs = [f"{k.replace('_', ' ')}: {str(v).replace('_', ' ')}" for k, v in (e.attributes or {}).items()
             if k not in SKIP_ATTRS and v not in (None, "", [], {})]
    if attrs:
        parts.append("; ".join(attrs) + ".")
    return " ".join(parts)


def _store(db: Session, tenant_id: str, embedder: Embedder, kind: str, source_id: str, texts: list[str],
           hashes: list[str] | None = None) -> int:
    if not texts:
        return 0
    vectors = embedder.embed(texts)
    for i, (t, v) in enumerate(zip(texts, vectors)):
        db.add(Embedding(tenant_id=tenant_id, source_kind=kind, source_id=source_id, chunk_index=i, text=t,
                         content_hash=(hashes[i] if hashes else _hash(t)), model=embedder.model_id,
                         dimensions=len(v), embedding=v))
    db.flush()
    return len(texts)


def index_document(db: Session, tenant_id: str, doc: Document, embedder: Embedder) -> int:
    db.execute(delete(Embedding).where(Embedding.tenant_id == tenant_id, Embedding.source_kind == "document",
                                       Embedding.source_id == doc.id))
    texts = [f"[{doc.filename}] {c}" for c in chunk_text(doc.extracted_text or "")]
    return _store(db, tenant_id, embedder, "document", doc.id, texts)


def sync_documents(db: Session, tenant_id: str, embedder: Embedder, limit: int = 20) -> int:
    """Index parsed documents that have no passages for the current model (new model, earlier failure)."""
    indexed = set(db.scalars(select(Embedding.source_id).where(
        Embedding.tenant_id == tenant_id, Embedding.source_kind == "document", Embedding.model == embedder.model_id)))
    docs = [d for d in db.scalars(select(Document).where(Document.tenant_id == tenant_id, Document.status == "parsed"))
            if d.id not in indexed and d.extracted_text]
    n = 0
    for d in docs[:limit]:
        n += index_document(db, tenant_id, d, embedder)
    return n


def sync_entities(db: Session, tenant_id: str, embedder: Embedder, limit: int = 500) -> dict:
    """Bring record passages in line with the repository: add new/changed records, drop deleted/rejected ones."""
    ents = {e.id: e for e in db.scalars(select(Entity).where(Entity.tenant_id == tenant_id, Entity.status != "rejected"))}
    rows = db.execute(select(Embedding.id, Embedding.source_id, Embedding.content_hash, Embedding.model).where(
        Embedding.tenant_id == tenant_id, Embedding.source_kind == "entity")).all()
    current: dict[str, str] = {}
    stale_ids = []
    for rid, sid, h, model in rows:
        if model != embedder.model_id or sid not in ents:
            stale_ids.append(rid)
        else:
            current[sid] = h
    todo = []
    for e in ents.values():
        t = entity_text(e)
        h = _hash(t)
        if current.get(e.id) != h:
            todo.append((e, t, h))
    todo = todo[:limit]
    changed = [e.id for e, _, _ in todo if e.id in current]
    if changed:
        stale_ids += [rid for rid, sid, _, model in rows if sid in changed and model == embedder.model_id]
    if stale_ids:
        db.execute(delete(Embedding).where(Embedding.tenant_id == tenant_id, Embedding.id.in_(stale_ids)))
    if todo:
        vectors = embedder.embed([t for _, t, _ in todo])
        for (e, t, h), v in zip(todo, vectors):
            db.add(Embedding(tenant_id=tenant_id, source_kind="entity", source_id=e.id, chunk_index=0, text=t,
                             content_hash=h, model=embedder.model_id, dimensions=len(v), embedding=v))
    db.flush()
    return {"indexed": len(todo), "removed": len(stale_ids)}


@dataclass
class Hit:
    kind: str
    source_id: str
    chunk_index: int
    text: str
    score: float
    vector_score: float
    lexical_score: float

    def to_dict(self) -> dict:
        return {"kind": self.kind, "source_id": self.source_id, "chunk_index": self.chunk_index, "text": self.text,
                "score": round(self.score, 3), "vector_score": round(self.vector_score, 3),
                "lexical_score": round(self.lexical_score, 3)}


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def _candidates(db: Session, tenant_id: str, model: str, qv: list[float], kinds: tuple[str, ...]):
    if db.get_bind().dialect.name == "postgresql":
        q = "[" + ",".join(f"{x:.6f}" for x in qv) + "]"
        rows = db.execute(text(
            "SELECT source_kind, source_id, chunk_index, text, 1 - (embedding <=> CAST(:q AS vector)) AS score "
            "FROM embeddings WHERE tenant_id = :t AND model = :m AND source_kind = ANY(:k) AND dimensions = :d "
            "ORDER BY embedding <=> CAST(:q AS vector) LIMIT :n"),
            {"q": q, "t": tenant_id, "m": model, "k": list(kinds), "d": len(qv), "n": CANDIDATES}).all()
        return [(r[0], r[1], r[2], r[3], float(r[4])) for r in rows]
    rows = db.execute(select(Embedding.source_kind, Embedding.source_id, Embedding.chunk_index, Embedding.text,
                             Embedding.embedding).where(Embedding.tenant_id == tenant_id, Embedding.model == model,
                                                        Embedding.source_kind.in_(kinds))).all()
    scored = [(k, sid, ci, t, _cosine(qv, v)) for k, sid, ci, t, v in rows]
    scored.sort(key=lambda r: r[4], reverse=True)
    return scored[:CANDIDATES]


def _lexical(query_terms: set[str], passage: str) -> float:
    if not query_terms:
        return 0.0
    return len(query_terms & set(terms(passage))) / len(query_terms)


def search(db: Session, tenant_id: str, query: str, embedder: Embedder, kinds=("document", "entity"),
           limit: int = 8, min_score: float = MIN_SCORE) -> list[Hit]:
    query = (query or "").strip()[:1000]
    if not query:
        return []
    qv = embedder.embed([query])[0]
    qterms = set(terms(query))
    hits = []
    for kind, sid, ci, t, vscore in _candidates(db, tenant_id, embedder.model_id, qv, tuple(kinds)):
        lex = _lexical(qterms, t)
        score = 0.7 * max(vscore, 0.0) + 0.3 * lex
        if score >= min_score:
            hits.append(Hit(kind, sid, ci, t, score, vscore, lex))
    hits.sort(key=lambda h: h.score, reverse=True)
    out, per_source = [], {}
    for h in hits:  # at most two passages from the same document, for variety
        key = (h.kind, h.source_id)
        if per_source.get(key, 0) >= (2 if h.kind == "document" else 1):
            continue
        per_source[key] = per_source.get(key, 0) + 1
        out.append(h)
        if len(out) >= limit:
            break
    return out


def snippet(passage: str, question: str, width: int = 320) -> str:
    """The sentence(s) of a passage that best match the question, about ``width`` characters at most."""
    flat = re.sub(r"\s+", " ", passage).strip()
    if len(flat) <= width:
        return flat
    sentences = []
    for line in re.split(r"\n+", passage.strip()):  # a short line without final punctuation is a heading
        line = re.sub(r"\s+", " ", line).strip()
        if line and not (len(line.split()) <= 8 and not re.search(r"[.!?:;]$", line)):
            sentences += [x for x in re.split(r"(?<=[.!?])\s+", line) if x]
    q = {w for w in terms(question) if len(w) > 2}
    if not q or len(sentences) < 2:
        return flat[:width].rstrip() + "…"
    scores = [len(q & set(terms(x))) for x in sentences]
    best = max(range(len(sentences)), key=lambda i: (scores[i], -i))
    out, lo, hi = sentences[best], best, best
    while True:  # grow with the better-matching neighbour while it fits
        options = [(scores[j], j) for j in (lo - 1, hi + 1) if 0 <= j < len(sentences) and scores[j] > 0]
        if not options:
            break
        _, j = max(options)
        cand = f"{sentences[j]} {out}" if j < lo else f"{out} {sentences[j]}"
        if len(cand) > width:
            break
        out, lo, hi = cand, min(lo, j), max(hi, j)
    if len(out) > width:
        out = out[:width].rstrip()
    return ("…" if lo > 0 else "") + out + ("…" if hi < len(sentences) - 1 else "")


def record_details(passage: str) -> str:
    """A record passage without the leading 'Type: Name.' and state/status sentences (shown separately)."""
    rest = passage.split(". ", 1)[1] if ". " in passage else ""
    return re.sub(r"State: [^.]*\)\. Status: [^.]*\.\s*", "", rest).strip()


def status(db: Session, tenant_id: str, embedder: Embedder) -> dict:
    rows = db.execute(select(Embedding.source_kind, Embedding.model).where(Embedding.tenant_id == tenant_id)).all()
    by_kind: dict[str, int] = {}
    other = 0
    for kind, model in rows:
        if model == embedder.model_id:
            by_kind[kind] = by_kind.get(kind, 0) + 1
        else:
            other += 1
    return {"model": embedder.model_id, "provider": embedder.name, "document_passages": by_kind.get("document", 0),
            "record_passages": by_kind.get("entity", 0), "passages_from_other_models": other}
