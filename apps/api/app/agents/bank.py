"""A short-lived copy of the usable question bank, so that many students starting a test together do not each read all of it.

The copy only speeds up choosing. `pick` checks every chosen question against the database before it is used, so a question
that was removed or corrected a moment ago never reaches a new test, whichever server process the change was made in."""

import threading
import time
import uuid
from collections.abc import Callable
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Question, QuestionEligibility

_kept: dict[tuple, tuple[float, Any]] = {}
_lock = threading.RLock()


class Row(NamedTuple):
    id: uuid.UUID
    chapter_id: int
    topic_id: int | None
    difficulty: str
    question_type: str
    paper: tuple


def kept(key: tuple, load: Callable[[], Any]) -> Any:
    """`load()`, or what it returned within the last BANK_CACHE_SECONDS. Treat the value as read-only."""
    seconds = get_settings().bank_cache_seconds
    if not seconds:
        return load()
    with _lock:  # the first request loads, the others wait for it instead of loading the same thing
        hit = _kept.get(key)
        if hit is None or hit[0] < time.monotonic() - seconds:
            hit = _kept[key] = (time.monotonic(), load())
        return hit[1]


def forget() -> None:
    with _lock:
        _kept.clear()


def _usable(version_id: uuid.UUID, origins: list[str]) -> tuple:
    return (
        QuestionEligibility.version_id == version_id, QuestionEligibility.eligible, Question.origin.in_(origins),
        Question.status == "approved", Question.verified, Question.scoring == "normal",
        Question.duplicate_of.is_(None), Question.deleted_at.is_(None),
    )  # fmt: skip


def by_chapter(db: Session, version_id: uuid.UUID, origins: list[str]) -> dict[int, list[Row]]:
    def load() -> dict[int, list[Row]]:
        out: dict[int, list[Row]] = {}
        for r in db.execute(
            select(Question.id, Question.chapter_id, Question.topic_id, Question.difficulty, Question.question_type,
                   Question.exam, Question.year, Question.paper_code)
            .join(QuestionEligibility, QuestionEligibility.question_id == Question.id).where(*_usable(version_id, origins))
        ):  # fmt: skip
            out.setdefault(r.chapter_id, []).append(Row(*r[:5], tuple(r[5:])))
        return out

    return kept(("rows", version_id, *origins), load)


def all_usable(db: Session, version_id: uuid.UUID, origins: list[str], ids: list[uuid.UUID]) -> bool:
    """Asks the database, not the copy."""
    found = db.scalars(
        select(Question.id).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(Question.id.in_(ids), *_usable(version_id, origins))
    ).all()  # fmt: skip
    return len(found) == len(set(ids))
