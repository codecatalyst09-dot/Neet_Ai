"""Fills slots from the verified questions: past papers, the coaching question bank, or both."""

import random
import uuid
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import MockTest, MockTestQuestion

from . import bank
from .blueprint import ORIGINS, Slot


def pick(
    db: Session, version_id: uuid.UUID, user_id: uuid.UUID | None, slots: list[Slot], used: set[uuid.UUID],
    seed: int | None = None, include_approved_ai: bool = False, *, collection: str,
) -> dict[int, uuid.UUID]:
    """slot index -> question id. New questions come first, then the slot's kind and difficulty, spread over many papers."""
    origins = [*ORIGINS[collection], "ai"] if include_approved_ai else ORIGINS[collection]
    seen: Counter = Counter()
    if user_id:
        seen.update(
            db.scalars(
                select(MockTestQuestion.question_id).join(MockTest, MockTest.id == MockTestQuestion.mock_test_id)
                .where(MockTest.user_id == user_id)
            )
        )  # fmt: skip
    out = _choose(bank.by_chapter(db, version_id, origins), slots, seen, used, random.Random(seed))
    if out and get_settings().bank_cache_seconds and not bank.all_usable(db, version_id, origins, list(out.values())):
        bank.forget()  # a question was removed or corrected since the copy was made: choose again from the database
        out = _choose(bank.by_chapter(db, version_id, origins), slots, seen, used, random.Random(seed))
    return out


def _choose(by_chapter: dict[int, list[bank.Row]], slots: list[Slot], seen: Counter, used: set[uuid.UUID], rng: random.Random) -> dict[int, uuid.UUID]:
    cap = max(3, round(len(slots) * 0.08))  # no single paper supplies more than 8% of a test
    papers: dict[tuple, int] = {}
    taken, out = set(used), {}

    def choose(cands: list[bank.Row], slot: Slot) -> bank.Row | None:
        free = [r for r in cands if r.id not in taken]
        if not free:
            return None
        least = min(seen.get(r.id, 0) for r in free) if seen else 0
        fresh = [r for r in free if seen.get(r.id, 0) == least] if seen else free  # a repeat is worse than a different kind of question
        kind = [r for r in fresh if r.question_type == slot.qtype]
        level = [r for r in fresh if r.difficulty == slot.difficulty]
        both = [r for r in kind if r.difficulty == slot.difficulty]
        for group in (both, level, kind, fresh) if slot.level_first else (both, kind, level, fresh):
            if ok := [r for r in group if papers.get(r.paper, 0) < cap]:
                return rng.choice(ok)
        return rng.choice(fresh)

    for slot in slots:
        cands = by_chapter.get(slot.chapter_id, [])
        if slot.topic_ids:
            cands = [r for r in cands if r.topic_id in slot.topic_ids]
        if r := choose(cands, slot):
            out[slot.index] = r.id
            taken.add(r.id)
            papers[r.paper] = papers.get(r.paper, 0) + 1
    return out
