"""The mistake notebook and mistake reports."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.core.limits import rate_limit
from app.core.security import DB, CurrentUser
from app.models import Mistake
from app.schemas.api import NotebookAnswerIn, ReportIn
from app.services import exam, notebook, reports
from app.services.tutor import active_version
from app.services.views import exam_view, review_view

router = APIRouter(prefix="/api", tags=["notebook"])


def _card(m: Mistake) -> dict:
    """No answer here: a question is waiting to be tried again."""
    return exam_view(m.question) | {"subject": m.question.chapter.subject.code, "mistake": notebook.state_out(m)}


@router.get("/notebook/summary")
def summary(user: CurrentUser, db: DB) -> dict:
    exam.close_expired(db, user.id)
    return notebook.counts(db, user.id, active_version(db))


@router.get("/notebook")
def listed(
    user: CurrentUser, db: DB, show: Literal["open", "learned"] = "open", subject: Literal["physics", "chemistry", "biology"] | None = None,
    page: Annotated[int, Query(ge=1)] = 1, size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict:  # fmt: skip
    rows, total = notebook.listed(db, user.id, active_version(db), show, subject, page, size)
    return {"items": [_card(m) for m in rows], "total": total, "page": page, "size": size}


@router.get("/notebook/due")
def due(user: CurrentUser, db: DB, limit: Annotated[int, Query(ge=1, le=50)] = 20) -> list[dict]:
    exam.close_expired(db, user.id)
    return [_card(m) for m in notebook.due_now(db, user.id, active_version(db), limit)]


@router.post("/notebook/{question_id}/answer")
def answer(question_id: uuid.UUID, body: NotebookAnswerIn, user: CurrentUser, db: DB) -> dict:
    """Check one answer. The reply shows the right one and when the question comes back."""
    m = notebook.answer(db, user.id, active_version(db), question_id, body.selected, body.guessed, body.time_spent_seconds)
    return review_view(m.question) | {
        "selected": body.selected, "low_confidence": body.guessed, "is_correct": body.selected in m.question.correct_answers,
        "time_spent_seconds": body.time_spent_seconds, "mistake": notebook.state_out(m),
        "report": reports.student_view(reports.mine(db, user.id, [question_id]).get(question_id)),
    }  # fmt: skip


@router.post("/questions/{question_id}/report", status_code=201, dependencies=[Depends(rate_limit("report", 30, 600))])
def report(question_id: uuid.UUID, body: ReportIn, user: CurrentUser, db: DB) -> dict:
    """Tell the administrators that something about a question is wrong."""
    return reports.student_view(reports.report(db, user.id, question_id, body.kind, body.note))
