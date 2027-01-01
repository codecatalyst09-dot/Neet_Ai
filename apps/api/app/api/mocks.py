import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.analytics import engine as analytics
from app.analytics import study, timing
from app.core.config import get_settings
from app.core.limits import rate_limit
from app.core.security import DB, AdminUser, CurrentUser
from app.ingestion.textnorm import paper_name
from app.models import MockTest, MockTestQuestion, Question, Result, StudentResponse, SyllabusVersion, TestAttempt, TestFeedback
from app.models.base import utcnow
from app.schemas.api import AnswerIn, FeedbackIn, GenerateTestIn, WarningIn
from app.services import exam, feedback, media, reports
from app.services.tutor import active_version
from app.services.views import exam_view, review_view

router = APIRouter(prefix="/api", tags=["mock tests"])
KIND_TITLES = {"full": "Full NEET mock", "subject": "Subject test", "chapter": "Chapter test", "topic": "Topic test",
               "custom": "Custom test", "adaptive": "Adaptive test"}  # fmt: skip


def test_out(t: MockTest, attempts: list[tuple[TestAttempt, Result | None]] = ()) -> dict:
    return {
        "id": str(t.id), "title": t.title, "kind": t.kind, "source": t.source, "status": t.status, "progress": t.progress, "stage": t.stage,
        "error": t.error, "total_questions": t.total_questions, "duration_minutes": t.duration_minutes, "marks_correct": t.marks_correct,
        "marks_wrong": t.marks_wrong, "max_score": t.total_questions * t.marks_correct, "composition": t.composition, "config": t.config,
        "created_at": t.created_at,
        "attempts": [
            {"id": str(a.id), "status": a.status, "started_at": a.started_at, "deadline_at": a.deadline_at, "submitted_at": a.submitted_at,
             "score": r.score if r else None, "max_score": r.max_score if r else None, "accuracy": r.accuracy if r else None}
            for a, r in attempts
        ],
    }  # fmt: skip


def _attempts(db: DB, user_id: uuid.UUID, test_ids: list[uuid.UUID]) -> dict[uuid.UUID, list]:
    out: dict[uuid.UUID, list] = {}
    for a, r in db.execute(
        select(TestAttempt, Result).outerjoin(Result, Result.attempt_id == TestAttempt.id)
        .where(TestAttempt.user_id == user_id, TestAttempt.mock_test_id.in_(test_ids)).order_by(TestAttempt.started_at.desc())
    ).unique():  # fmt: skip
        out.setdefault(a.mock_test_id, []).append((a, r))
    return out


@router.post("/mock-tests/generate", status_code=201, dependencies=[Depends(rate_limit("generate", 20, 600))])
def generate(body: GenerateTestIn, user: CurrentUser, db: DB) -> dict:
    """Create a test. Previous-year tests are ready at once; tests with AI questions report progress until status is `ready`."""
    if body.source != "pyq" and get_settings().ai_scope != "full":
        raise HTTPException(409, "Tests are built only from previous-year papers and the question bank. AI question writing is switched off.")
    if body.source != "pyq":
        from app.agents import qualify
        from app.agents.llm import LLMUnavailable, is_configured

        if not is_configured():
            raise LLMUnavailable("AI questions need a model, and none is configured. Choose previous-year questions, or ask an administrator to set one up.")
        if not qualify.is_trusted():
            raise HTTPException(409, "The connected AI model hasn't passed its accuracy check on past questions, so it can't write tests yet. Choose previous-year questions, or ask an administrator to run the check.")
    v = db.get(SyllabusVersion, body.syllabus_version_id) if body.syllabus_version_id else active_version(db)
    if v is None:
        raise HTTPException(404, "Syllabus version not found")
    cfg = body.model_dump(exclude={"syllabus_version_id", "title"}, exclude_none=True, mode="json")
    title = body.title or (
        paper_name(body.paper.exam, body.paper.year, body.paper.paper_code)
        if body.paper and body.kind == "pyq" else KIND_TITLES[body.kind]
    )
    t = exam.create_test(db, user.id, v, cfg, title)
    if t.status == "failed":
        raise HTTPException(422, t.error)
    return test_out(t)


@router.get("/mock-tests")
def list_tests(user: CurrentUser, db: DB, page: Annotated[int, Query(ge=1)] = 1, size: Annotated[int, Query(ge=1, le=50)] = 20) -> dict:
    exam.close_expired(db, user.id)
    where = (MockTest.user_id == user.id, MockTest.deleted_at.is_(None))
    total = db.scalar(select(func.count()).select_from(MockTest).where(*where))
    rows = db.scalars(select(MockTest).where(*where).order_by(MockTest.created_at.desc()).offset((page - 1) * size).limit(size)).all()
    att = _attempts(db, user.id, [t.id for t in rows])
    return {"items": [test_out(t, att.get(t.id, [])) for t in rows], "total": total, "page": page, "size": size}


@router.get("/mock-tests/{test_id}")
def get_test(test_id: uuid.UUID, user: CurrentUser, db: DB) -> dict:
    exam.close_expired(db, user.id)
    t = exam.owned_test(db, test_id, user.id)
    return test_out(t, _attempts(db, user.id, [t.id]).get(t.id, []))


@router.delete("/mock-tests/{test_id}", status_code=204)
def delete_test(test_id: uuid.UUID, user: CurrentUser, db: DB) -> None:
    """Hides the test. Finished results stay in the student's analytics."""
    t = exam.owned_test(db, test_id, user.id)
    if db.scalar(select(TestAttempt.id).where(TestAttempt.mock_test_id == t.id, TestAttempt.status == "in_progress")):
        raise exam.ExamError("Submit the attempt in progress before deleting this test")
    t.deleted_at = utcnow()
    db.commit()


@router.post("/mock-tests/{test_id}/start")
def start_test(test_id: uuid.UUID, user: CurrentUser, db: DB) -> dict:
    """Start, or resume if an attempt is already open."""
    a = exam.start(db, exam.owned_test(db, test_id, user.id), user.id)
    return {"attempt_id": str(a.id), "started_at": a.started_at, "deadline_at": a.deadline_at, "server_time": datetime.now(UTC)}


@router.post("/mock-tests/{test_id}/submit")
def submit_test(test_id: uuid.UUID, user: CurrentUser, db: DB) -> dict:
    """Submit the open attempt. Submitting again returns the stored result."""
    exam.owned_test(db, test_id, user.id)
    a = db.scalar(
        select(TestAttempt).where(TestAttempt.mock_test_id == test_id, TestAttempt.user_id == user.id)
        .order_by((TestAttempt.status == "in_progress").desc(), TestAttempt.started_at.desc()).limit(1)
    )  # fmt: skip
    if a is None:
        raise exam.ExamError("Start the test before submitting it")
    return result_out(exam.submit(db, a.id, user.id), a)


# ------------------------------------------------------------------ attempts


def result_out(r: Result, a: TestAttempt) -> dict:
    return {
        "attempt_id": str(r.attempt_id), "test_id": str(a.mock_test_id), "title": a.test.title, "kind": a.test.kind, "status": a.status,
        "score": r.score, "max_score": r.max_score, "percent": round(100 * r.score / r.max_score, 1) if r.max_score else None,
        "correct": r.correct, "incorrect": r.incorrect, "unanswered": r.unanswered, "accuracy": r.accuracy,
        "time_taken_seconds": r.time_taken_seconds, "duration_minutes": a.test.duration_minutes, "submitted_at": a.submitted_at,
        "marks_correct": a.test.marks_correct, "marks_wrong": a.test.marks_wrong, "breakdown": r.breakdown,
        "stopped_by_warnings": a.warnings >= exam.MAX_WARNINGS,
    }  # fmt: skip


@router.get("/attempts/{attempt_id}")
def get_attempt(attempt_id: uuid.UUID, user: CurrentUser, db: DB) -> dict:
    """Everything the exam screen needs. Answers and solutions are never part of this payload."""
    a = exam.owned_attempt(db, attempt_id, user.id)
    exam.close_if_expired(db, a)
    out = {
        "id": str(a.id), "test_id": str(a.mock_test_id), "title": a.test.title, "status": a.status, "started_at": a.started_at,
        "deadline_at": a.deadline_at, "server_time": datetime.now(UTC), "duration_minutes": a.test.duration_minutes,
        "marks_correct": a.test.marks_correct, "marks_wrong": a.test.marks_wrong, "questions": [], "responses": {},
        "warnings": a.warnings, "max_warnings": exam.MAX_WARNINGS,
    }  # fmt: skip
    if a.status == "in_progress":
        rows = db.scalars(select(MockTestQuestion).where(MockTestQuestion.mock_test_id == a.mock_test_id).order_by(MockTestQuestion.position)
                          .options(joinedload(MockTestQuestion.question).lazyload(Question.sources))).unique()  # fmt: skip
        out["questions"] = [exam_view(m.question) | {"position": m.position, "section": m.section} for m in rows]
        out["responses"] = {
            str(r.question_id): {"selected": r.selected, "marked_for_review": r.marked_for_review, "low_confidence": r.low_confidence,
                                 "time_spent_seconds": r.time_spent_seconds}
            for r in db.scalars(select(StudentResponse).where(StudentResponse.attempt_id == a.id))
        }  # fmt: skip
    return out


@router.post("/attempts/{attempt_id}/answer")
def answer(attempt_id: uuid.UUID, body: AnswerIn, user: CurrentUser, db: DB) -> dict:
    a = exam.save_answer(db, attempt_id, user.id, body.question_id, body.selected, body.marked_for_review, body.low_confidence, body.time_spent_seconds, body.path)
    return {"saved": True, "deadline_at": a.deadline_at, "server_time": datetime.now(UTC)}


@router.post("/attempts/{attempt_id}/warnings")
def warning(attempt_id: uuid.UUID, body: WarningIn, user: CurrentUser, db: DB) -> dict:
    """The student left the test window. The third warning submits the test."""
    a = exam.warn(db, attempt_id, user.id, body.count)
    return {"warnings": a.warnings, "status": a.status}


def _finished(db: DB, attempt_id: uuid.UUID, user_id: uuid.UUID) -> tuple[TestAttempt, Result]:
    a = exam.owned_attempt(db, attempt_id, user_id)
    exam.close_if_expired(db, a)
    r = db.get(Result, a.id)
    if r is None:
        raise exam.ExamError("Submit the test to see its result")
    return a, r


@router.get("/attempts/{attempt_id}/result")
def result(attempt_id: uuid.UUID, user: CurrentUser, db: DB) -> dict:
    a, r = _finished(db, attempt_id, user.id)
    return result_out(r, a)


@router.get("/attempts/{attempt_id}/analysis")
def analysis(attempt_id: uuid.UUID, user: CurrentUser, db: DB) -> dict:
    """The result plus every question with the student's answer, the key, its source, and what to practise next."""
    a, r = _finished(db, attempt_id, user.id)
    responses = {x.question_id: x for x in db.scalars(select(StudentResponse).where(StudentResponse.attempt_id == a.id))}
    rows = db.scalars(select(MockTestQuestion).where(MockTestQuestion.mock_test_id == a.mock_test_id).order_by(MockTestQuestion.position)).unique().all()
    reported = reports.mine(db, user.id, [m.question_id for m in rows])
    questions = []
    for m in rows:
        x = responses.get(m.question_id)
        questions.append(review_view(m.question) | {
            "position": m.position, "section": m.section, "selected": x.selected if x else None, "is_correct": x.is_correct if x else None,
            "marks": x.marks if x else 0, "time_spent_seconds": x.time_spent_seconds if x else 0, "answer_changes": x.answer_changes if x else 0,
            "marked_for_review": bool(x and x.marked_for_review), "low_confidence": bool(x and x.low_confidence),
            "answer_path": x.answer_path if x else "", "report": reports.student_view(reported.get(m.question_id)),
        })  # fmt: skip
    tests = db.scalar(select(func.count()).select_from(Result).where(Result.user_id == user.id))
    return {
        "result": result_out(r, a), "questions": questions,
        "timing": timing.of_attempt(questions, a.test.duration_minutes, a.test.marks_correct, a.test.marks_wrong),
        "recommendations": analytics.recommend(analytics.chapter_rows(db, user.id), tests),
        "feedback": feedback.view(db.get(TestFeedback, a.id)),
    }  # fmt: skip


@router.post("/attempts/{attempt_id}/feedback", status_code=201, dependencies=[Depends(rate_limit("feedback", 30, 600))])
def give_feedback(attempt_id: uuid.UUID, body: FeedbackIn, user: CurrentUser, db: DB) -> dict:
    """What the student thought of a finished test. Sending it again replaces it."""
    return feedback.view(feedback.give(db, user.id, attempt_id, body.rating, body.difficulty, body.note.strip()))


# ------------------------------------------------------------------ analytics and pictures


@router.get("/analytics/dashboard", tags=["analytics"])
def dashboard(user: CurrentUser, db: DB) -> dict:
    exam.close_expired(db, user.id)
    return analytics.dashboard(db, user.id)


@router.get("/analytics/study-next", tags=["analytics"])
def study_next(user: CurrentUser, db: DB) -> list[dict]:
    """The chapters that cost this student the most marks, where the books teach what was missed, and a short test for each."""
    return study.study_next(db, user.id, active_version(db))


@router.get("/analytics/time", tags=["analytics"])
def time_analysis(user: CurrentUser, db: DB) -> dict:
    return timing.overall(db, user.id)


def _question(db: DB, question_id: uuid.UUID) -> Question:
    q = db.get(Question, question_id)
    if q is None or q.deleted_at:
        raise HTTPException(404, "Question not found")
    return q


_CACHE = {"Cache-Control": "private, max-age=604800, immutable"}


def _picture(data: bytes, media_type: str) -> Response:
    return Response(data, media_type=media_type, headers=_CACHE)


@router.get("/media/questions/{question_id}/figures/{index}", tags=["media"], response_class=Response)
def figure(question_id: uuid.UUID, index: int, user: CurrentUser, db: DB) -> Response:
    if index < 0:
        raise HTTPException(404, "Picture not found")
    return _picture(*media.render(db, _question(db, question_id), index))


@router.get("/media/questions/{question_id}/original", tags=["media"], response_class=Response)
def original(question_id: uuid.UUID, admin: AdminUser, db: DB) -> Response:
    """The question exactly as printed in the source paper, for administrators who check the typed text."""
    return _picture(*media.render(db, _question(db, question_id)))
