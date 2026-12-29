"""May this model's work be trusted: explanations saved for everyone and, if allowed at all, questions used unreviewed?
Measured on past questions with known answers.

A weak model that writes, solves and grades its own questions agrees with itself even when it is wrong, so its own
opinion proves nothing. The model that checks answers must first answer real past questions correctly.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import session_scope
from app.models import AppSetting, Question, Subject
from app.models.base import utcnow

from . import prompts as P
from .llm import LLMBadOutput, LLMUnavailable, get_llm, is_configured, model_config

log = logging.getLogger("qualify")
KEY = "llm_check"


def _identity(llm) -> str:
    return f"{model_config()['base_url'].rstrip('/')}|{llm.solver_model}"


def sample(n: int) -> list[tuple[str, str]]:
    """Text-only past questions with one confirmed answer, spread over the subjects."""
    out = []
    with session_scope() as db:
        subjects = db.scalars(select(Subject.id).order_by(Subject.id)).all()
        for i, sid in enumerate(subjects):
            want = n // len(subjects) + (i < n % len(subjects))
            rows = db.scalars(
                select(Question).where(
                    Question.origin == "pyq", Question.status == "approved", Question.deleted_at.is_(None), Question.verified, Question.scoring == "normal",
                    ~Question.show_original, Question.figures == [], Question.duplicate_of.is_(None), Question.subject_id == sid,
                ).order_by(func.random()).limit(want)
            ).unique()  # fmt: skip
            out += [(f"{q.stem}\n" + "\n".join(f"({o.label}) {o.text}" for o in q.options), q.correct_answers[0]) for q in rows]
    return out


def _save(value: dict) -> dict:
    with session_scope() as db:
        row = db.get(AppSetting, KEY) or AppSetting(key=KEY, value={})
        row.value = value | {"at": utcnow().isoformat()}
        db.add(row)
        return row.value


def run(llm=None, n: int | None = None) -> dict:
    s = get_settings()
    llm = llm or get_llm()
    base = {"identity": _identity(llm), "model": llm.solver_model}
    _save(base | {"status": "running"})
    try:
        items = sample(n or s.solver_check_size)

        def one(item):
            try:
                return llm.structured(P.SOLVE, item[0], P.Solved, temperature=0.0, solver=True).answer == item[1]
            except LLMBadOutput:
                return False

        with ThreadPoolExecutor(max(1, s.llm_max_concurrency)) as pool:
            right = sum(pool.map(one, items))
        if not items:
            return _save(base | {"status": "failed", "error": "There are no confirmed past questions to test the model with."})
        return _save(base | {"status": "done", "correct": right, "total": len(items)})
    except LLMUnavailable as e:
        return _save(base | {"status": "failed", "error": str(e)})
    except Exception:
        log.exception("model check failed")
        return _save(base | {"status": "failed", "error": "The check stopped because of an internal error."})


def state() -> dict:
    """The last measurement for the model that is connected now. Changing the model makes it 'never'."""
    need = get_settings().min_solver_accuracy
    out = {"status": "never", "required": need, "passed": False}
    if not is_configured():
        return out
    with session_scope() as db:
        row = db.get(AppSetting, KEY)
        v = dict(row.value) if row else {}
    if v.pop("identity", None) != _identity(get_llm()):
        return out
    if v["status"] == "done":
        v["accuracy"] = v["correct"] / v["total"]
        out["passed"] = v["accuracy"] >= need
    return out | v


def is_trusted() -> bool:
    return state()["passed"]
