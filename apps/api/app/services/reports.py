"""Mistakes in questions that students report, and what became of them."""

import uuid

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import MockTest, MockTestQuestion, Question, QuestionReport
from app.models.base import utcnow

from .exam import ExamError


def report(db: Session, user_id: uuid.UUID, question_id: uuid.UUID, kind: str, note: str) -> QuestionReport:
    """Reporting the same question again before it is dealt with replaces the first report."""
    seen = (
        select(Question.id).join(MockTestQuestion, or_(MockTestQuestion.question_id == Question.id, MockTestQuestion.question_id.in_(
            select(Question.id).where(Question.duplicate_of == question_id))))
        .join(MockTest, MockTest.id == MockTestQuestion.mock_test_id).where(Question.id == question_id, MockTest.user_id == user_id).limit(1)
    )  # fmt: skip
    if db.scalar(seen) is None:
        raise ExamError("Question not found", 404)
    new = insert(QuestionReport).values(id=uuid.uuid4(), question_id=question_id, user_id=user_id, kind=kind, note=note, created_at=utcnow())
    db.execute(new.on_conflict_do_update(
        index_elements=["question_id", "user_id"], index_where=QuestionReport.status == "open",
        set_={"kind": new.excluded.kind, "note": new.excluded.note, "created_at": new.excluded.created_at},
    ))  # fmt: skip
    db.commit()
    return mine(db, user_id, [question_id])[question_id]


def mine(db: Session, user_id: uuid.UUID, question_ids: list[uuid.UUID]) -> dict[uuid.UUID, QuestionReport]:
    """The student's newest report on each question."""
    rows = db.scalars(select(QuestionReport).where(QuestionReport.user_id == user_id, QuestionReport.question_id.in_(question_ids)).order_by(QuestionReport.created_at))
    return {r.question_id: r for r in rows}


def student_view(r: QuestionReport | None) -> dict | None:
    return r and {"kind": r.kind, "note": r.note, "status": r.status, "reply": r.reply, "created_at": r.created_at}


def waiting(db: Session) -> int:
    return db.scalar(select(func.count(QuestionReport.question_id.distinct())).where(QuestionReport.status == "open"))


def grouped(db: Session, status: str, page: int, size: int) -> tuple[list[tuple[Question, list[QuestionReport]]], int]:
    """Questions with reports in this state, the most reported first."""
    q = select(QuestionReport.question_id, func.count().label("n"), func.max(QuestionReport.created_at).label("last")).where(
        QuestionReport.status == status).group_by(QuestionReport.question_id)  # fmt: skip
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    order = (func.count().desc(), func.max(QuestionReport.created_at).desc()) if status == "open" else (func.max(QuestionReport.closed_at).desc(),)
    ids = [r.question_id for r in db.execute(q.order_by(*order, QuestionReport.question_id).offset((page - 1) * size).limit(size))]
    questions = {x.id: x for x in db.scalars(select(Question).where(Question.id.in_(ids))).unique()}
    reports: dict[uuid.UUID, list[QuestionReport]] = {i: [] for i in ids}
    for r in db.scalars(select(QuestionReport).where(QuestionReport.question_id.in_(ids), QuestionReport.status == status).order_by(QuestionReport.created_at.desc())):
        reports[r.question_id].append(r)
    return [(questions[i], reports[i]) for i in ids], total


def close(db: Session, admin_id: uuid.UUID, question_id: uuid.UUID, status: str, reply: str) -> int:
    n = db.execute(
        update(QuestionReport).where(QuestionReport.question_id == question_id, QuestionReport.status == "open")
        .values(status=status, reply=reply, closed_by=admin_id, closed_at=utcnow())
    ).rowcount  # fmt: skip
    if not n:
        raise ExamError("These reports have already been closed")
    return n
