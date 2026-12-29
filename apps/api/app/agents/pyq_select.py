"""Fills slots from the verified previous-year bank."""

import random
import uuid
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MockTest, MockTestQuestion, Question, QuestionEligibility

from .blueprint import Slot


def pick(
    db: Session, version_id: uuid.UUID, user_id: uuid.UUID | None, slots: list[Slot], used: set[uuid.UUID],
    seed: int | None = None, include_approved_ai: bool = False,
) -> dict[int, uuid.UUID]:
    """slot index -> question id. New questions come first, then the slot's kind and difficulty, spread over many papers."""
    rng = random.Random(seed)
    origins = ["pyq", "ai"] if include_approved_ai else ["pyq"]
    rows = db.execute(
        select(Question.id, Question.subject_id, Question.chapter_id, Question.topic_id, Question.difficulty,
               Question.question_type, Question.exam,
               Question.year, Question.paper_code)
        .join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(
            QuestionEligibility.version_id == version_id, QuestionEligibility.eligible, Question.origin.in_(origins),
            Question.status == "approved", Question.verified, Question.scoring == "normal",
            Question.duplicate_of.is_(None), Question.deleted_at.is_(None),
        )
    ).all()  # fmt: skip
    seen: Counter = Counter()
    if user_id:
        seen.update(
            db.scalars(
                select(MockTestQuestion.question_id).join(MockTest, MockTest.id == MockTestQuestion.mock_test_id)
                .where(MockTest.user_id == user_id)
            )
        )  # fmt: skip
    by_chapter: dict[int, list] = {}
    subject_of: dict[int, int] = {}
    for r in rows:
        by_chapter.setdefault(r.chapter_id, []).append(r)
        subject_of[r.chapter_id] = r.subject_id
    cap = max(3, round(len(slots) * 0.08))  # no single paper supplies more than 8% of a test
    papers: Counter = Counter()
    taken, out = set(used), {}

    def choose(cands: list, slot: Slot):
        free = [r for r in cands if r.id not in taken]
        if not free:
            return None
        least = min(seen[r.id] for r in free)
        fresh = [r for r in free if seen[r.id] == least]  # a repeat is worse than a different kind of question
        kind = [r for r in fresh if r.question_type == slot.qtype]
        level = [r for r in fresh if r.difficulty == slot.difficulty]
        both = [r for r in kind if r.difficulty == slot.difficulty]
        for group in (both, level, kind, fresh) if slot.level_first else (both, kind, level, fresh):
            if ok := [r for r in group if papers[r.exam, r.year, r.paper_code] < cap]:
                return rng.choice(ok)
        return rng.choice(fresh)

    for slot in slots:
        cands = by_chapter.get(slot.chapter_id, [])
        if slot.topic_ids:
            cands = [r for r in cands if r.topic_id in slot.topic_ids]
        if r := choose(cands, slot):
            out[slot.index] = r.id
            taken.add(r.id)
            papers[r.exam, r.year, r.paper_code] += 1
    return out
