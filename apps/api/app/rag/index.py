"""Keeps the vector index in step with PostgreSQL."""

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.ingestion.textnorm import plain
from app.models import (
    EmbeddingRecord, KnowledgeChunk, Question, QuestionEligibility, Subject, SyllabusTopic, SyllabusVersion,
)

from .embeddings import get_embedder
from .store import Point, get_store


def question_text(q: Question) -> str:
    opts = " ; ".join(plain(o.text) for o in q.options if o.text)
    topic = f" {q.topic.name}." if q.topic else ""
    return f"{q.chapter.name}.{topic} {plain(q.stem)} Options: {opts}"


def _payload(q: Question, eligible_in: list[str]) -> dict:
    return {
        "kind": "question", "subject": q.chapter.subject.code, "chapter_id": q.chapter_id, "topic_id": q.topic_id,
        "year": q.year, "difficulty": q.difficulty, "question_type": q.question_type, "verified": q.verified,
        "origin": q.origin, "eligible_in": eligible_in,
    }  # fmt: skip


def index_questions(db: Session, questions: Sequence[Question], vectors: list[list[float]] | None = None) -> int:
    """Embed and upsert; rejected, deleted and duplicate questions are removed from the index."""
    store, s = get_store(), get_settings()
    live = [q for q in questions if q.status == "approved" and q.deleted_at is None and q.duplicate_of is None]
    live_ids = {q.id for q in live}
    store.delete(q.id for q in questions if q.id not in live_ids)
    db.execute(delete(EmbeddingRecord).where(EmbeddingRecord.question_id.in_([q.id for q in questions])))
    if not live:
        return 0
    elig: dict[uuid.UUID, list[str]] = {}
    for qid, code in db.execute(
        select(QuestionEligibility.question_id, SyllabusVersion.code)
        .join(SyllabusVersion, SyllabusVersion.id == QuestionEligibility.version_id)
        .where(QuestionEligibility.eligible, QuestionEligibility.question_id.in_(live_ids))
    ):
        elig.setdefault(qid, []).append(code)
    if vectors is not None:
        by_id = {q.id: v for q, v in zip(questions, vectors, strict=True)}
        vecs = [by_id[q.id] for q in live]
    elif s.embedding_provider == "stored":  # no model here: keep the old vector until the next reindex on a computer
        known = store.vectors(live_ids)
        vecs = [known.get(q.id) for q in live]
    else:
        vecs = get_embedder().documents([question_text(q) for q in live])
    store.upsert(
        Point(q.id, question_text(q), v, _payload(q, elig.get(q.id, []))) for q, v in zip(live, vecs, strict=True)
    )
    db.add_all(
        EmbeddingRecord(point_id=q.id, question_id=q.id, model=s.embedding_model, dim=s.embedding_dim, content_hash=q.content_hash)
        for q in live
    )
    return len(live)


def index_chunks(db: Session, chunks: Sequence[KnowledgeChunk]) -> int:
    if not chunks:
        return 0
    store, emb = get_store(), get_embedder()
    subjects = {s.id: s.code for s in db.scalars(select(Subject))}
    chapter_subject = {}
    included: dict[int, list[str]] = {}
    from app.models import Chapter

    for c in db.scalars(select(Chapter)):
        chapter_subject[c.id] = subjects[c.subject_id]
    for cid, code in db.execute(
        select(SyllabusTopic.chapter_id, SyllabusVersion.code)
        .join(SyllabusVersion, SyllabusVersion.id == SyllabusTopic.version_id)
        .where(SyllabusTopic.topic_id.is_(None), SyllabusTopic.included)
    ):
        included.setdefault(cid, []).append(code)
    texts = [f"{c.heading}. {plain(c.text)}" for c in chunks]
    vecs = emb.documents(texts)
    store.upsert(
        Point(c.id, t, v, {
            "kind": "passage", "doc_kind": c.document.kind, "subject": chapter_subject.get(c.chapter_id),
            "chapter_id": c.chapter_id, "eligible_in": included.get(c.chapter_id, []), "verified": True,
        })
        for c, t, v in zip(chunks, texts, vecs, strict=True)
    )  # fmt: skip
    db.add_all(EmbeddingRecord(point_id=c.id, chunk_id=c.id, model=emb.name, dim=emb.dim, content_hash="") for c in chunks)
    return len(chunks)


def remove_points(db: Session, ids: list[uuid.UUID]) -> None:
    get_store().delete(ids)
    db.execute(delete(EmbeddingRecord).where(EmbeddingRecord.point_id.in_(ids)))


def refresh_eligibility(db: Session, ids: Sequence[uuid.UUID]) -> None:
    """After a syllabus edit only the payload changes, so nothing is embedded again."""
    if not ids:
        return
    codes: dict[uuid.UUID, list[str]] = {i: [] for i in ids}
    for qid, code in db.execute(
        select(QuestionEligibility.question_id, SyllabusVersion.code)
        .join(SyllabusVersion, SyllabusVersion.id == QuestionEligibility.version_id)
        .where(QuestionEligibility.eligible, QuestionEligibility.question_id.in_(ids))
    ):
        codes[qid].append(code)
    indexed = set(db.scalars(select(EmbeddingRecord.point_id).where(EmbeddingRecord.point_id.in_(ids))))
    groups: dict[tuple, list[uuid.UUID]] = {}
    for i in indexed:
        groups.setdefault(tuple(sorted(codes[i])), []).append(i)
    for key, points in groups.items():
        get_store().set_payload(points, {"eligible_in": list(key)})
