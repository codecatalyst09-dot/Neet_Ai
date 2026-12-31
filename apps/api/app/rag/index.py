"""Keeps the search index in step with the questions and passages."""

import uuid
from collections.abc import Sequence

from sqlalchemy import cast, delete, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.ingestion.textnorm import plain
from app.models import (
    EmbeddingRecord, KnowledgeChunk, Question, QuestionEligibility, Subject, SyllabusTopic, SyllabusVersion,
)

from .embeddings import get_embedder
from .store import get_store, weights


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


def _record(id_: uuid.UUID, text: str, vector: list[float] | None, payload: dict, **about) -> EmbeddingRecord:
    s, terms = get_settings(), weights(text)
    return EmbeddingRecord(point_id=id_, model=s.embedding_model, dim=s.embedding_dim, embedding=vector, terms=terms, words=list(terms),
                           payload=payload, **about)  # fmt: skip


def index_questions(db: Session, questions: Sequence[Question], vectors: list[list[float]] | None = None) -> int:
    """Embed and store; rejected, deleted and duplicate questions are removed from the index."""
    live = [q for q in questions if q.status == "approved" and q.deleted_at is None and q.duplicate_of is None]
    live_ids = {q.id for q in live}
    # a server without a model keeps the old vector until the next reindex on a computer
    known = get_store(db).vectors(live_ids) if vectors is None and get_settings().embedding_provider == "stored" else {}
    remove_points(db, [q.id for q in questions])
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
    elif get_settings().embedding_provider == "stored":
        vecs = [known.get(q.id) for q in live]
    else:
        vecs = get_embedder().documents([question_text(q) for q in live])
    db.add_all(
        _record(q.id, question_text(q), v, _payload(q, elig.get(q.id, [])), question_id=q.id, content_hash=q.content_hash)
        for q, v in zip(live, vecs, strict=True)
    )
    db.flush()
    return len(live)


def index_chunks(db: Session, chunks: Sequence[KnowledgeChunk]) -> int:
    if not chunks:
        return 0
    remove_points(db, [c.id for c in chunks])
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
    # the text of one year's syllabus must never be quoted under another year's
    own = dict(db.execute(select(SyllabusVersion.document_id, SyllabusVersion.code).where(SyllabusVersion.document_id.is_not(None))).all())

    def codes(c: KnowledgeChunk) -> list[str]:
        found = included.get(c.chapter_id, []) if c.in_syllabus else []
        return [x for x in found if x == own[c.document_id]] if c.document_id in own else found

    texts = [f"{c.heading}. {plain(c.text)}" for c in chunks]
    vecs = get_embedder().documents(texts)
    db.add_all(
        _record(c.id, t, v, {
            "kind": "passage", "doc_kind": c.document.kind, "subject": chapter_subject.get(c.chapter_id),
            "chapter_id": c.chapter_id, "eligible_in": codes(c), "verified": True,
        }, chunk_id=c.id, content_hash="")
        for c, t, v in zip(chunks, texts, vecs, strict=True)
    )  # fmt: skip
    db.flush()
    return len(chunks)


def remove_points(db: Session, ids: list[uuid.UUID]) -> None:
    db.flush()
    db.execute(delete(EmbeddingRecord).where(EmbeddingRecord.point_id.in_(ids)))


def fill_gaps(db: Session) -> int:
    """Index what an older version of the app left without search data. Usually nothing."""
    gaps = db.execute(select(EmbeddingRecord.question_id, EmbeddingRecord.chunk_id).where(EmbeddingRecord.words.is_(None))).all()
    if not gaps:
        return 0
    questions = db.scalars(select(Question).where(Question.id.in_([q for q, _ in gaps if q]))).unique().all()
    return index_questions(db, questions) + index_chunks(db, db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.id.in_([c for _, c in gaps if c]))).all())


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
        new = EmbeddingRecord.payload.op("||")(cast({"eligible_in": list(key)}, JSONB))
        db.execute(update(EmbeddingRecord).where(EmbeddingRecord.point_id.in_(points)).values(payload=new), execution_options={"synchronize_session": False})
