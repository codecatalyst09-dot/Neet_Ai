"""The mistake notebook: which questions enter it, when they come back, and when they leave."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.db import session_scope
from app.models import Mistake, MistakeReview, Question, TestAttempt
from app.services.notebook import GAPS, Answer, due, replay

from .test_exam_api import begin, full_mock, keys, say

T0 = datetime(2027, 1, 4, 16, 0, tzinfo=UTC)  # 21:30 in India


def test_a_question_returns_after_1_3_7_and_21_days_until_it_is_right_each_time():
    answers, at = [Answer(T0, False)], T0
    for gap in GAPS:
        s = replay(answers)
        assert s.learned_at is None and s.due_at == due(at, GAPS.index(gap)) and (s.due_at - at).days in (gap - 1, gap)
        at = s.due_at + timedelta(hours=9)
        answers.append(Answer(at, True))
    s = replay(answers)
    assert s.learned_at == at and s.missed == 1 and s.reason == "wrong"


def test_due_days_start_at_midnight_in_india():
    assert due(T0, 0) == datetime(2027, 1, 4, 18, 30, tzinfo=UTC)  # 5 January, 00:00 in India
    assert due(datetime(2027, 1, 4, 19, 0, tzinfo=UTC), 0) == datetime(2027, 1, 5, 18, 30, tzinfo=UTC)  # already the 5th in India


def test_a_wrong_or_guessed_answer_starts_again_from_one_day():
    day = timedelta(days=1)
    a = [Answer(T0, False), Answer(T0 + day, True), Answer(T0 + 5 * day, True)]
    assert replay(a).step == 2
    wrong, guessed = replay(a + [Answer(T0 + 20 * day, False)]), replay(a + [Answer(T0 + 20 * day, True, True)])
    assert (wrong.step, wrong.missed, wrong.reason) == (0, 2, "wrong") and (guessed.step, guessed.missed, guessed.reason) == (0, 1, "guessed")
    assert replay([Answer(T0, True)]) is None and replay([]) is None
    assert replay([Answer(T0, False), Answer(T0 + timedelta(hours=1), True)]).step == 0  # right again the same evening proves nothing


def finished_test(client):
    """Two wrong answers, one right guess, one right and sure answer, the rest left blank."""
    t = full_mock(client)
    a, key = begin(client, t["id"]), keys(t["id"])
    ids = [q["id"] for q in a["questions"][:4]]
    say(client, a["id"], ids[0], next(x for x in "ABCD" if x not in key[ids[0]]))
    say(client, a["id"], ids[1], next(x for x in "ABCD" if x not in key[ids[1]]))
    say(client, a["id"], ids[2], key[ids[2]][0], low_confidence=True)
    say(client, a["id"], ids[3], key[ids[3]][0])
    assert client.post(f"/api/mock-tests/{t['id']}/submit").status_code == 200
    with session_scope() as db:  # a repeat is kept under the question it repeats
        same = {str(q.id): str(q.duplicate_of or q.id) for q in db.scalars(select(Question).where(Question.id.in_(ids))).unique()}
    return a, [same[i] for i in ids], {same[i]: key[i] for i in ids}


def tomorrow(client):
    """Moves this student's past one day back."""
    with session_scope() as db:
        day = timedelta(days=1)
        db.execute(update(TestAttempt).where(TestAttempt.user_id == client.user_id).values(submitted_at=TestAttempt.submitted_at - day))
        db.execute(update(MistakeReview).where(MistakeReview.user_id == client.user_id).values(created_at=MistakeReview.created_at - day))
        db.execute(update(Mistake).where(Mistake.user_id == client.user_id).values(due_at=Mistake.due_at - day, added_at=Mistake.added_at - day))


def test_wrong_and_guessed_questions_are_saved_and_come_back(student):
    assert student.get("/api/notebook/summary").json() == {"due": 0, "waiting": 0, "learned": 0, "next_due_at": None}
    _, (w1, w2, g, sure), key = finished_test(student)
    s = student.get("/api/notebook/summary").json()
    assert (s["due"], s["waiting"], s["learned"]) == (0, 3, 0) and s["next_due_at"]
    items = student.get("/api/notebook").json()["items"]
    assert {q["id"]: q["mistake"]["reason"] for q in items} == {w1: "wrong", w2: "wrong", g: "guessed"}
    assert student.get("/api/notebook/due").json() == []
    assert student.post(f"/api/notebook/{w1}/answer", json={"selected": key[w1][0]}).status_code == 409  # not today
    tomorrow(student)
    waiting = student.get("/api/notebook/due").json()
    assert {q["id"] for q in waiting} == {w1, w2, g}
    assert all(not {"correct_answers", "solution", "solution_text"} & set(q) for q in waiting)  # nothing gives the answer away
    right = student.post(f"/api/notebook/{w1}/answer", json={"selected": key[w1][0], "time_spent_seconds": 20}).json()
    assert right["is_correct"] and right["mistake"]["step"] == 1 and right["correct_answers"] == key[w1]
    unsure = student.post(f"/api/notebook/{w2}/answer", json={"selected": key[w2][0], "guessed": True}).json()
    assert unsure["is_correct"] and unsure["mistake"]["step"] == 0 and unsure["mistake"]["reason"] == "guessed"
    blank = student.post(f"/api/notebook/{g}/answer", json={"selected": None}).json()
    assert not blank["is_correct"] and blank["mistake"]["missed"] == 1 and blank["mistake"]["reason"] == "wrong"
    assert student.get("/api/notebook/due").json() == []
    assert student.post(f"/api/notebook/{sure}/answer", json={"selected": "A"}).status_code == 404


def test_learned_questions_leave_the_open_list(student):
    _, (w1, *_), key = finished_test(student)
    for gap in GAPS:
        for _ in range(gap):
            tomorrow(student)
        assert student.post(f"/api/notebook/{w1}/answer", json={"selected": key[w1][0]}).status_code == 200
    assert student.get("/api/notebook/summary").json()["learned"] == 1
    assert [q["id"] for q in student.get("/api/notebook", params={"show": "learned"}).json()["items"]] == [w1]
    assert w1 not in {q["id"] for q in student.get("/api/notebook").json()["items"]}


def test_a_corrected_answer_key_corrects_the_notebook(admin, student):
    a, (w1, *_), key = finished_test(student)
    picked = begin(student, a["test_id"])  # a new attempt of the same test
    student.post(f"/api/mock-tests/{a['test_id']}/submit")
    chosen = next(x for x in "ABCD" if x not in key[w1])
    assert picked["id"] != a["id"]
    try:
        assert admin.patch(f"/api/admin/questions/{w1}", json={"correct_answers": [chosen]}).status_code == 200
        assert w1 not in {q["id"] for q in student.get("/api/notebook").json()["items"]}  # it was right all along
    finally:
        admin.patch(f"/api/admin/questions/{w1}", json={"correct_answers": key[w1]})
    assert w1 in {q["id"] for q in student.get("/api/notebook").json()["items"]}


def test_a_question_in_an_open_test_is_not_shown_in_the_notebook(student):
    a, (w1, *_), _ = finished_test(student)
    tomorrow(student)
    assert w1 in {q["id"] for q in student.get("/api/notebook/due").json()}
    begin(student, a["test_id"])
    assert w1 not in {q["id"] for q in student.get("/api/notebook/due").json()}
    assert student.post(f"/api/notebook/{w1}/answer", json={"selected": "A"}).status_code == 404


def test_the_notebook_is_private(new_student):
    one, two = new_student(), new_student()
    _, (w1, *_), _ = finished_test(one)
    tomorrow(one)
    assert two.get("/api/notebook").json()["total"] == 0
    assert two.post(f"/api/notebook/{w1}/answer", json={"selected": "A"}).status_code == 404
    assert two.post(f"/api/notebook/{uuid.uuid4()}/answer", json={"selected": "A"}).status_code == 404


def test_old_students_get_a_notebook_from_the_tests_they_already_took(student):
    finished_test(student)
    with session_scope() as db:
        for m in db.scalars(select(Mistake).where(Mistake.user_id == student.user_id)).unique():
            db.delete(m)
    assert student.get("/api/notebook/summary").json()["waiting"] == 3
