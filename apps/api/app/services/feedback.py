"""What students think of a test they finished. Administrators read it without names."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import MockTest, Result, TestAttempt, TestFeedback
from app.models.base import utcnow

from .exam import ExamError, close_if_expired, owned_attempt

LOW = 2  # a rating up to this one counts as unhappy


def give(db: Session, user_id: uuid.UUID, attempt_id: uuid.UUID, rating: int, difficulty: str | None, note: str) -> TestFeedback:
    """One per finished test. Sending it again replaces it."""
    a = owned_attempt(db, attempt_id, user_id)
    close_if_expired(db, a)
    if db.get(Result, a.id) is None:
        raise ExamError("Submit the test before rating it")
    new = insert(TestFeedback).values(attempt_id=a.id, user_id=user_id, rating=rating, difficulty=difficulty, note=note, created_at=utcnow())
    db.execute(new.on_conflict_do_update(index_elements=["attempt_id"], set_={k: new.excluded[k] for k in ("rating", "difficulty", "note", "created_at")}))
    db.commit()
    return db.get(TestFeedback, a.id, populate_existing=True)


def view(f: TestFeedback | None) -> dict | None:
    return f and {"rating": f.rating, "difficulty": f.difficulty, "note": f.note, "created_at": f.created_at}


def summary(db: Session) -> dict:
    """Over all feedback, whatever the list below it is showing."""
    ratings = dict(db.execute(select(TestFeedback.rating, func.count()).group_by(TestFeedback.rating)).all())
    difficulty = dict(db.execute(select(TestFeedback.difficulty, func.count()).where(TestFeedback.difficulty.is_not(None)).group_by(TestFeedback.difficulty)).all())
    n = sum(ratings.values())
    return {
        "count": n, "finished": db.scalar(select(func.count()).select_from(Result)), "average": round(sum(r * c for r, c in ratings.items()) / n, 1) if n else None,
        "ratings": {str(r): ratings.get(r, 0) for r in range(1, 6)}, "difficulty": {d: difficulty.get(d, 0) for d in ("easy", "right", "hard")},
    }  # fmt: skip


def listed(db: Session, show: str, page: int, size: int) -> tuple[list[dict], int]:
    """Newest first. `show`: all, note (with a comment) or low (unhappy)."""
    where = {"all": (), "note": (TestFeedback.note != "",), "low": (TestFeedback.rating <= LOW,)}[show]
    total = db.scalar(select(func.count()).select_from(TestFeedback).where(*where))
    rows = db.execute(
        select(TestFeedback, MockTest.title, MockTest.kind, Result.score, Result.max_score)
        .join(TestAttempt, TestAttempt.id == TestFeedback.attempt_id).join(MockTest, MockTest.id == TestAttempt.mock_test_id)
        .join(Result, Result.attempt_id == TestFeedback.attempt_id).where(*where)
        .order_by(TestFeedback.created_at.desc(), TestFeedback.attempt_id).offset((page - 1) * size).limit(size)
    )  # fmt: skip
    return [view(f) | {"id": str(f.attempt_id), "test": title, "kind": kind, "score": score, "max_score": top} for f, title, kind, score, top in rows], total
