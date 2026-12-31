"""Mistakes in questions reported by students, and how an administrator deals with them."""

import uuid

from sqlalchemy import select

from app.core.db import session_scope
from app.models import Question

from .test_exam_api import begin, full_mock


def row(admin, qid, status="open"):
    items = admin.get("/api/admin/reports", params={"status": status, "size": 100}).json()["items"]
    return next((i for i in items if i["question"]["id"] == qid), None)


def test_report_then_close_with_a_reply(admin, new_student):
    one, two = new_student(), new_student()
    t = full_mock(one)
    a = begin(one, t["id"])
    qid = a["questions"][0]["id"]
    before = admin.get("/api/admin/overview").json()["reported"]
    assert two.post(f"/api/questions/{qid}/report", json={"kind": "text"}).status_code == 404  # never had this question
    assert one.post(f"/api/questions/{qid}/report", json={"kind": "other", "note": "  "}).status_code == 422
    assert one.post(f"/api/questions/{qid}/report", json={"kind": "rude"}).status_code == 422
    assert one.post(f"/api/questions/{qid}/report", json={"kind": "text", "note": "A word is missing"}).status_code == 201
    r = one.post(f"/api/questions/{qid}/report", json={"kind": "figure", "note": "The graph is cut off"}).json()  # replaces the first
    assert (r["kind"], r["status"], r["reply"]) == ("figure", "open", "")
    assert admin.get("/api/admin/overview").json()["reported"] == before + 1
    got = row(admin, qid)
    assert [x["note"] for x in got["reports"]] == ["The graph is cut off"] and "@" not in str(got["reports"]) and got["question"]["correct_answers"]
    one.post(f"/api/mock-tests/{t['id']}/submit")
    url = f"/api/admin/questions/{qid}/reports/close"
    assert admin.post(url, json={"status": "fixed", "reply": "Thank you, the graph is whole again"}).json() == {"closed": 1}
    assert admin.post(url, json={"status": "fixed"}).status_code == 409
    assert row(admin, qid) is None and row(admin, qid, "fixed")
    seen = next(q for q in one.get(f"/api/attempts/{a['id']}/analysis").json()["questions"] if q["id"] == qid)["report"]
    assert seen["status"] == "fixed" and seen["reply"].startswith("Thank you")
    assert one.post(f"/api/questions/{qid}/report", json={"kind": "answer"}).json()["status"] == "open"  # still wrong: a new report


def test_only_administrators_see_reports(student, anon):
    for c, code in ((student, 403), (anon, 401)):
        assert c.get("/api/admin/reports").status_code == code
        assert c.post(f"/api/admin/questions/{uuid.uuid4()}/reports/close", json={"status": "fixed"}).status_code == code
    assert anon.post(f"/api/questions/{uuid.uuid4()}/report", json={"kind": "text"}).status_code == 401


def test_the_wrong_book_page_can_be_corrected(admin):
    with session_scope() as db:
        q = db.scalars(select(Question).where(Question.status == "approved", Question.duplicate_of.is_(None), Question.topic_id.is_not(None),
                                              Question.reference.is_not(None))).first()  # fmt: skip
        qid, chapter, topic, old = q.id, q.chapter_id, q.topic_id, q.reference
    try:
        assert admin.patch(f"/api/admin/questions/{qid}", json={"section_id": str(uuid.uuid4())}).status_code == 422
        r = admin.patch(f"/api/admin/questions/{qid}", json={"chapter_id": chapter, "topic_id": topic})
        assert r.status_code == 200 and r.json()["reference"]
        assert isinstance(admin.get(f"/api/admin/chapters/{chapter}/sections").json(), list)
        assert admin.get("/api/admin/chapters/999999/sections").status_code == 404
    finally:
        with session_scope() as db:
            db.get(Question, qid).reference = old
