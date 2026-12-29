"""A model must answer real past questions correctly before its own questions reach students without review."""

import itertools
import time

import pytest
from sqlalchemy import select

from app.agents import qualify
from app.agents import prompts as P
from app.agents.llm import LLMUnavailable
from app.core.db import session_scope
from app.models import Question

AI_TEST = {"kind": "subject", "source": "ai", "subjects": ["physics"], "count": 2}


@pytest.fixture(autouse=True)
def forget(database):
    yield
    qualify._save({"identity": "none", "status": "failed"})


def knows(llm, wrong_every=0):
    """Make the scripted solver answer past questions from the database, wrongly every n-th time."""
    with session_scope() as db:
        key = {}
        for q in db.scalars(select(Question).where(Question.origin == "pyq")).unique():
            text = f"{q.stem}\n" + "\n".join(f"({o.label}) {o.text}" for o in q.options)  # several questions share a stem
            key.setdefault(text, q.correct_answers[0] if q.correct_answers else "none")
    seen, turn = [], itertools.count(1)  # the check asks from several threads
    ask = llm.structured

    def structured(system, user, schema, **kw):
        if schema is not P.Solved:
            return ask(system, user, schema, **kw)
        seen.append(user)
        right = key[user]
        wrong = wrong_every and next(turn) % wrong_every == 0
        return P.Solved(reasoning="", answer="none" if wrong else right, arithmetic="", confidence=90)

    llm.structured = structured
    return seen


def test_an_accurate_model_passes_and_a_weak_one_does_not(llm):
    assert qualify.state()["status"] == "never" and not qualify.is_trusted()
    assert qualify.run(llm)["correct"] == 0  # the scripted solver knows no past questions
    assert not qualify.is_trusted()
    seen = knows(llm)
    r = qualify.run(llm, 30)
    assert (r["correct"], r["total"]) == (30, 30) and qualify.is_trusted()
    assert not any("correct answer" in u.lower() and "key" in u.lower() for u in seen)
    llm.solver_model = "another-model"  # a pass belongs to the model that earned it
    assert not qualify.is_trusted() and qualify.state()["status"] == "never"


def test_the_sample_covers_every_subject_and_needs_no_picture(llm):
    items = qualify.sample(30)
    assert len(items) == 30
    with session_scope() as db:
        qs = {q.stem: q for q in db.scalars(select(Question)).unique() if not q.figures and not q.show_original}
        subjects = [qs[text.rsplit("\n(A) ", 1)[0]].subject_id for text, _ in items]
    assert sorted(subjects.count(s) for s in set(subjects)) == [10, 10, 10]


def test_below_the_threshold_is_not_enough(llm):
    knows(llm, wrong_every=4)
    qualify.run(llm, 30)
    s = qualify.state()
    assert s["correct"] == 23 and s["accuracy"] < s["required"] and not s["passed"]


def test_students_cannot_get_unreviewed_questions_from_an_unchecked_model(student, admin, llm, ai_writes):
    assert student.get("/api/ai/status").json() == {"model_available": True, "trusted": False}
    r = student.post("/api/mock-tests/generate", json=AI_TEST)
    assert r.status_code == 409 and "accuracy check" in r.json()["detail"]
    assert student.post("/api/admin/settings/model/check").status_code == 403
    knows(llm)
    assert admin.post("/api/admin/settings/model/check").status_code == 202
    for _ in range(80):
        c = admin.get("/api/admin/settings/model").json()["check"]
        if c["status"] == "done":
            break
        time.sleep(0.1)
    assert c["passed"] and c["accuracy"] == 1
    assert student.get("/api/ai/status").json()["trusted"]
    assert student.post("/api/mock-tests/generate", json=AI_TEST).status_code == 201


def test_an_outage_during_the_check_is_a_failure_not_a_pass(llm):
    def down(*a, **k):
        raise LLMUnavailable("The AI provider did not respond")

    llm.structured = down
    assert qualify.run(llm)["status"] == "failed"
    s = qualify.state()
    assert not s["passed"] and "did not respond" in s["error"]
