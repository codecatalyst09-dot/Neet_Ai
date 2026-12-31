"""Time analysis and "what to study next"."""

import json

import pytest
from sqlalchemy import select, update

from app.analytics.timing import of_attempt, pace, tags
from app.core.db import session_scope
from app.models import Question, StudentResponse
from app.services.exam import choices

from .test_exam_api import begin, full_mock, keys, say


def row(i, selected="A", seconds=60, path=None, right=True, changes=0, key="A"):
    return {"id": str(i), "correct_answers": [key], "selected": selected, "time_spent_seconds": seconds, "answer_path": selected or "" if path is None else path,
            "answer_changes": changes, "is_correct": right, "scoring": "normal", "marks": 4 if right else 0 if selected is None else -1}  # fmt: skip


def test_the_order_of_choices_is_kept():
    assert choices(None, ["A"]) == (0, "A")
    assert choices("A", ["A"]) == (0, "")
    assert choices("A", ["B", "B", None, "C"]) == (2, "B-C")  # clearing is a change, choosing again after it is not
    assert choices(None, [None]) == (0, "")


def test_pace_is_kept_within_reason():
    assert pace(180, 180) == 60 and pace(10, 60) == 30 and pace(180, 10) == 75


@pytest.mark.parametrize("q,want", [
    (row(1), set()), (row(1, None, 0, right=None), {"unopened"}), (row(1, None, 121, right=None), {"slow"}), (row(1, seconds=121), {"slow"}),
    (row(1, "B", 19, right=False), {"rushed"}), (row(1, seconds=5), set()),  # quick and right is not a mistake
    (row(1, "B", path="AB", right=False, changes=1), {"lost"}), (row(1, None, path="A-", right=None, changes=1), {"lost"}),
    (row(1, path="BA", changes=1), {"gained"}), (row(1, path="ABA", changes=2), {"gained"}), (row(1, path="", changes=1), {"unknown"}),
])  # fmt: skip
def test_what_each_answer_says_about_time(q, want):
    assert tags(q["correct_answers"], q["selected"], q["time_spent_seconds"], q["answer_path"], q["answer_changes"], 60, q["is_correct"]) == want


def test_marks_of_a_whole_test():
    t = of_attempt([row(1, "B", 10, "AB", False, 1), row(2, "A", 200, "BA", True, 1), row(3, None, 0, right=None)], 3, 4, -1)
    assert (t["changed_to_wrong"], t["changed_to_wrong_marks"]) == (["1"], 5) and (t["changed_to_right"], t["changed_to_right_marks"]) == (["2"], 5)
    assert (t["rushed"], t["rushed_marks"], t["slow"], t["slow_seconds"], t["slow_right"], t["unopened"]) == (["1"], 1, ["2"], 200, 1, 1)


def test_time_analysis_through_the_api(student):
    t = full_mock(student)
    a, key = begin(student, t["id"]), keys(t["id"])
    q1, q2, q3 = (q["id"] for q in a["questions"][:3])
    good, bad = (lambda q: key[q][0]), (lambda q: next(x for x in "ABCD" if x not in key[q]))
    say(student, a["id"], q1, good(q1))
    say(student, a["id"], q1, bad(q1))
    say(student, a["id"], q2, good(q2), path=[bad(q2), good(q2)])  # two choices sent in one save
    say(student, a["id"], q3, good(q3), path=["A", bad(q3)])  # a list that does not end at the answer is ignored
    assert student.post(f"/api/attempts/{a['id']}/answer", json={"question_id": q3, "selected": "A", "path": ["E"]}).status_code == 422
    student.post(f"/api/mock-tests/{t['id']}/submit")
    full = student.get(f"/api/attempts/{a['id']}/analysis").json()
    paths = {q["id"]: q["answer_path"] for q in full["questions"]}
    assert (paths[q1], paths[q2], paths[q3]) == (good(q1) + bad(q1), bad(q2) + good(q2), good(q3))
    assert full["timing"]["changed_to_wrong"] == [q1] and full["timing"]["changed_to_right"] == [q2]
    o = student.get("/api/analytics/time").json()
    assert o["subjects"][0]["subject"] == "physics" and o["subjects"][0]["changed_to_wrong_marks"] == 5


def test_study_next_names_the_costliest_chapters(student):
    assert student.get("/api/analytics/study-next").json() == []
    t = full_mock(student)
    a, key = begin(student, t["id"]), keys(t["id"])
    for q in a["questions"]:
        wrong = q["section"] == "biology" and q["position"] % 2 == 0
        say(student, a["id"], q["id"], next(x for x in "ABCD" if x not in key[q["id"]]) if wrong else key[q["id"]][0])
    with session_scope() as db:
        db.execute(update(StudentResponse).where(StudentResponse.attempt_id == a["id"]).values(time_spent_seconds=40))
    student.post(f"/api/mock-tests/{t['id']}/submit")
    top = student.get("/api/analytics/study-next").json()
    assert len(top) == 3 and all(c["subject"] == "biology" and c["marks_lost"] > 0 and c["read"] for c in top)
    assert [c["marks_per_paper"] for c in top] == sorted((c["marks_per_paper"] for c in top), reverse=True)
    for c in top:
        r = student.post("/api/mock-tests/generate", json=c["config"])  # the short test really can be made, with no question written by AI
        assert r.status_code == 201, r.text
        made = begin(student, r.json()["id"])
        assert len(made["questions"]) == c["config"]["count"] and {q["chapter"] for q in made["questions"]} == {c["chapter"]}
        student.post(f"/api/mock-tests/{r.json()['id']}/submit")
    with session_scope() as db:
        used = db.scalars(select(Question.origin).join(StudentResponse, StudentResponse.question_id == Question.id)).all()
    assert set(used) <= {"pyq", "bank"}, json.dumps(sorted(set(used)))
