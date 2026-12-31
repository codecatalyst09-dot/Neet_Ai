"""Acceptance criteria for the exam engine, checked through the public API."""

import json
import re
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import select, update

from app.core.db import session_scope
from app.models import (
    MockTestQuestion,
    Question,
    QuestionEligibility,
    StudentResponse,
    SyllabusVersion,
    TestAttempt,
)
from app.models.base import utcnow

from .conftest import full_mock


def begin(client, test_id) -> dict:
    a = client.post(f"/api/mock-tests/{test_id}/start").json()
    return client.get(f"/api/attempts/{a['attempt_id']}").json()


def keys(test_id) -> dict[str, list[str]]:
    with session_scope() as db:
        rows = db.scalars(select(MockTestQuestion).where(MockTestQuestion.mock_test_id == uuid.UUID(test_id))).unique()
        return {str(m.question_id): m.question.correct_answers for m in rows}


def say(client, attempt, qid, letter, **kw):
    r = client.post(f"/api/attempts/{attempt}/answer", json={"question_id": qid, "selected": letter} | kw)
    assert r.status_code == 200, r.text
    return r.json()


def expire(attempt_id, minutes=1):
    with session_scope() as db:
        a = db.get(TestAttempt, uuid.UUID(attempt_id))
        a.deadline_at = utcnow() - timedelta(minutes=minutes)


def test_full_mock_meets_the_2026_pattern(student, db):
    t = full_mock(student)
    assert (t["status"], t["total_questions"], t["max_score"], t["duration_minutes"]) == ("ready", 180, 720, 180)
    a = begin(student, t["id"])
    qs = a["questions"]
    assert len(qs) == 180 == len({q["id"] for q in qs})
    assert Counter(q["section"] for q in qs) == {"physics": 45, "chemistry": 45, "biology": 90}
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    ids = [uuid.UUID(q["id"]) for q in qs]
    rows = db.scalars(select(Question).where(Question.id.in_(ids))).unique().all()
    eligible = set(db.scalars(select(QuestionEligibility.question_id).where(
        QuestionEligibility.version_id == v.id, QuestionEligibility.eligible, QuestionEligibility.question_id.in_(ids))))  # fmt: skip
    assert eligible == set(ids)
    for q in rows:
        assert [o.label for o in q.options] == list("ABCD")
        assert len(q.correct_answers) == 1 and q.correct_answers[0] in "ABCD" and q.verified and q.status == "approved" and q.duplicate_of is None


def test_exam_payload_never_reveals_answers(student):
    a = begin(student, full_mock(student)["id"])
    allowed = {"id", "stem", "options", "figures", "type", "origin", "position", "section", "chapter", "topic", "reference"}
    assert all(set(q) == allowed for q in a["questions"])
    text = json.dumps(a).lower()
    assert not re.search(r'"(correct_answers?|solution\w*|answer_source)"\s*:', text) and "pyqbox.com" not in text


def test_answers_are_saved_and_survive_a_reload(student):
    a = begin(student, full_mock(student)["id"])
    q1, q2 = a["questions"][0]["id"], a["questions"][1]["id"]
    say(student, a["id"], q1, "A")
    say(student, a["id"], q1, "C", marked_for_review=True)
    say(student, a["id"], q2, "B")
    say(student, a["id"], q2, None)  # cleared
    again = begin(student, a["test_id"])
    assert again["id"] == a["id"]  # resumed, not restarted
    assert again["deadline_at"] == a["deadline_at"]
    assert again["responses"][q1]["selected"] == "C" and again["responses"][q1]["marked_for_review"]
    assert again["responses"][q2]["selected"] is None


def test_scoring_and_analytics_are_exact(student):
    t = full_mock(student)
    a = begin(student, t["id"])
    key = keys(t["id"])
    physics = [q for q in a["questions"] if q["section"] == "physics"]
    biology = [q for q in a["questions"] if q["section"] == "biology"]
    for q in physics[:10]:
        say(student, a["id"], q["id"], key[q["id"]][0])
    for q in biology[:5]:
        say(student, a["id"], q["id"], next(x for x in "ABCD" if x not in key[q["id"]]))
    with session_scope() as db:  # 90 seconds on each of the 15 answered questions
        db.execute(update(StudentResponse).where(StudentResponse.attempt_id == a["id"]).values(time_spent_seconds=90))
    r = student.post(f"/api/mock-tests/{t['id']}/submit").json()
    assert (r["score"], r["max_score"], r["correct"], r["incorrect"], r["unanswered"]) == (35, 720, 10, 5, 165)
    assert r["accuracy"] == 66.7 and r["status"] == "submitted"
    s = r["breakdown"]["subject"]
    assert (s["physics"]["score"], s["physics"]["accuracy"], s["biology"]["score"], s["biology"]["accuracy"]) == (40, 100.0, -5, 0.0)
    assert s["chemistry"]["accuracy"] is None  # nothing attempted: no invented zero
    for group in ("subject", "chapter", "difficulty", "type", "section"):
        g = r["breakdown"][group].values()
        assert sum(x["total"] for x in g) == 180 and sum(x["score"] for x in g) == 35, group
    full = student.get(f"/api/attempts/{a['id']}/analysis").json()
    assert len(full["questions"]) == 180 and all(q["correct_answers"] and q["source"]["label"] for q in full["questions"])
    assert sum(q["marks"] for q in full["questions"]) == 35 and full["recommendations"]
    d = student.get("/api/analytics/dashboard").json()
    assert (d["tests_attempted"], d["accuracy"], d["questions_answered"], d["best_full_mock_score"]) == (1, 66.7, 15, 35)
    # the 165 questions never reached must not make the pace look faster than it was
    assert (d["average_seconds_per_question"], s["physics"]["avg_seconds"], s["chemistry"]["avg_seconds"]) == (90, 90, None)
    practised = len({q["chapter_id"] for q in full["questions"] if q["selected"]})
    assert d["progress"]["chapters_practised"] == practised < len(d["chapters"])
    assert {x["subject"]: x["accuracy"] for x in d["subjects"]} == {"physics": 100.0, "chemistry": None, "biology": 0.0}


def test_submitting_twice_is_harmless(student):
    t = full_mock(student)
    begin(student, t["id"])
    first = student.post(f"/api/mock-tests/{t['id']}/submit").json()
    assert student.post(f"/api/mock-tests/{t['id']}/submit").json() == first
    assert student.get("/api/analytics/dashboard").json()["tests_attempted"] == 1


def test_simultaneous_starts_and_submits_make_one_attempt(student):
    t = full_mock(student)
    with ThreadPoolExecutor(6) as pool:
        ids = list(pool.map(lambda _: student.post(f"/api/mock-tests/{t['id']}/start").json()["attempt_id"], range(6)))
    assert len(set(ids)) == 1
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: student.post(f"/api/mock-tests/{t['id']}/submit").status_code, range(6)))
    assert codes == [200] * 6
    assert student.get("/api/analytics/dashboard").json()["tests_attempted"] == 1


def test_time_is_enforced_by_the_server(student):
    t = full_mock(student)
    a = begin(student, t["id"])
    q = a["questions"][0]["id"]
    say(student, a["id"], q, keys(t["id"])[q][0])
    expire(a["id"])
    late = student.post(f"/api/attempts/{a['id']}/answer", json={"question_id": a["questions"][1]["id"], "selected": "A"})
    assert late.status_code == 410
    r = student.get(f"/api/attempts/{a['id']}/result").json()
    assert r["status"] == "auto_submitted" and r["score"] == 4  # the saved answer counts, the late one does not


def test_an_abandoned_test_is_submitted_when_time_runs_out(student):
    a = begin(student, full_mock(student)["id"])
    expire(a["id"])
    listed = student.get("/api/mock-tests").json()["items"][0]["attempts"][0]
    assert listed["status"] == "auto_submitted" and listed["score"] == 0


def test_the_third_warning_submits_the_test(new_student):
    student, other = new_student(), new_student()
    t = full_mock(student)
    a = begin(student, t["id"])
    q = a["questions"][0]["id"]
    say(student, a["id"], q, keys(t["id"])[q][0])
    url = f"/api/attempts/{a['id']}/warnings"
    assert (a["warnings"], a["max_warnings"]) == (0, 3)
    assert other.post(url, json={"count": 3}).status_code == 404  # nobody can end another student's test
    assert student.post(url, json={"count": 0}).status_code == 422
    assert student.post(url, json={"count": 2}).json() == {"warnings": 2, "status": "in_progress"}
    assert student.post(url, json={"count": 1}).json()["warnings"] == 2  # sent again, or late: never counts down or twice
    assert student.get(f"/api/attempts/{a['id']}").json()["warnings"] == 2  # a reload does not clear them
    assert student.post(url, json={"count": 3}).json() == {"warnings": 3, "status": "auto_submitted"}
    r = student.get(f"/api/attempts/{a['id']}/result").json()
    assert (r["status"], r["stopped_by_warnings"], r["score"]) == ("auto_submitted", True, 4)  # the saved answer counts
    assert student.post(f"/api/attempts/{a['id']}/answer", json={"question_id": q, "selected": "A"}).status_code == 409
    assert student.post(url, json={"count": 3}).status_code == 200  # harmless afterwards
    again = begin(student, t["id"])
    assert again["id"] != a["id"] and again["warnings"] == 0  # a new attempt starts clean
    done = student.post(f"/api/mock-tests/{t['id']}/submit").json()
    assert (done["status"], done["stopped_by_warnings"]) == ("submitted", False)


def test_reported_time_cannot_exceed_real_time(student):
    t = full_mock(student)
    a = begin(student, t["id"])
    say(student, a["id"], a["questions"][0]["id"], "A", time_spent_seconds=9000)
    r = student.post(f"/api/mock-tests/{t['id']}/submit").json()
    assert sum(x["seconds"] for x in r["breakdown"]["subject"].values()) < 60


def test_students_cannot_reach_each_others_tests(new_student):
    one, two = new_student(), new_student()
    t = full_mock(one)
    a = begin(one, t["id"])
    for r in (two.get(f"/api/mock-tests/{t['id']}"), two.post(f"/api/mock-tests/{t['id']}/start"), two.get(f"/api/attempts/{a['id']}"),
              two.get(f"/api/attempts/{a['id']}/result"), two.delete(f"/api/mock-tests/{t['id']}"),
              two.post(f"/api/attempts/{a['id']}/answer", json={"question_id": a["questions"][0]["id"], "selected": "A"})):  # fmt: skip
        assert r.status_code == 404


def test_answer_validation(student):
    a = begin(student, full_mock(student)["id"])
    url = f"/api/attempts/{a['id']}/answer"
    assert student.post(url, json={"question_id": a["questions"][0]["id"], "selected": "E"}).status_code == 422
    assert student.post(url, json={"question_id": str(uuid.uuid4()), "selected": "A"}).status_code == 404
    assert student.get(f"/api/attempts/{a['id']}/result").status_code == 409  # not finished yet


def test_other_kinds_of_test(student):
    chapters = student.get("/api/chapters", params={"subject": "physics"}).json()
    ch = max(chapters, key=lambda c: c["pyq_count"])
    t = student.post("/api/mock-tests/generate", json={"kind": "chapter", "chapter_ids": [ch["id"]], "count": 12}).json()
    a = begin(student, t["id"])
    assert len(a["questions"]) == 12 and t["duration_minutes"] == 12
    with session_scope() as db:
        ids = [uuid.UUID(q["id"]) for q in a["questions"]]
        assert set(db.scalars(select(Question.chapter_id).where(Question.id.in_(ids)))) == {ch["id"]}
    topic = max(student.get("/api/topics", params={"chapter_id": ch["id"]}).json(), key=lambda x: x["question_count"])
    t = student.post("/api/mock-tests/generate", json={"kind": "topic", "topic_ids": [topic["id"]], "chapter_ids": [ch["id"]], "count": 2}).json()
    assert t["total_questions"] == 2
    t = student.post("/api/mock-tests/generate", json={"kind": "subject", "subjects": ["chemistry"], "count": 30, "duration_minutes": 25}).json()
    assert t["total_questions"] == 30 and t["duration_minutes"] == 25 and t["composition"]["by_subject"] == {"chemistry": 30}
    t = student.post("/api/mock-tests/generate", json={
        "kind": "custom", "subjects": ["physics", "biology"], "count": 20, "difficulty_mix": {"easy": 100, "medium": 0, "hard": 0}}).json()  # fmt: skip
    assert t["composition"]["by_difficulty"] == {"easy": 20}


def test_paper_practice_uses_that_paper_only(student):
    p = next(x for x in student.get("/api/papers").json() if x["year"] == 2025)
    t = student.post("/api/mock-tests/generate", json={"kind": "pyq", "paper": {k: p[k] for k in ("exam", "year", "paper_code")}}).json()
    assert t["title"] == "NEET 2025" and t["total_questions"] == p["eligible"]
    begin(student, t["id"])
    missing = student.post("/api/mock-tests/generate", json={"kind": "pyq", "paper": {"exam": "NEET", "year": 1999, "paper_code": "main"}})
    assert missing.status_code == 404


def test_adaptive_test_leans_on_weak_chapters(student):
    refused = student.post("/api/mock-tests/generate", json={"kind": "adaptive", "count": 30})
    assert refused.status_code == 422 and "at least one test" in refused.json()["detail"]
    t = full_mock(student)
    a, key = begin(student, t["id"]), keys(t["id"])
    for q in a["questions"][:90]:  # physics all wrong, chemistry all right
        right = key[q["id"]][0]
        say(student, a["id"], q["id"], right if q["section"] == "chemistry" else next(x for x in "ABCD" if x != right))
    student.post(f"/api/mock-tests/{t['id']}/submit")
    n = student.post("/api/mock-tests/generate", json={"kind": "adaptive", "count": 60}).json()["composition"]["by_subject"]
    assert n["physics"] > n["chemistry"] * 1.4


def test_bad_requests_are_explained(student):
    post = lambda **b: student.post("/api/mock-tests/generate", json=b)
    assert "at least one chapter" in post(kind="chapter", count=5).json()["detail"]
    assert "add up to 100" in post(kind="full", difficulty_mix={"easy": 50}).json()["detail"]
    assert post(kind="custom", count=500).status_code == 422
    assert post(kind="full", unknown=1).status_code == 422
    dropped = next(c for c in student.get("/api/chapters", params={"include_excluded": True}).json() if not c["included"])
    r = post(kind="chapter", chapter_ids=[dropped["id"]], count=5)
    assert r.status_code == 422 and "Not in the" in r.json()["detail"]


def test_questions_come_only_from_past_papers(student, admin, llm, trusted):
    for source in ("ai", "mixed"):
        r = student.post("/api/mock-tests/generate", json={"kind": "full", "source": source})
        assert r.status_code == 409 and "previous-year papers" in r.json()["detail"]
    r = admin.post("/api/ai/generate-questions", json={"chapter_id": 1})
    assert r.status_code == 409 and "switched off" in r.json()["detail"]
    assert not llm.calls


def test_a_mock_follows_the_pattern_of_recent_papers(student, db):
    from app.agents.blueprint import build

    p = student.get("/api/pattern").json()
    assert len(p["years"]) == 3 and max(p["years"]) == 2026
    slots = build(db, db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active)), {"kind": "full"}, seed=1)
    for s in p["sections"]:
        assert abs(sum(c["expected"] for c in s["chapters"]) - s["count"]) < 2
        mine = [x for x in slots if x.subject == s["subject"]]
        assert len(mine) == s["count"]
        for want, got in ((s["types"], Counter(x.qtype for x in mine)), (s["levels"], Counter(x.difficulty for x in mine))):
            assert abs(sum(want.values()) - 1) < 1e-6
            assert all(abs(got[k] - share * s["count"]) <= 1 for k, share in want.items()), (s["subject"], want, got)
    made = full_mock(student)["composition"]
    assert sum(made["by_type"].values()) == 180 == made["pyq"] + made["bank"] and made["ai"] == 0 and made["by_type"]["match"] > 10


def test_ai_tests_are_refused_without_a_model(student, ai_writes):
    r = student.post("/api/mock-tests/generate", json={"kind": "full", "source": "ai"})
    assert r.status_code == 503 and "model" in r.json()["detail"]
    assert student.get("/api/ai/status").json() == {"model_available": False, "trusted": False}


def test_second_mock_prefers_unseen_questions(student):
    one, two = begin(student, full_mock(student)["id"]), begin(student, full_mock(student)["id"])
    repeated = {q["id"] for q in one["questions"]} & {q["id"] for q in two["questions"]}
    assert len(repeated) < 45


def test_pictures_are_served(student, admin, anon):
    with session_scope() as db:
        q = db.scalars(select(Question).where(Question.figures != []).limit(1)).unique().first()
    for who, path in ((student, "figures/0"), (admin, "original")):
        r = who.get(f"/api/media/questions/{q.id}/{path}")
        assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    assert student.get(f"/api/media/questions/{q.id}/figures/99").status_code == 404
    assert anon.get(f"/api/media/questions/{q.id}/figures/0").status_code == 401
    assert student.get(f"/api/media/questions/{q.id}/original").status_code == 403  # students get the typed text


def test_deleting_a_test_keeps_its_result(student):
    t = full_mock(student)
    begin(student, t["id"])
    assert student.delete(f"/api/mock-tests/{t['id']}").status_code == 409  # still running
    student.post(f"/api/mock-tests/{t['id']}/submit")
    assert student.delete(f"/api/mock-tests/{t['id']}").status_code == 204
    assert student.get("/api/mock-tests").json()["total"] == 0
    assert student.get("/api/analytics/dashboard").json()["tests_attempted"] == 1
