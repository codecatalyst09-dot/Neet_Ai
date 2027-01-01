"""Students rate each finished test, and administrators read it without names."""

import uuid

from .test_exam_api import begin, full_mock


def listed(admin, **params):
    return admin.get("/api/admin/feedback", params={"size": 100, **params}).json()


def test_rate_a_finished_test_then_change_it(admin, new_student):
    one, two = new_student(), new_student()
    t = full_mock(one)
    a = begin(one, t["id"])
    url = f"/api/attempts/{a['id']}/feedback"
    assert one.post(url, json={"rating": 4}).status_code == 409  # still running
    one.post(f"/api/mock-tests/{t['id']}/submit")
    assert one.get(f"/api/attempts/{a['id']}/analysis").json()["feedback"] is None
    before = listed(admin)["summary"]
    for bad in ({}, {"rating": 0}, {"rating": 6}, {"rating": 3, "difficulty": "odd"}, {"rating": 3, "note": "x" * 1001}):
        assert one.post(url, json=bad).status_code == 422
    assert two.post(url, json={"rating": 1}).status_code == 404  # somebody else's test
    assert one.post(url, json={"rating": 4}).status_code == 201
    r = one.post(url, json={"rating": 2, "difficulty": "hard", "note": "  Physics was too long "}).json()  # replaces the first
    assert (r["rating"], r["difficulty"], r["note"]) == (2, "hard", "Physics was too long")
    assert one.get(f"/api/attempts/{a['id']}/analysis").json()["feedback"] == r
    after = listed(admin)["summary"]
    assert after["count"] == before["count"] + 1 and after["ratings"]["2"] == before["ratings"]["2"] + 1 and after["ratings"]["4"] == before["ratings"]["4"]
    assert after["difficulty"]["hard"] == before["difficulty"]["hard"] + 1 and after["finished"] >= after["count"]
    for show in ("all", "note", "low"):
        got = next(i for i in listed(admin, show=show)["items"] if i["id"] == a["id"])
        assert got["test"] == t["title"] and got["max_score"] == 720 and "@" not in str(got) and "user" not in str(got)
    one.post(url, json={"rating": 5})
    assert all(i["id"] != a["id"] for show in ("note", "low") for i in listed(admin, show=show)["items"])


def test_only_administrators_read_feedback(student, anon):
    for c, code in ((student, 403), (anon, 401)):
        assert c.get("/api/admin/feedback").status_code == code
    assert anon.post(f"/api/attempts/{uuid.uuid4()}/feedback", json={"rating": 5}).status_code == 401
