"""Hybrid retrieval: dense + BM25, reciprocal rank fusion, cross-encoder rerank, cited context."""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.ingestion import allen, rankup
from app.ingestion.textnorm import paper_name
from app.models import KnowledgeChunk, Question

from .embeddings import get_embedder, get_reranker
from .index import question_text
from .store import Filters, get_store

RRF_K = 60


@dataclass
class Retrieved:
    id: uuid.UUID
    kind: str  # question | passage
    score: float
    text: str
    citation: dict
    entity: Question | KnowledgeChunk = field(repr=False)


def question_citation(q: Question) -> dict:
    src = next((s for s in q.sources if s.relation == "extracted_from"), None)
    if q.origin == "ai":
        label = f"AI practice question {q.public_id}"
    elif q.origin == "bank":
        label = rankup.label(q.paper_code or "", q.number) or f"{allen.source_name(q.paper_code)}, Q{q.number}"
    else:
        label = f"{paper_name(q.exam, q.year, q.paper_code)}, Q{q.number}"
    return {
        "kind": "question", "id": str(q.id), "ref": q.public_id,
        "label": label,
        "document": src.document.filename if src and src.document else None,
        "publisher": src.document.publisher if src and src.document else None,
        "page": src.page if src else None, "url": src.url if src else None,
        "chapter": q.chapter.name, "origin": q.origin,
    }  # fmt: skip


def chunk_citation(c: KnowledgeChunk) -> dict:
    d = c.document
    return {
        "kind": d.kind, "id": str(c.id), "ref": f"{d.filename}#p{c.page}", "label": f"{d.title or d.filename}, p. {c.page}",
        "document": d.filename, "publisher": d.publisher, "page": c.page, "url": None, "chapter": c.heading, "origin": None,
    }  # fmt: skip


def _fuse(*rankings: list) -> list[tuple[uuid.UUID, float]]:
    acc: dict[uuid.UUID, float] = {}
    for hits in rankings:
        for rank, h in enumerate(hits):
            acc[h.id] = acc.get(h.id, 0.0) + 1 / (RRF_K + rank + 1)
    return sorted(acc.items(), key=lambda kv: -kv[1])


def retrieve(
    db: Session, query: str, filters: Filters, limit: int = 6, mode: str = "hybrid", rerank: bool = True, pool: int = 30,
    about: uuid.UUID | None = None,
) -> list[Retrieved]:
    """`about` is the question the query comes from. A server without an embedding model searches by that question's stored vector."""
    store, dense = get_store(db), []
    if mode in ("hybrid", "dense"):
        if get_settings().embedding_provider != "stored":
            vector = get_embedder().query(query)
        else:
            vector = store.vectors([about]).get(about) if about else None
        dense = store.dense(vector, filters, pool) if vector else []
    kw = store.keyword(query, filters, pool) if mode in ("hybrid", "keyword") else []
    fused = _fuse(dense, kw)[:pool]
    if not fused:
        return []
    ids = [i for i, _ in fused]
    entities: dict[uuid.UUID, Question | KnowledgeChunk] = {
        q.id: q for q in db.scalars(select(Question).where(Question.id.in_(ids), Question.deleted_at.is_(None))).unique()
    }
    entities |= {c.id: c for c in db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.id.in_(ids)))}
    items = []
    for i, score in fused:
        e = entities.get(i)
        if isinstance(e, Question):
            items.append(Retrieved(i, "question", score, question_text(e), question_citation(e), e))
        elif e is not None:
            items.append(Retrieved(i, "passage", score, f"{e.heading}. {e.text}", chunk_citation(e), e))
    ranker = get_reranker() if rerank and len(items) > 1 else None
    if ranker:
        head = items[: max(limit * 2, 12)]
        # keep the fused order as a prior: the cross-encoder alone is weak on formula-heavy text
        scores = list(ranker.rerank(query, [r.text[:900] for r in head]))
        by_ce = sorted(range(len(head)), key=lambda k: -scores[k])
        ce_rank = {k: r for r, k in enumerate(by_ce)}
        order = sorted(range(len(head)), key=lambda k: -(1 / (10 + k) + 1 / (10 + ce_rank[k])))
        items = [head[k] for k in order]
    return items[:limit]


def build_context(items: list[Retrieved], max_chars: int = 7000) -> tuple[str, list[dict]]:
    """Numbered context for the prompt plus the citations those numbers refer to."""
    blocks, cites, used = [], [], 0
    for r in items:
        n = len(cites) + 1
        body = r.text
        if isinstance(r.entity, Question):
            q = r.entity
            opts = "\n".join(f"({o.label}) {o.text or '[picture]'}" for o in q.options)
            body = f"{q.stem}\n{opts}\nAnswer in the key: {', '.join(q.correct_answers) or 'dropped'}"
            if q.solution:
                body += f"\nSolution: {q.solution[:700]}"
        block = f"[{n}] {r.citation['label']} ({r.citation['chapter']})\n{body}"
        if used + len(block) > max_chars and cites:
            break
        used += len(block)
        blocks.append(block)
        cites.append({"n": n, **r.citation})
    return "\n\n".join(blocks), cites
