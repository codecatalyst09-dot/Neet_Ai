"""Writes explanations before students ask, so that opening one later costs nothing. Run with `python -m app.cli explain`.

Each goes through `tutor.explain`: it is saved only if the model has passed its accuracy check, reaches the answer in
the key, and a second reading of every claim finds no mistake.
Safe to stop and to repeat: every run goes on with the questions that are left."""

import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import exists, func, select

from app.agents import qualify
from app.agents.bank import _usable
from app.agents.llm import LLMBadOutput, LLMUnavailable, get_llm
from app.core.config import get_settings
from app.core.db import session_scope
from app.models import AIGenerationLog, Question, QuestionEligibility
from app.services import tutor

TROUBLE = 5  # unusable replies in a row: something is wrong with the model, so stop spending requests


WHY = {
    "disagreed": "the model reached another answer than the key. Check this question",
    "faulty": "the second check still found a mistake in the explanation",
    "failed": "unusable reply",
}


class ExplainError(Exception):
    pass


def waiting(limit: int | None = None) -> list[uuid.UUID]:
    """Questions that tests can use and that have no explanation yet, newest papers first. Left out: those that need a picture, and
    those where a model already disagreed with the key, because asking again seldom helps. A teacher should look at those."""
    with session_scope() as db:
        v = tutor.active_version(db)
        tried = exists().where(
            AIGenerationLog.kind == "explain", AIGenerationLog.status.in_(("disagreed", "failed")),
            AIGenerationLog.request["question"].astext == Question.public_id,
        )  # fmt: skip
        return list(db.scalars(
            select(Question.id).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
            .where(*_usable(v.id, ["pyq", "bank"]), Question.solution.is_(None), Question.figures == [], ~Question.show_original, ~tried)
            .order_by(Question.year.desc().nulls_last(), func.md5(Question.public_id)).limit(limit)
        ))  # fmt: skip


def run(limit: int | None = None, say=print) -> Counter:
    if not qualify.is_trusted():
        raise ExplainError("The connected AI model has not passed its accuracy check, so its explanations are not saved. Run: python -m app.cli eval-ai")
    ids = waiting(limit)
    say(f"{len(ids)} questions to explain")
    n: Counter = Counter()
    lock, stop, bad, began = threading.Lock(), threading.Event(), 0, time.monotonic()
    reason = ""

    def one(qid: uuid.UUID) -> None:
        nonlocal bad, reason
        if stop.is_set():
            return
        with session_scope() as db:
            q = db.get(Question, qid)
            if q.solution:  # a student asked for it in the meantime
                return
            public_id = q.public_id
            try:
                r = tutor.explain(db, None, q)
                result = "saved" if r["agrees_with_key"] else "disagreed"
            except LLMUnavailable as e:
                stop.set()
                reason = str(e)
                return
            except tutor.Faulty:
                result = "faulty"
            except LLMBadOutput as e:
                result = "failed"
                db.rollback()
                db.add(AIGenerationLog(kind="explain", model=get_llm().model, status="failed", request={"question": public_id}, error=str(e)[:500]))
        with lock:
            n[result] += 1
            bad = bad + 1 if result == "failed" else 0
            if bad >= TROUBLE:
                stop.set()
                reason = f"The model gave {TROUBLE} unusable replies in a row"
            if result != "saved":
                say(f"  {public_id}: {WHY[result]}")
            if (done := sum(n.values())) % 25 == 0:
                say(f"[{time.monotonic() - began:5.0f}s] {done} of {len(ids)}")

    with ThreadPoolExecutor(max(1, get_settings().llm_max_concurrency)) as pool:
        list(pool.map(one, ids))
    say(f"Saved {n['saved']}. Not saved: {n['disagreed']} where the model disagreed with the key, {n['faulty']} with a mistake in the working, {n['failed']} unusable replies.")
    if reason:
        say(f"Stopped early: {reason}")
    say(f"Still without an explanation: {len(waiting())}. Run the command again to go on.")
    return n
