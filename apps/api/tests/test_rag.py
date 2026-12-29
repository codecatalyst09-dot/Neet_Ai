"""Retrieval, citations and the study assistant."""

import uuid
import pytest
from sqlalchemy import select

from app.core.db import session_scope
from app.models import Question, Subject
from app.rag.retriever import build_context, retrieve
from app.rag.store import Filters
from app.services.tutor import _tidy_citations, find_chapter

from .test_exam_api import begin, full_mock


@pytest.mark.parametrize("query,chapter", [
    ("Bohr model radius of hydrogen orbit", "atom"), ("Mendel dihybrid cross phenotypic ratio", "inheritance"),
    ("magnetic field at the centre of a circular current loop", "magnetic"), ("Aldol condensation of ethanal", "aldehydes"),
])  # fmt: skip
@pytest.mark.parametrize("mode", ["hybrid", "dense", "keyword"])
def test_retrieval_finds_the_right_chapter(index, db, query, chapter, mode):
    hits = retrieve(db, query, Filters(kind="question"), limit=5, mode=mode)
    assert any(chapter in h.citation["chapter"].lower() for h in hits), [h.citation["chapter"] for h in hits]


def test_filters_are_respected(index, db):
    f = Filters(kind="question", subject="physics", difficulty="hard", year_from=2024, syllabus="NEET_2026", verified=True)
    hits = retrieve(db, "current in a circuit with resistors", f, limit=10, rerank=False)
    physics = db.scalar(select(Subject.id).where(Subject.code == "physics"))
    assert len(hits) == 10
    for h in hits:
        assert h.entity.subject_id == physics and h.entity.difficulty == "hard" and h.entity.year >= 2024 and h.entity.verified
    skip = [h.id for h in hits[:3]]
    f.exclude_ids = skip
    assert not {h.id for h in retrieve(db, "current in a circuit with resistors", f, limit=10)} & set(skip)


def test_context_numbers_match_citations(index, db):
    context, cites = build_context(retrieve(db, "enzyme inhibition", Filters(), limit=5))
    assert [c["n"] for c in cites] == list(range(1, len(cites) + 1))
    for c in cites:
        assert f"[{c['n']}] {c['label']}" in context and c["document"] and c["page"]


def test_invented_citations_are_removed():
    text, cites = _tidy_citations("True [1]. Also [7], and [1, 9].", [{"n": 1}, {"n": 2}])
    assert text == "True [1]. Also , and [1]." and [c["used"] for c in cites] == [True, False]


def test_chapter_names_in_messages(index, db):
    for text, slug in {"give me 10 questions on electrostatics please": "electrostatics", "chemical thermodynamics quiz": "thermodynamics-c",
                       "thermodynamics quiz": "thermodynamics", "test me on genetics": "principles-of-inheritance-and-variation",
                       "Photosynthesis doubts": "photosynthesis-in-higher-plants", "what is SHM?": "oscillations"}.items():  # fmt: skip
        assert find_chapter(db, text).slug == slug, text
    for text in ("how do I get better at exams", "why is the acceleration g tan θ for a block on a smooth wedge?", "two blocks and a pulley"):
        assert find_chapter(db, text) is None, text
    for text, word in {"d block elements": "d- and f-", "why are f-block ions coloured": "d- and f-", "p-block trends": "p-Block", "P Block Elements": "p-Block"}.items():
        assert word in find_chapter(db, text).name, text


def test_assistant_cites_real_sources(student, llm, ai_writes):
    r = student.post("/api/ai/chat", json={"message": "Explain Newton's second law of motion"}).json()
    assert "[1]" in r["reply"] and "[99]" not in r["reply"] and r["model_available"]
    used = [c for c in r["citations"] if c["used"]]
    assert len(used) == 1 and used[0]["label"] and used[0]["document"]
    prompt = llm.calls[-1][1]
    assert used[0]["label"] in prompt
    thread = student.get(f"/api/ai/threads/{r['thread_id']}").json()
    assert [m["role"] for m in thread] == ["user", "assistant"] and thread[1]["citations"]
    assert student.get("/api/ai/threads").json()[0]["title"].startswith("Explain")


def test_assistant_without_a_model_returns_sources_and_says_so(student, ai_writes):
    r = student.post("/api/ai/chat", json={"message": "What is osmosis?"}).json()
    assert not r["model_available"] and "can't write an explanation" in r["reply"] and r["citations"]


def test_assistant_builds_tests(student, ai_writes):
    r = student.post("/api/ai/chat", json={"message": "Create a 10 question test on Laws of Motion"}).json()
    act = r["actions"][0]
    assert act["type"] == "open_test"
    t = student.get(f"/api/mock-tests/{act['test_id']}").json()
    assert t["status"] == "ready" and t["total_questions"] == 10
    r = student.post("/api/ai/chat", json={"message": "Generate a test from my weak chapters"}).json()
    assert "finished test" in r["reply"] and r["actions"][0]["type"] == "configure"


def test_no_help_during_an_open_test(student, llm, trusted):
    a = begin(student, full_mock(student)["id"])
    q = a["questions"][0]["id"]
    assert student.post("/api/ai/explain-question", json={"question_id": q}).status_code == 403
    assert student.post("/api/ai/chat", json={"message": "Explain this", "question_id": q}).status_code == 403
    student.post(f"/api/mock-tests/{a['test_id']}/submit")
    text = next(x for x in a["questions"] if not x["figures"] and not x["show_original"] and not any(o["figures"] for o in x["options"]))
    r = student.post("/api/ai/explain-question", json={"question_id": text["id"]}).json()
    assert r["agrees_with_key"] and "Working" in r["explanation"]
    assert student.post("/api/ai/explain-question", json={"question_id": text["id"]}).json()["cached"]


def test_a_disagreeing_explanation_is_not_shown_or_stored(student, llm):
    from app.agents import prompts as P

    with session_scope() as db:
        q = db.scalars(select(Question).where(Question.solution.is_(None), Question.figures == [], ~Question.show_original, Question.origin == "pyq",
                                              Question.year == 2022).limit(1)).unique().first()  # fmt: skip
    wrong = next(x for x in "ABCD" if x not in q.correct_answers)
    llm.structured = lambda *a, **k: P.Explanation(concept="c", steps="s", why_others_are_wrong="w", my_answer=wrong, agrees_with_key=False)
    r = student.post("/api/ai/explain-question", json={"question_id": str(q.id)}).json()
    assert r["explanation"] is None and not r["agrees_with_key"] and r["model_answer"] == wrong
    with session_scope() as db:
        assert db.get(Question, q.id).solution is None


def test_an_unchecked_models_explanation_is_not_saved_for_everyone(student, llm):
    with session_scope() as db:
        q = db.scalars(select(Question).where(Question.solution.is_(None), Question.figures == [], ~Question.show_original, Question.origin == "pyq",
                                              Question.year == 2023).limit(1)).unique().first()  # fmt: skip
    for _ in range(2):
        r = student.post("/api/ai/explain-question", json={"question_id": str(q.id)}).json()
        assert r["explanation"] and not r["cached"]
    with session_scope() as db:
        assert db.get(Question, q.id).solution is None


def test_threads_are_private(new_student, ai_writes):
    one, two = new_student(), new_student()
    r = one.post("/api/ai/chat", json={"message": "What is osmosis?"}).json()
    assert two.get(f"/api/ai/threads/{r['thread_id']}").status_code == 404
    two.delete(f"/api/ai/threads/{r['thread_id']}")
    assert one.get(f"/api/ai/threads/{r['thread_id']}").status_code == 200


def test_ai_only_explains_questions_and_stays_on_the_one_asked_about(student, new_student, llm):
    for text in ("Explain Newton's second law", "Create a 10 question test on Laws of Motion"):
        r = student.post("/api/ai/chat", json={"message": text})
        assert r.status_code == 409 and "only explains solutions" in r.json()["detail"]
    with session_scope() as db:
        q = db.scalars(select(Question).where(Question.figures == [], ~Question.show_original, Question.year == 2021).limit(1)).unique().first()
    one = student.post("/api/ai/chat", json={"message": "Create a test, then explain this", "question_id": str(q.id)}).json()
    assert not one["actions"] and q.stem in llm.calls[-1][1] and "Do not write new practice questions" in llm.calls[-1][1]
    student.post("/api/ai/chat", json={"message": "Why?", "thread_id": one["thread_id"]})
    assert q.stem in llm.calls[-1][1]
    assert new_student().post("/api/ai/chat", json={"message": "Why?", "thread_id": one["thread_id"]}).status_code == 409
    assert student.post("/api/ai/chat", json={"message": "Why?", "question_id": str(uuid.uuid4())}).status_code == 404
