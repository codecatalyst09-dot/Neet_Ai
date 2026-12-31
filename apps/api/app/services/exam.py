"""Exam engine: tests, attempts, answers, scoring. The server clock is the only clock that counts."""

import logging
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, lazyload

from app.agents.graph import GenerationFailed, run_workflow
from app.core.config import get_settings
from app.core.db import session_scope
from app.models import (
    AIGenerationLog, AppSetting, MockTest, MockTestQuestion, Question, QuestionEligibility, Result, StudentResponse, SyllabusVersion, TestAttempt,
)
from app.models.base import utcnow

log = logging.getLogger("exam")
GRACE = timedelta(seconds=8)  # network slack for the last save
MAX_WARNINGS = 3  # leaving the test window this often submits the test
_pool = ThreadPoolExecutor(2, thread_name_prefix="test-builder")


class ExamError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ creating tests


def create_test(db: Session, user_id: uuid.UUID, version: SyllabusVersion, config: dict, title: str) -> MockTest:
    p = version.pattern
    if config["kind"] == "pyq":
        config = config | {"count": len(paper_questions(db, version, config["paper"]))}
    if config["kind"] == "full":
        minutes = p["duration_minutes"]
    else:
        minutes = config.get("duration_minutes") or max(5, round(config["count"] * p["duration_minutes"] / p["total_questions"]))
    t = MockTest(
        user_id=user_id, version_id=version.id, title=title, kind=config["kind"], source=config["source"], config=config,
        duration_minutes=minutes, marks_correct=p["marks_correct"], marks_wrong=p["marks_wrong"],
    )  # fmt: skip
    db.add(t)
    db.commit()
    if config["source"] == "pyq":
        build_test(t.id)  # takes well under a second
        db.refresh(t)
    else:
        _pool.submit(build_test, t.id)
    return t


def paper_questions(db: Session, version: SyllabusVersion, paper: dict) -> list[tuple[uuid.UUID, str]]:
    """One previous-year paper in subject order, without questions the selected syllabus has dropped."""
    qs = db.scalars(
        select(Question).join(QuestionEligibility, QuestionEligibility.question_id == Question.id).where(
            Question.origin == "pyq", Question.exam == paper["exam"], Question.year == paper["year"],
            Question.paper_code == paper["paper_code"], Question.status == "approved", Question.deleted_at.is_(None),
            Question.verified, QuestionEligibility.version_id == version.id, QuestionEligibility.eligible,
        )
    ).unique().all()  # fmt: skip
    if not qs:
        raise ExamError("That paper has no questions for this syllabus", 404)
    rank = {s["subject"]: i for i, s in enumerate(version.pattern["sections"])}
    qs = sorted(qs, key=lambda q: (rank.get(q.chapter.subject.code, 9), q.number or 0))
    return [(q.id, q.chapter.subject.code) for q in qs]


def build_test(test_id: uuid.UUID, llm=None, seed: int | None = None) -> None:
    with session_scope() as db:
        t = db.get(MockTest, test_id)
        config, version_id, user_id = t.config, t.version_id, t.user_id

    def progress(stage: str, pct: int) -> None:
        if config["source"] == "pyq":
            return  # ready before the student's request is answered, so nobody could see it
        with session_scope() as db:
            row = db.get(MockTest, test_id)
            row.stage, row.progress = stage, pct

    try:
        if config["kind"] == "pyq":
            with session_scope() as db:
                questions = paper_questions(db, db.get(SyllabusVersion, version_id), config["paper"])
            comp = {"pyq": len(questions), "ai": 0, "by_subject": dict(Counter(s for _, s in questions)), "paper": config["paper"]}
        else:
            questions, comp = run_workflow(
                config, version_id, user_id, llm=llm, progress=progress, seed=seed, mock_test_id=test_id
            )
        with session_scope() as db:
            t = db.get(MockTest, test_id)
            db.add_all(MockTestQuestion(mock_test_id=t.id, position=i + 1, question_id=q, section=s) for i, (q, s) in enumerate(questions))
            t.total_questions, t.composition = len(questions), comp
            t.status, t.progress, t.stage = "ready", 100, "Ready"
    except Exception as e:  # noqa: BLE001 - the student must see why, never an endless spinner
        expected = isinstance(e, GenerationFailed)
        if not expected:
            log.exception("building test %s failed", test_id)
        with session_scope() as db:
            t = db.get(MockTest, test_id)
            t.status, t.stage = "failed", "Failed"
            t.error = str(e) if expected else "Something went wrong while building this test. Try again."


def recover_interrupted() -> None:
    """At start-up. When several processes share the work, the others may be building tests right now, so only old ones count as dead."""
    dead = utcnow() - timedelta(minutes=15 if get_settings().web_concurrency > 1 else 0)
    with session_scope() as db:
        for t in db.scalars(select(MockTest).where(MockTest.status == "generating", MockTest.updated_at <= dead)):
            t.status, t.stage, t.error = "failed", "Failed", "The server restarted while this test was being built. Create it again."
        db.execute(update(AIGenerationLog).where(AIGenerationLog.status == "running", AIGenerationLog.created_at <= dead).values(status="failed", error="Interrupted by a restart"))
        check = db.get(AppSetting, "llm_check")
        if check and check.value.get("status") == "running" and check.updated_at <= dead:
            check.value = check.value | {"status": "failed", "error": "The server restarted during the check."}


# ------------------------------------------------------------------ attempts


def owned_test(db: Session, test_id: uuid.UUID, user_id: uuid.UUID) -> MockTest:
    t = db.get(MockTest, test_id)
    if t is None or t.deleted_at or t.user_id != user_id:
        raise ExamError("Test not found", 404)
    return t


def owned_attempt(db: Session, attempt_id: uuid.UUID, user_id: uuid.UUID, lock: bool = False) -> TestAttempt:
    q = select(TestAttempt).where(TestAttempt.id == attempt_id, TestAttempt.user_id == user_id)
    a = db.scalar(q.with_for_update(of=TestAttempt) if lock else q)
    if a is None:
        raise ExamError("Attempt not found", 404)
    return a


def start(db: Session, test: MockTest, user_id: uuid.UUID) -> TestAttempt:
    if test.status != "ready":
        raise ExamError("This test is not ready yet")
    open_q = select(TestAttempt).where(
        TestAttempt.mock_test_id == test.id, TestAttempt.user_id == user_id, TestAttempt.status == "in_progress"
    )
    a = db.scalar(open_q)
    if a and not close_if_expired(db, a):
        return a  # resume
    now = utcnow()
    a = TestAttempt(mock_test_id=test.id, user_id=user_id, started_at=now, deadline_at=now + timedelta(minutes=test.duration_minutes))
    db.add(a)
    try:
        db.commit()
    except IntegrityError:  # double click: the other request created it
        db.rollback()
        a = db.scalar(open_q)
    return a


def close_if_expired(db: Session, a: TestAttempt) -> bool:
    if a.status == "in_progress" and utcnow() > a.deadline_at + GRACE:
        submit(db, a.id, a.user_id, auto=True)
        db.refresh(a)
    return a.status != "in_progress"


def save_answer(
    db: Session, attempt_id: uuid.UUID, user_id: uuid.UUID, question_id: uuid.UUID, selected: str | None, marked: bool,
    low_confidence: bool, seconds: int, path: list[str | None] | None = None,
) -> TestAttempt:
    a = owned_attempt(db, attempt_id, user_id, lock=True)
    if a.status != "in_progress":
        raise ExamError("This test has already been submitted")
    if utcnow() > a.deadline_at + GRACE:
        submit(db, a.id, user_id, auto=True)
        raise ExamError("Time is up. Your test was submitted with the answers saved so far.", 410)
    if not db.scalar(select(MockTestQuestion.position).where(
        MockTestQuestion.mock_test_id == a.mock_test_id, MockTestQuestion.question_id == question_id)):  # fmt: skip
        raise ExamError("That question is not part of this test", 404)
    # the browser reports time per question; it can never add up to more than the time that has passed
    spent = db.scalar(select(func.coalesce(func.sum(StudentResponse.time_spent_seconds), 0)).where(StudentResponse.attempt_id == a.id))
    elapsed = int((utcnow() - a.started_at).total_seconds())
    seconds = max(0, min(seconds, elapsed - spent))
    # nothing else writes this attempt while it is locked, so the choices so far can be read and extended
    old = db.execute(select(StudentResponse.selected, StudentResponse.answer_changes, StudentResponse.answer_path)
                     .where(StudentResponse.attempt_id == a.id, StudentResponse.question_id == question_id)).first()  # fmt: skip
    changes, trail = choices(old.selected if old else None, path if path and path[-1] == selected else [selected])
    row = dict(attempt_id=a.id, question_id=question_id, selected=selected, marked_for_review=marked, low_confidence=low_confidence,
               time_spent_seconds=seconds, answer_changes=changes + (old.answer_changes if old else 0),
               answer_path=((old.answer_path if old else "") + trail)[:240], updated_at=utcnow())  # fmt: skip
    stmt = insert(StudentResponse).values(**row)
    db.execute(stmt.on_conflict_do_update(
        index_elements=["attempt_id", "question_id"],
        set_={
            "selected": stmt.excluded.selected, "marked_for_review": stmt.excluded.marked_for_review,
            "low_confidence": stmt.excluded.low_confidence, "updated_at": stmt.excluded.updated_at,
            "time_spent_seconds": StudentResponse.time_spent_seconds + stmt.excluded.time_spent_seconds,
            "answer_changes": stmt.excluded.answer_changes, "answer_path": stmt.excluded.answer_path,
        },
    ))  # fmt: skip
    db.commit()
    return a


def warn(db: Session, attempt_id: uuid.UUID, user_id: uuid.UUID, count: int) -> TestAttempt:
    """The student left the test window. The last allowed warning submits the test with the answers saved so far."""
    a = owned_attempt(db, attempt_id, user_id, lock=True)
    if a.status == "in_progress":
        a.warnings = max(a.warnings, min(count, MAX_WARNINGS))
        if a.warnings >= MAX_WARNINGS or utcnow() > a.deadline_at + GRACE:
            submit(db, a.id, user_id, auto=True)
    db.commit()
    return a


def choices(before: str | None, steps: list[str | None]) -> tuple[int, str]:
    """How often the answer changed since `before`, and the letters in order ("-" is a cleared answer)."""
    n, trail = 0, ""
    for s in steps:
        if s != before:
            n += before is not None
            trail += s or "-"
            before = s
    return n, trail


# ------------------------------------------------------------------ scoring


def mark(q: Question, selected: str | None, plus: int, minus: int) -> tuple[bool | None, int]:
    """(is_correct, marks). A dropped question gives every candidate full marks."""
    if q.scoring == "dropped":
        return True, plus
    if selected is None:
        return None, 0
    return (True, plus) if selected in q.correct_answers else (False, minus)


def _bucket() -> dict:
    return {"total": 0, "correct": 0, "incorrect": 0, "unanswered": 0, "score": 0, "seconds": 0}


def _finish(b: dict) -> dict:
    tried = b["correct"] + b["incorrect"]
    b["accuracy"] = round(100 * b["correct"] / tried, 1) if tried else None
    answered = b["correct"] + b["incorrect"]  # questions never reached must not make a slow student look fast
    b["avg_seconds"] = round(b["seconds"] / answered, 1) if answered else None
    return b


def submit(db: Session, attempt_id: uuid.UUID, user_id: uuid.UUID, auto: bool = False) -> Result:
    a = owned_attempt(db, attempt_id, user_id, lock=True)
    if done := db.get(Result, a.id):
        return done  # submitting twice is harmless
    late = utcnow() > a.deadline_at + GRACE
    a.status = "auto_submitted" if auto or late else "submitted"
    a.submitted_at = min(utcnow(), a.deadline_at)
    result, question_ids = grade(db, a)
    from app.analytics import engine

    engine.refresh(db, a.user_id)
    engine.recalibrate(db, question_ids)
    db.commit()
    return result


def grade(db: Session, a: TestAttempt) -> tuple[Result, list[uuid.UUID]]:
    """Mark every response of a closed attempt and store its result."""
    t = a.test
    marking_only = joinedload(MockTestQuestion.question).options(lazyload(Question.options), lazyload(Question.sources))
    rows = db.scalars(select(MockTestQuestion).where(MockTestQuestion.mock_test_id == t.id).order_by(MockTestQuestion.position)
                      .options(marking_only)).unique().all()  # fmt: skip
    responses = {r.question_id: r for r in db.scalars(select(StudentResponse).where(StudentResponse.attempt_id == a.id))}
    groups: dict[str, dict] = {k: defaultdict(_bucket) for k in ("subject", "section", "chapter", "topic", "difficulty", "type")}
    totals: Counter = Counter()
    pace: dict[str, dict] = {k: {"count": 0, "correct": 0} for k in ("under_30s", "30_to_60s", "60_to_120s", "over_120s")}
    for m in rows:
        q, r = m.question, responses.get(m.question_id)
        if r is None:
            r = StudentResponse(attempt_id=a.id, question_id=q.id)
            r.time_spent_seconds = 0
            db.add(r)
        r.is_correct, r.marks = mark(q, r.selected, t.marks_correct, t.marks_wrong)
        state = "unanswered" if r.is_correct is None else "correct" if r.is_correct else "incorrect"
        totals[state] += 1
        totals["score"] += r.marks
        keys = {"subject": m.section, "section": q.chapter.section, "chapter": str(q.chapter_id), "difficulty": q.difficulty, "type": q.question_type}
        if q.topic_id:
            keys["topic"] = str(q.topic_id)
        for g, k in keys.items():
            b = groups[g][k]
            b["total"] += 1
            b[state] += 1
            b["score"] += r.marks
            b["seconds"] += r.time_spent_seconds
        groups["chapter"][keys["chapter"]] |= {"name": q.chapter.name, "subject": m.section}
        if q.topic_id:
            groups["topic"][keys["topic"]] |= {"name": q.topic.name, "chapter": q.chapter.name}
        if r.selected:
            s = r.time_spent_seconds
            p = pace["under_30s" if s < 30 else "30_to_60s" if s < 60 else "60_to_120s" if s < 120 else "over_120s"]
            p["count"] += 1
            p["correct"] += bool(r.is_correct)
    tried = totals["correct"] + totals["incorrect"]
    result = Result(
        attempt_id=a.id, user_id=a.user_id, score=totals["score"], max_score=len(rows) * t.marks_correct, correct=totals["correct"],
        incorrect=totals["incorrect"], unanswered=totals["unanswered"],
        accuracy=round(100 * totals["correct"] / tried, 1) if tried else None,
        time_taken_seconds=max(0, int((a.submitted_at - a.started_at).total_seconds())),
        breakdown={g: {k: _finish(b) for k, b in d.items()} for g, d in groups.items()} | {"pace": pace},
    )  # fmt: skip
    db.add(result)
    db.flush()
    return result, [m.question_id for m in rows]


def regrade(db: Session, question_id: uuid.UUID) -> int:
    """After an answer is corrected, mark every finished attempt that contained the question again."""
    from app.analytics import engine

    attempts = db.scalars(
        select(TestAttempt).join(MockTestQuestion, MockTestQuestion.mock_test_id == TestAttempt.mock_test_id)
        .where(MockTestQuestion.question_id == question_id, TestAttempt.status != "in_progress")
    ).all()  # fmt: skip
    for a in attempts:
        if old := db.get(Result, a.id):
            db.delete(old)
            db.flush()
        grade(db, a)
    for user_id in {a.user_id for a in attempts}:
        engine.refresh(db, user_id)
    return len(attempts)


def close_expired(db: Session, user_id: uuid.UUID) -> None:
    for a in db.scalars(select(TestAttempt).where(
        TestAttempt.user_id == user_id, TestAttempt.status == "in_progress", TestAttempt.deadline_at < utcnow() - GRACE)).all():  # fmt: skip
        submit(db, a.id, user_id, auto=True)


def in_open_attempt(db: Session, user_id: uuid.UUID, question_id: uuid.UUID) -> bool:
    """True while the student is sitting a test that contains this question."""
    return db.scalar(
        select(TestAttempt.id).join(MockTestQuestion, MockTestQuestion.mock_test_id == TestAttempt.mock_test_id)
        .where(TestAttempt.user_id == user_id, TestAttempt.status == "in_progress", TestAttempt.deadline_at > utcnow(),
               MockTestQuestion.question_id == question_id).limit(1)
    ) is not None  # fmt: skip


