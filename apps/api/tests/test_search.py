"""The search index inside PostgreSQL."""

import math
import uuid
from collections import Counter

import pytest
from sqlalchemy import select, text, update

from app.core.db import engine, session_scope
from app.models import EmbeddingRecord, Question
from app.rag import index
from app.rag.store import Filters, get_store, weights


@pytest.fixture
def quiet_db(database):
    """A session whose changes are thrown away."""
    from app.core.db import _factory

    s = _factory()()
    yield s
    s.rollback()
    s.close()


def _questions(db, n):
    return db.scalars(select(Question).where(Question.id.in_(select(EmbeddingRecord.question_id))).order_by(Question.public_id).limit(n)).unique().all()


def test_every_usable_question_and_passage_is_indexed(quiet_db):
    db = quiet_db
    usable = select(Question.id).where(Question.status == "approved", Question.deleted_at.is_(None), Question.duplicate_of.is_(None))
    assert set(db.scalars(usable)) == set(db.scalars(select(EmbeddingRecord.question_id).where(EmbeddingRecord.question_id.is_not(None))))
    assert db.scalar(text("select count(*) from question_embeddings where embedding is null or terms is null or words is null or payload is null")) == 0
    assert db.scalar(text("select count(*) from knowledge_chunks")) == db.scalar(text("select count(chunk_id) from question_embeddings"))


def test_keyword_scores_are_bm25(quiet_db):
    """Worked out again in plain Python over every row."""
    db = quiet_db
    rows = db.execute(select(EmbeddingRecord.point_id, EmbeddingRecord.terms)).all()
    df = Counter(t for _, terms in rows for t in terms)
    query = "momentum of a photon and its wavelength"
    idf = {t: math.log((len(rows) - df[t] + 0.5) / (df[t] + 0.5) + 1) for t in weights(query)}
    want = sorted((sum(w * terms.get(t, 0) for t, w in idf.items()) for _, terms in rows), reverse=True)[:20]
    got = get_store(db).keyword(query, Filters(), 20)
    assert [h.score for h in got] == pytest.approx(want, rel=1e-4) and got[0].score > 0
    assert get_store(db).keyword("of the and", Filters(), 5) == [] == get_store(db).keyword("", Filters(), 5)


def test_meaning_scores_are_cosine_similarity(quiet_db):
    db = quiet_db
    rows = db.execute(select(EmbeddingRecord.point_id, EmbeddingRecord.embedding)).all()
    v = rows[0][1]
    size = lambda x: math.sqrt(sum(a * a for a in x))
    want = sorted((sum(a * b for a, b in zip(v, x, strict=True)) / size(v) / size(x) for _, x in rows), reverse=True)[:10]
    got = get_store(db).dense(v, Filters(), 10)
    assert [h.score for h in got] == pytest.approx(want, abs=1e-5) and got[0].score == pytest.approx(1, abs=1e-5)


def test_filters_agree_with_the_questions(quiet_db):
    db = quiet_db
    s = get_store(db)
    q = _questions(db, 1)[0]
    v, everything = s.vectors([q.id])[q.id], 100_000
    code = s.dense(v, Filters(kind="question"), 1)[0].payload["eligible_in"][0]
    live = {x.id: x for x in db.scalars(select(Question).where(Question.id.in_(select(EmbeddingRecord.question_id)))).unique()}
    year = sorted(x.year for x in live.values() if x.year)[len(live) // 2]
    topic = next(x.topic_id for x in live.values() if x.topic_id)
    for f, rule in [
        (Filters(kind="question"), lambda x: True),
        (Filters(kind="question", subject="physics"), lambda x: x.chapter.subject.code == "physics"),
        (Filters(kind="question", chapter_ids=[q.chapter_id]), lambda x: x.chapter_id == q.chapter_id),
        (Filters(topic_ids=[topic]), lambda x: x.topic_id == topic),
        (Filters(year_from=year), lambda x: x.year and x.year >= year),
        (Filters(kind="question", year_to=year), lambda x: x.year and x.year <= year),
        (Filters(origin="pyq", verified=True), lambda x: x.origin == "pyq" and x.verified),
        (Filters(kind="question", exclude_ids=[q.id]), lambda x: x.id != q.id),
    ]:
        assert {h.id for h in s.dense(v, f, everything)} == {i for i, x in live.items() if rule(x)}, f
    eligible = s.dense(v, Filters(kind="question", syllabus=code), everything)
    assert eligible and all(code in h.payload["eligible_in"] for h in eligible)
    passages = s.dense(v, Filters(kind="passage", not_doc_kind="syllabus"), everything)
    assert passages and all(h.payload["doc_kind"] != "syllabus" for h in passages)
    assert s.dense(v, Filters(syllabus="no such syllabus"), 5) == []


def test_the_index_changes_together_with_the_question(quiet_db):
    db = quiet_db
    q = _questions(db, 1)[0]
    q.stem = "A zorblatt spins around a quibblefrotz."
    index.index_questions(db, [q])
    assert [h.id for h in get_store(db).keyword("zorblatt", Filters(), 5)] == [q.id]
    with session_scope() as other:  # nobody else sees it before it is saved
        assert get_store(other).keyword("zorblatt", Filters(), 5) == []
    q.status = "rejected"
    assert index.index_questions(db, [q]) == 0
    assert get_store(db).keyword("zorblatt", Filters(), 5) == []


def test_a_syllabus_change_reaches_the_index(quiet_db):
    from app.models import QuestionEligibility

    db = quiet_db
    q = _questions(db, 1)[0]
    db.execute(update(QuestionEligibility).where(QuestionEligibility.question_id == q.id).values(eligible=False))
    index.refresh_eligibility(db, [q.id, uuid.uuid4()])
    row = db.scalar(select(EmbeddingRecord.payload).where(EmbeddingRecord.point_id == q.id))
    assert row["eligible_in"] == [] and row["chapter_id"] == q.chapter_id


def test_gaps_left_by_an_older_version_are_filled(quiet_db):
    db = quiet_db
    ids = [q.id for q in _questions(db, 2)] + list(db.scalars(select(EmbeddingRecord.point_id).where(EmbeddingRecord.chunk_id.is_not(None)).limit(2)))
    before = get_store(db).count()
    db.execute(text("update question_embeddings set embedding=null, terms=null, words=null, payload=null where point_id = any(:i)"), {"i": ids})
    assert get_store(db).count() == before - 4
    assert index.fill_gaps(db) == 4 and get_store(db).count() == before and len(get_store(db).vectors(ids)) == 4
    assert index.fill_gaps(db) == 0


def test_the_tables_match_the_code(database):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.core.db import Base

    with engine().connect() as c:
        assert compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata) == []
