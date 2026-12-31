"""The LangGraph workflow with a scripted model: what it accepts, what it refuses, and that it stops."""

import itertools
import time

import pytest
from sqlalchemy import func, select

from app.agents.graph import GenerationFailed, run_workflow
from app.agents.llm import LLMUnavailable
from app.core.db import session_scope
from app.models import AIGenerationLog, Chapter, Question, QuestionEligibility
from app.services.generation import generate_batch
from app.services.tutor import active_version

pytestmark = pytest.mark.usefixtures("database", "ai_writes")


def setup(slug="laws-of-motion"):
    with session_scope() as db:
        return active_version(db).id, db.scalar(select(Chapter.id).where(Chapter.slug == slug))


def config(chapter, count=6, **kw):
    return {"kind": "chapter", "source": "ai", "count": count, "chapter_ids": [chapter]} | kw


def load(ids):
    with session_scope() as db:
        return db.scalars(select(Question).where(Question.id.in_(ids))).unique().all()


def last_log():
    with session_scope() as db:
        return db.scalars(select(AIGenerationLog).where(AIGenerationLog.kind != "chat").order_by(AIGenerationLog.created_at.desc()).limit(1)).first()


def test_accepted_questions_are_complete_traceable_and_pending(llm):
    v, ch = setup()
    out, comp = run_workflow(config(ch), v, None, llm=llm, seed=1)
    assert comp["ai"] == 6 and comp["pyq"] == 0
    for q in load([i for i, _ in out]):
        assert q.origin == "ai" and q.status == "pending" and not q.verified and q.chapter_id == ch
        assert len(q.options) == 4 and len(q.correct_answers) == 1 and q.solution and q.topic_id
        assert q.quality["checks"]["solver"] == "agreed" and q.quality["checks"]["arithmetic"] == "ok" and q.quality["scorecard"]["overall"] == 5
        assert {s.relation for s in q.sources} == {"style_reference"}  # no NCERT book is loaded, so none is claimed
        assert q.generation_log_id
    log = last_log()
    assert log.status == "succeeded" and log.tokens_in > 0 and log.model == "scripted-author"
    names = [t["node"] for t in log.trace if "node" in t]
    assert names == ["request_analyzer", "syllabus_validator", "blueprint_generator", "pyq_selector", "rag_retriever", "question_generator",
                     "answer_solver", "quality_evaluator", "duplicate_detector", "compliance_checker", "assembler"]  # fmt: skip


def test_the_solver_never_sees_the_authors_answer(llm):
    v, ch = setup()
    run_workflow(config(ch, 3), v, None, llm=llm, seed=1)
    solves = [u for name, u in llm.calls if name == "Solved"]
    assert solves and all("ntended" not in u and "answer" not in u.lower() for u in solves)


@pytest.mark.parametrize("gate", ["structure", "asks nothing", "answer", "favourite letter", "arithmetic", "quality", "duplicate", "waiting"])
def test_each_gate_rejects_and_the_question_is_rewritten(llm, gate):
    """Draft 0 is bad in one way. It must be rejected at the right gate and replaced."""
    v, ch = setup()
    if gate == "structure":
        llm.draft_filter = lambda i, d: d.model_copy(update={"options": d.options.model_copy(update={"D": d.options.A})}) if i == 0 else d
    elif gate == "asks nothing":
        llm.draft_filter = lambda i, d: d.model_copy(update={"stem": "The rate law of a first order reaction is given by the rate constant."}) if i == 0 else d
    elif gate == "favourite letter":  # right the first time, by luck: calls 0 and 1 show the normal order, 2 and 3 the moved one
        llm.solver_filter = lambda i, s: s.model_copy(update={"answer": "BCDA"["ABCD".index(s.answer)]}) if i == 2 else s
    elif gate == "answer":
        llm.solver_filter = lambda i, s: s.model_copy(update={"answer": "multiple"}) if i == 0 else s
    elif gate == "arithmetic":
        llm.draft_filter = lambda i, d: d.model_copy(update={"arithmetic": "1+1"}) if i == 0 else d
    elif gate == "quality":
        llm.score_filter = lambda i, s: s.model_copy(update={"unambiguous": 2, "problems": ["two readings"]}) if i == 0 else s
    else:  # a copy of a previous-year question, or of an AI question nobody has reviewed yet
        origin = "pyq" if gate == "duplicate" else "ai"
        if origin == "ai":
            run_workflow(config(ch, 1), v, None, llm=llm, seed=3)
            llm.n, llm.calls = itertools.count(), []
        with session_scope() as db:
            real = db.scalars(select(Question).where(
                Question.chapter_id == ch, Question.origin == origin, Question.correct_answers != [], Question.figures == [], ~Question.show_original,
                Question.question_type == "numerical", Question.deleted_at.is_(None), Question.duplicate_of.is_(None)).order_by(Question.created_at.desc(), Question.public_id).limit(1)).unique().first()  # fmt: skip
            opts = {o.label: o.text for o in real.options}
            stem, key = real.stem, real.correct_answers[0]
        llm.answers[stem] = opts[key]

        def copy(i, d):
            return d.model_copy(update={"stem": stem, "options": type(d.options)(**opts), "correct_option": key, "arithmetic": ""}) if i == 0 else d

        llm.draft_filter = copy
    out, comp = run_workflow(config(ch, 2), v, None, llm=llm, seed=1)
    assert comp["ai"] == 2 and comp["rejected_drafts"] == 1 and comp["rounds"] == 2
    r = last_log().trace[-1]["rejections"][0]
    assert r["gate"] == {"arithmetic": "answer", "waiting": "duplicate", "asks nothing": "structure", "favourite letter": "answer"}.get(gate, gate) and r["reason"]
    last = [u for name, u in llm.calls if name == "DraftBatch"][-1]
    assert r["reason"][:60] in last  # the author is told what was wrong


def test_out_of_syllabus_drafts_are_refused(llm):
    from app.models import SyllabusExclusion

    with session_scope() as db:
        rule = db.scalars(select(SyllabusExclusion).where(SyllabusExclusion.is_enabled)).first()
        ch, term, v = rule.chapter_ids[0], rule.absent_terms[0], active_version(db).id
    llm.draft_filter = lambda i, d: d.model_copy(update={"solution": d.solution + f" This uses {term}."})
    with pytest.raises(GenerationFailed, match="syllabus"):
        run_workflow(config(ch, 1, fill_with_pyq=False), v, None, llm=llm, seed=1)


def test_retries_are_bounded_and_nothing_unchecked_is_used(llm):
    v, ch = setup()
    llm.solver_filter = lambda i, s: s.model_copy(update={"answer": "none"})
    before = _count_ai()
    with pytest.raises(GenerationFailed, match="did not pass the checks after 4 rounds"):
        run_workflow(config(ch, 2, fill_with_pyq=False), v, None, llm=llm, seed=1)
    assert _count_ai() == before and last_log().status == "failed"
    out, comp = run_workflow(config(ch, 2, collection="past"), v, None, llm=llm, seed=1)  # labelled previous-year questions instead
    assert comp == comp | {"ai": 0, "pyq": 2, "ai_shortfall_filled_with_pyq": 2}
    assert {q.origin for q in load([i for i, _ in out])} == {"pyq"}


def _count_ai():
    with session_scope() as db:
        return db.scalar(select(func.count()).select_from(Question).where(Question.origin == "ai"))


def test_review_batches_keep_the_good_questions(llm):
    v, ch = setup()
    llm.score_filter = lambda i, s: s if i == 0 else s.model_copy(update={"scientific_correctness": 1})
    ids = generate_batch(v, None, {"chapter_id": ch, "count": 3, "difficulty": "hard"}, llm=llm)
    assert len(ids) == 1 and load(ids)[0].difficulty == "hard"


def test_mixed_test_through_the_api(student, llm, trusted):
    r = student.post("/api/mock-tests/generate", json={"kind": "custom", "source": "mixed", "subjects": ["physics"], "count": 10, "ai_share": 0.4})
    assert r.status_code == 201, r.text
    t = r.json()
    for _ in range(120):
        t = student.get(f"/api/mock-tests/{t['id']}").json()
        if t["status"] != "generating":
            break
        time.sleep(0.25)
    assert t["status"] == "ready", t
    assert t["composition"]["ai"] == 4 and t["composition"]["pyq"] + t["composition"]["bank"] == 6  # both collections, picked at random
    a = student.post(f"/api/mock-tests/{t['id']}/start").json()
    qs = student.get(f"/api/attempts/{a['attempt_id']}").json()["questions"]
    assert sum(q["origin"] == "ai" for q in qs) == 4


def test_ai_questions_reach_the_bank_only_after_approval(admin, student, llm):
    v, ch = setup()
    out, _ = run_workflow(config(ch, 1), v, None, llm=llm, seed=5)
    qid = out[0][0]
    row = lambda: next(c for c in student.get("/api/chapters").json() if c["id"] == ch)
    before = row()["ai_count"]
    pending = admin.get("/api/admin/questions", params={"origin": "ai", "status": "pending", "size": 100}).json()["items"]
    assert str(qid) in {q["id"] for q in pending}
    assert admin.patch(f"/api/admin/questions/{qid}", json={"status": "approved"}).json()["verified"]
    assert row()["ai_count"] == before + 1
    from app.rag.store import Filters, get_store

    with session_scope() as db:
        q = db.get(Question, qid)
        assert db.get(QuestionEligibility, (qid, v)).eligible
        from app.rag.embeddings import get_embedder
        from app.rag.index import question_text

        assert get_store(db).dense(get_embedder().query(question_text(q)), Filters(origin="ai"), 3)[0].id == qid


def test_a_model_outage_is_reported_not_hidden(student, llm, trusted):
    def down(*a, **k):
        raise LLMUnavailable("The AI provider did not respond (APITimeoutError)")

    llm.structured = down
    t = student.post("/api/mock-tests/generate", json={"kind": "subject", "source": "ai", "subjects": ["physics"], "count": 3}).json()
    for _ in range(60):
        t = student.get(f"/api/mock-tests/{t['id']}").json()
        if t["status"] != "generating":
            break
        time.sleep(0.1)
    assert t["status"] == "failed" and "did not respond" in t["error"]
    assert student.post(f"/api/mock-tests/{t['id']}/start").status_code == 409


def test_unknown_topics_are_refused(llm):
    v, ch = setup()
    with pytest.raises(GenerationFailed, match="Not in this syllabus"):
        run_workflow(config(ch, 1, topic_ids=[999999]), v, None, llm=llm)
