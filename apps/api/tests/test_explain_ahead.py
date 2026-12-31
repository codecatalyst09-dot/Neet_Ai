"""Explanations written before students ask."""


import pytest
from sqlalchemy import select

from app.agents import prompts as P
from app.agents.llm import LLMBadOutput, LLMUnavailable
from app.core.config import get_settings
from app.core.db import session_scope
from app.models import AIGenerationLog, Question
from app.services import explain_ahead


def quiet(*_):
    pass


def get(qid) -> Question:
    with session_scope() as db:
        return db.get(Question, qid)


def answering(agree: bool, llm):
    def structured(system, user, schema, **_):
        key = user.split("Answer key: ")[1][0]
        letter = key if agree else next(x for x in "ABCD" if x != key)
        return P.Explanation(concept="c", steps="s", why_others_are_wrong="w", my_answer=letter, agrees_with_key=agree)

    llm.structured = structured


@pytest.fixture
def one_at_a_time(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_max_concurrency", 1)


def test_explanations_are_saved_ahead_and_opening_one_asks_the_model_nothing(student, llm, trusted):
    ids = explain_ahead.waiting(3)
    left = len(explain_ahead.waiting())
    assert explain_ahead.run(3, quiet)["saved"] == 3
    assert all(get(i).solution and get(i).solution_source == llm.model for i in ids)
    assert len(explain_ahead.waiting()) == left - 3 and not set(ids) & set(explain_ahead.waiting())
    asked = len(llm.calls)
    r = student.post("/api/ai/explain-question", json={"question_id": str(ids[0])}).json()
    assert r["cached"] and "Working" in r["explanation"] and len(llm.calls) == asked


def test_only_usable_questions_without_a_picture_are_explained(llm):
    with session_scope() as db:
        qs = db.scalars(select(Question).where(Question.id.in_(explain_ahead.waiting()))).unique().all()
    assert len(qs) > 500
    assert all(q.verified and q.status == "approved" and q.duplicate_of is None and q.deleted_at is None for q in qs)
    assert not any(q.figures or q.show_original or q.solution or q.origin == "ai" for q in qs)


def test_nothing_is_spent_on_a_model_that_has_not_passed_its_check(llm):
    with pytest.raises(explain_ahead.ExplainError):
        explain_ahead.run(2, quiet)
    assert not llm.calls


def test_a_disagreement_is_reported_not_saved_and_not_asked_again(llm, trusted):
    answering(False, llm)
    [qid], said = explain_ahead.waiting(1), []
    assert explain_ahead.run(1, said.append)["disagreed"] == 1
    assert get(qid).solution is None and qid not in explain_ahead.waiting()
    assert any(get(qid).public_id in s and "Check this question" in s for s in said)


WRONG = [P.Problem(quote="all have 12 electrons", why="Al has 13")]


def test_a_mistake_in_the_working_is_corrected_before_saving(llm, trusted):
    [qid] = explain_ahead.waiting(1)
    llm.problems = [WRONG]
    assert explain_ahead.run(1, quiet)["saved"] == 1 and get(qid).solution
    assert [c[0] for c in llm.calls] == ["Explanation", "Check", "Explanation", "Check"]
    assert "all have 12 electrons: Al has 13" in llm.calls[2][1]


def test_an_explanation_that_stays_wrong_is_neither_saved_nor_shown(student, llm, trusted):
    [qid], said = explain_ahead.waiting(1), []
    llm.problems = [WRONG, WRONG]
    assert explain_ahead.run(1, said.append)["faulty"] == 1
    assert get(qid).solution is None and qid not in explain_ahead.waiting() and any("found a mistake" in s for s in said)
    llm.problems = [WRONG, WRONG]
    r = student.post("/api/ai/explain-question", json={"question_id": str(qid)})
    assert r.status_code == 422 and "second check" in r.json()["detail"] and get(qid).solution is None


def test_it_stops_at_the_daily_limit_and_goes_on_later(llm, trusted, one_at_a_time):
    ids, real, n = explain_ahead.waiting(4), llm.structured, []

    def limited(*a, **k):
        n.append(1)
        if len(n) > 4:  # two questions, each written and checked
            raise LLMUnavailable("The AI provider's rate limit or quota was reached. Try again in about 5 hours.")
        return real(*a, **k)

    llm.structured, said = limited, []
    assert explain_ahead.run(4, said.append)["saved"] == 2 and len(n) == 5
    assert any("Stopped early" in s and "5 hours" in s for s in said)
    assert explain_ahead.waiting(2) == ids[2:]


def test_it_stops_when_the_model_only_returns_rubbish(llm, trusted, one_at_a_time):
    def broken(*a, **k):
        n.append(1)
        raise LLMBadOutput("not JSON")

    llm.structured, n = broken, []
    assert explain_ahead.run(20, quiet)["failed"] == explain_ahead.TROUBLE == len(n)
    with session_scope() as db:
        assert db.scalar(select(AIGenerationLog).where(AIGenerationLog.kind == "explain", AIGenerationLog.status == "failed", AIGenerationLog.error == "not JSON").limit(1))


def test_a_corrected_answer_or_wording_drops_the_ai_explanation_but_not_a_persons(admin, llm, trusted):
    a, b, c = explain_ahead.waiting(3)
    explain_ahead.run(3, quiet)
    other = next([x] for x in "ABCD" if x not in get(a).correct_answers)
    old = get(a).correct_answers
    assert admin.patch(f"/api/admin/questions/{a}", json={"correct_answers": other}).status_code == 200
    assert get(a).solution is None and get(a).solution_source is None
    assert admin.patch(f"/api/admin/questions/{b}", json={"stem": get(b).stem + " (approximately)"}).status_code == 200
    assert get(b).solution is None
    assert admin.patch(f"/api/admin/questions/{c}", json={"difficulty": "hard"}).status_code == 200
    assert get(c).solution
    admin.patch(f"/api/admin/questions/{a}", json={"solution": "By a teacher."})
    admin.patch(f"/api/admin/questions/{a}", json={"correct_answers": old})
    assert get(a).solution == "By a teacher." and get(a).solution_source == "admin"


def test_a_question_corrected_while_the_model_was_writing_is_not_given_the_old_explanation(admin, llm, trusted):
    [qid], real = explain_ahead.waiting(1), llm.structured

    def slow(*a, **k):
        r = real(*a, **k)
        if a[2] is P.Check:
            return r
        assert admin.patch(f"/api/admin/questions/{qid}", json={"stem": get(qid).stem + " Take g = 10."}).status_code == 200
        return r

    llm.structured = slow
    explain_ahead.run(1, quiet)
    assert get(qid).solution is None


@pytest.mark.parametrize(("options", "kept"), [
    (["A-III, B-I, C-IV, D-II", "A-I, B-II, C-III, D-IV"], False), (["A and B only", "B, C and D only"], False),
    (["$2A,10Am^{2}$", "$2.5A,20Am^{2}$"], False), (["10 million", "5 million"], False), (["24.84", "14.34"], False),
    (["Statement I is correct but Statement II is incorrect", "Both Statement I and Statement II are correct"], False),
    (["RNA polymerase II", "DNA polymerase"], True), (["Gene i is constitutively expressed", "Lactose activates repressor"], True),
])  # fmt: skip
def test_only_options_that_say_something_are_discussed_one_by_one(options, kept):
    from app.services.tutor import _layout

    e = P.Explanation(concept="c", steps="s", why_others_are_wrong="(A) pairs A with 24 weeks", my_answer="A", agrees_with_key=True)
    assert ("Other options" in _layout(e, options)) is kept
