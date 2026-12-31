"""Mistake notebook: wrong and guessed questions come back after 1, 3, 7 and 21 days until they are answered right each time.

Nothing here is typed in by hand. The notebook is worked out again from the student's own answers (tests and notebook), so it
stays right when an administrator corrects an answer key.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import (
    Mistake, MistakeReview, MockTestQuestion, Question, QuestionEligibility, StudentResponse, Subject, SyllabusVersion, TestAttempt,
)
from app.models.base import utcnow

from .exam import ExamError

GAPS = (1, 3, 7, 21)  # days
INDIA = timezone(timedelta(hours=5, minutes=30))


def due(at: datetime, step: int) -> datetime:
    """Midnight in India, so that a mistake made in the evening is ready the whole of the next day."""
    day = at.astimezone(INDIA).date() + timedelta(days=GAPS[step])
    return datetime.combine(day, time(), INDIA).astimezone(UTC)


@dataclass(frozen=True)
class Answer:
    at: datetime
    right: bool
    guessed: bool = False


@dataclass
class State:
    reason: str
    step: int
    missed: int
    due_at: datetime
    added_at: datetime
    learned_at: datetime | None = None


def replay(answers: Iterable[Answer]) -> State | None:
    """Where one question stands after these answers. None: it was never wrong or guessed."""
    s: State | None = None
    for a in sorted(answers, key=lambda a: a.at):
        if not a.right or a.guessed:
            reason = "guessed" if a.right else "wrong"
            if s is None:
                s = State(reason, 0, 0, due(a.at, 0), a.at)
            s.reason, s.step, s.due_at, s.learned_at = reason, 0, due(a.at, 0), None
            s.missed += not a.right
        elif s and s.learned_at is None and a.at >= s.due_at:  # right again too soon proves nothing
            if s.step == len(GAPS) - 1:
                s.learned_at = a.at
            else:
                s.step += 1
                s.due_at = due(a.at, s.step)
    return s


def refresh(db: Session, user_id: uuid.UUID, question_id: uuid.UUID | None = None) -> None:
    """Rebuild the notebook, or one question of it. A repeat of a question counts as the same question."""
    key = func.coalesce(Question.duplicate_of, Question.id)
    tests = (
        select(key, Question.correct_answers, StudentResponse.selected, StudentResponse.low_confidence, TestAttempt.submitted_at)
        .join(StudentResponse, StudentResponse.question_id == Question.id).join(TestAttempt, TestAttempt.id == StudentResponse.attempt_id)
        .where(TestAttempt.user_id == user_id, TestAttempt.status != "in_progress", StudentResponse.selected.is_not(None), Question.scoring != "dropped")
    )  # fmt: skip
    reviews = (
        select(key, Question.correct_answers, MistakeReview.selected, MistakeReview.guessed, MistakeReview.created_at)
        .join(MistakeReview, MistakeReview.question_id == Question.id).where(MistakeReview.user_id == user_id, Question.scoring != "dropped")
    )  # fmt: skip
    if question_id:
        tests, reviews = tests.where(key == question_id), reviews.where(key == question_id)
    answers: dict[uuid.UUID, list[Answer]] = defaultdict(list)
    for q in (tests, reviews):
        for qid, correct, selected, guessed, at in db.execute(q):
            answers[qid].append(Answer(at, selected in correct, guessed))
    rows = {qid: s for qid, a in answers.items() if (s := replay(a))}
    old = delete(Mistake).where(Mistake.user_id == user_id, Mistake.question_id.not_in(rows))
    db.execute(old.where(Mistake.question_id == question_id) if question_id else old)
    if rows:
        new = insert(Mistake)
        cols = ("reason", "step", "missed", "due_at", "learned_at", "added_at")
        db.execute(new.on_conflict_do_update(index_elements=["user_id", "question_id"], set_={c: new.excluded[c] for c in cols}),
                   [{"user_id": user_id, "question_id": qid} | vars(s) for qid, s in rows.items()])  # fmt: skip
    db.flush()


def _ensure(db: Session, user_id: uuid.UUID) -> None:
    """Students who took tests before the notebook existed get one from those tests."""
    if not db.scalar(select(func.count()).select_from(Mistake).where(Mistake.user_id == user_id)):
        refresh(db, user_id)
        db.commit()


def _usable(user_id: uuid.UUID, version_id: uuid.UUID) -> tuple:
    """Only sound questions inside the active syllabus, and none that the student is being tested on right now."""
    sitting = (
        select(MockTestQuestion.question_id).join(TestAttempt, TestAttempt.mock_test_id == MockTestQuestion.mock_test_id)
        .where(TestAttempt.user_id == user_id, TestAttempt.status == "in_progress", TestAttempt.deadline_at > utcnow())
    )  # fmt: skip
    allowed = select(QuestionEligibility.question_id).where(QuestionEligibility.version_id == version_id, QuestionEligibility.eligible)
    return (
        Mistake.user_id == user_id, Question.id.in_(allowed), Question.id.not_in(sitting), Question.status == "approved", Question.verified,
        Question.deleted_at.is_(None),
    )  # fmt: skip


def counts(db: Session, user_id: uuid.UUID, version: SyllabusVersion) -> dict:
    _ensure(db, user_id)
    now, open_ = utcnow(), Mistake.learned_at.is_(None)
    row = db.execute(
        select(func.count().filter(open_ & (Mistake.due_at <= now)), func.count().filter(open_), func.count().filter(~open_),
               func.min(Mistake.due_at).filter(open_ & (Mistake.due_at > now)))
        .select_from(Mistake).join(Question, Question.id == Mistake.question_id).where(*_usable(user_id, version.id))
    ).one()  # fmt: skip
    return {"due": row[0], "waiting": row[1] - row[0], "learned": row[2], "next_due_at": row[3]}


def due_now(db: Session, user_id: uuid.UUID, version: SyllabusVersion, limit: int) -> list[Mistake]:
    return list(db.scalars(
        select(Mistake).join(Question, Question.id == Mistake.question_id)
        .where(*_usable(user_id, version.id), Mistake.learned_at.is_(None), Mistake.due_at <= utcnow())
        .order_by(Mistake.due_at, Mistake.missed.desc(), Mistake.question_id).limit(limit)
    ).unique())  # fmt: skip


def listed(db: Session, user_id: uuid.UUID, version: SyllabusVersion, show: str, subject: str | None, page: int, size: int) -> tuple[list[Mistake], int]:
    where = [*_usable(user_id, version.id), Mistake.learned_at.is_not(None) if show == "learned" else Mistake.learned_at.is_(None)]
    if subject:
        where.append(Question.subject_id == select(Subject.id).where(Subject.code == subject).scalar_subquery())
    q = select(Mistake).join(Question, Question.id == Mistake.question_id).where(*where)
    order = (Mistake.learned_at.desc(),) if show == "learned" else (Mistake.due_at,)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    return list(db.scalars(q.order_by(*order, Mistake.question_id).offset((page - 1) * size).limit(size)).unique()), total


def answer(db: Session, user_id: uuid.UUID, version: SyllabusVersion, question_id: uuid.UUID, selected: str | None, guessed: bool, seconds: int) -> Mistake:
    m = db.scalar(
        select(Mistake).join(Question, Question.id == Mistake.question_id)
        .where(*_usable(user_id, version.id), Mistake.question_id == question_id).with_for_update(of=Mistake)
    )  # fmt: skip
    if m is None:
        raise ExamError("That question is not in your notebook", 404)
    if m.learned_at or m.due_at > utcnow():
        raise ExamError("This question isn't due yet")
    db.add(MistakeReview(user_id=user_id, question_id=question_id, selected=selected, guessed=guessed, seconds=seconds, created_at=utcnow()))
    db.flush()
    refresh(db, user_id, question_id)
    db.commit()
    return db.get(Mistake, (user_id, question_id), populate_existing=True)


def state_out(m: Mistake) -> dict:
    return {"reason": m.reason, "step": m.step, "missed": m.missed, "due_at": m.due_at, "learned_at": m.learned_at, "added_at": m.added_at,
            "ready": m.learned_at is None and m.due_at <= utcnow()}  # fmt: skip
