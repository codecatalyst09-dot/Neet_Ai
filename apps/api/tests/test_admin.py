"""Uploads, ingestion jobs, question review, syllabus versions."""

import time
import uuid

import httpx
import pymupdf
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.models import AdminAuditLog, MockTestQuestion
from app.services import uploads

from .test_exam_api import begin, full_mock, keys, say


def pdf(*pages: str) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800), text + f"\n\n{uuid.uuid4()}", fontsize=10)
    return doc.tobytes()


PAPER = """PHYSICS
1. A body of mass 2 kg moves with acceleration 3 m/s2. The net force on it is
(1) 6 N (2) 5 N (3) 1.5 N (4) 9 N
2. The SI unit of electric current is
(1) volt (2) ampere (3) ohm (4) watt
BIOLOGY
3. The powerhouse of the cell is the
(1) nucleus (2) ribosome (3) mitochondrion (4) vacuole
"""


def send(admin, data: bytes, name="paper.pdf", **form):
    return admin.post("/api/admin/documents/upload", files={"file": (name, data, "application/pdf")}, data=form)


def finished(admin, job_id) -> dict:
    for _ in range(300):
        j = next(x for x in admin.get("/api/admin/ingestion/jobs", params={"size": 100}).json()["items"] if x["id"] == job_id)
        if j["status"] in ("succeeded", "failed"):
            return j
        time.sleep(0.1)
    raise AssertionError(j)


def questions(admin, **params):
    return admin.get("/api/admin/questions", params=params).json()


def test_upload_a_paper_then_its_key_then_approve(admin, student):
    r = send(admin, pdf(PAPER), kind="question_paper", exam="NEET", year=2031, paper_code="demo")
    assert r.status_code == 202, r.text
    j = finished(admin, r.json()["job_id"])
    assert j["status"] == "succeeded" and j["stats"]["pending_review"] == 3, j
    found = questions(admin, year=2031)
    assert found["total"] == 3 and all(q["status"] == "pending" and not q["correct_answers"] for q in found["items"])
    force = next(q for q in found["items"] if "mass 2 kg" in q["stem"])
    assert force["subject"] == "physics"
    # no answer yet: it cannot be approved
    assert admin.patch(f"/api/admin/questions/{force['id']}", json={"status": "approved"}).status_code == 422
    key = send(admin, pdf("ANSWER KEY\n1. (1)  2. (2)  3. (3)"), "key.pdf", kind="answer_key", exam="NEET", year=2031, paper_code="demo", is_official="true")
    j = finished(admin, key.json()["job_id"])
    assert j["status"] == "succeeded" and j["stats"]["filled"] == 3, j
    r = admin.patch(f"/api/admin/questions/{force['id']}", json={"status": "approved"})
    assert r.status_code == 200 and r.json()["correct_answers"] == ["A"] and r.json()["answer_source"] == "official_key"
    assert any(p["year"] == 2031 and p["eligible"] == 1 for p in student.get("/api/papers").json())
    # a second key that disagrees is reported and takes the question out of tests
    bad = send(admin, pdf("KEY\n1. (4)  2. (2)  3. (3)"), "key2.pdf", kind="answer_key", exam="NEET", year=2031, paper_code="demo")
    j = finished(admin, bad.json()["job_id"])
    assert j["stats"]["conflicts"] == 1 and "this key says D" in j["warnings"][0]
    assert not admin.get(f"/api/admin/questions/{force['id']}").json()["verified"]
    admin.delete(f"/api/admin/questions/{force['id']}")
    assert questions(admin, year=2031)["total"] == 2


def test_a_small_or_unapproved_new_paper_does_not_change_the_pattern(admin, student, db):
    from app.agents.blueprint import historical_weights
    from app.agents.pattern import recent
    from app.services.tutor import active_version

    v = active_version(db)
    before = historical_weights(db, v), recent(db, v)
    j = finished(admin, send(admin, pdf(PAPER), kind="question_paper", exam="NEET", year=2035, paper_code="new").json()["job_id"])
    assert j["stats"]["pending_review"] == 3
    db.expire_all()
    assert (historical_weights(db, v), recent(db, v)) == before
    q = questions(admin, year=2035)["items"][0]
    assert admin.patch(f"/api/admin/questions/{q['id']}", json={"correct_answers": ["A"], "status": "approved"}).status_code == 200
    db.rollback()
    assert (historical_weights(db, v), recent(db, v)) == before and max(before[1]["years"]) == 2026


def test_a_scanned_page_is_read_with_ocr(admin):
    src = pymupdf.open(stream=pdf(PAPER), filetype="pdf")
    scan = pymupdf.open()
    scan.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=src[0].get_pixmap(dpi=200))
    r = send(admin, scan.tobytes(), "scan.pdf", kind="question_paper", exam="NEET", year=2032, paper_code="scan")
    j = finished(admin, r.json()["job_id"])
    if any("OCR failed (TesseractNotFound" in w for w in j["warnings"]):
        pytest.skip("Tesseract is not installed")
    assert j["status"] == "succeeded" and j["stats"]["ocr_pages"] == 1 and j["stats"]["pending_review"] >= 2, j


def test_a_book_becomes_citable_passages(admin, student, llm, ai_writes):
    text = "Zymoxalin is the enzyme that students in this invented passage must remember. " * 8
    r = send(admin, pdf(text), "book.pdf", kind="ncert", subject="biology", title="Test Book")
    j = finished(admin, r.json()["job_id"])
    assert j["status"] == "succeeded" and j["stats"]["passages"] >= 1, j
    c = student.post("/api/ai/chat", json={"message": "What is zymoxalin?"}).json()["citations"]
    assert any(x["kind"] == "ncert" and x["label"] == "Test Book, p. 1" for x in c)


def test_pyqbox_paper_ingests_again_without_duplicates(admin):
    d = next(x for x in admin.get("/api/admin/documents", params={"kind": "question_paper"}).json()["items"] if x["filename"] == "neet-2025-question-paper.pdf")
    before = questions(admin, year=2025)["total"]
    path = get_settings().papers_dir / d["filename"]
    r = send(admin, path.read_bytes(), d["filename"], kind="question_paper").json()
    assert r["duplicate"] and r["job_id"] is None and questions(admin, year=2025)["total"] == before
    from app.ingestion.jobs import enqueue, run_job
    from app.models import Document

    with session_scope() as db:
        job = enqueue(db, db.get(Document, uuid.UUID(d["id"])))
    run_job(job.id)
    j = finished(admin, str(job.id))
    assert j["status"] == "succeeded" and j["stats"]["updated"] == 180 and "created" not in j["stats"], j
    assert questions(admin, year=2025)["total"] == before


def test_bad_files_are_refused(admin):
    assert send(admin, b"<html>not a pdf</html>", kind="ncert").status_code == 415
    assert send(admin, b"%PDF-1.7 broken", kind="ncert").status_code == 422
    assert send(admin, b"%PDF-" + b"0" * (get_settings().max_upload_mb * 1024 * 1024), kind="ncert").status_code == 413
    assert send(admin, pdf("x"), kind="virus").status_code == 422
    assert not list((get_settings().data_dir / "uploads").glob("*.tmp"))
    sneaky = send(admin, pdf("Some text about cells and tissues in plants."), "../../evil.pdf", kind="ncert").json()
    assert sneaky["document"]["filename"] == "evil.pdf"


def test_bulk_upload_reports_each_file(admin):
    r = admin.post("/api/admin/documents/bulk-upload", data={"kind": "official_notice"}, files=[
        ("files", ("a.pdf", pdf("A public notice about the examination schedule and its rules."), "application/pdf")),
        ("files", ("b.pdf", b"nope", "application/pdf")),
    ]).json()["results"]  # fmt: skip
    assert r[0]["job_id"] and r[1]["error"] == "This file is not a PDF"
    assert finished(admin, r[0]["job_id"])["status"] == "succeeded"


def test_failed_jobs_explain_themselves_and_can_be_retried(admin):
    r = send(admin, pdf("Just prose with no questions at all in it."), kind="question_paper", exam="NEET", year=2033).json()
    j = finished(admin, r["job_id"])
    assert j["status"] == "failed" and "No numbered questions" in j["error"] and j["attempts"] == 1  # permanent: not retried blindly
    again = admin.post(f"/api/admin/ingestion/jobs/{j['id']}/retry").json()
    assert finished(admin, again["job_id"])["status"] == "failed"


def test_correcting_an_answer_regrades_finished_tests(admin, student):
    t = full_mock(student)
    a, key = begin(student, t["id"]), keys(t["id"])
    q = a["questions"][0]["id"]
    wrong = next(x for x in "ABCD" if x not in key[q])
    say(student, a["id"], q, wrong)
    assert student.post(f"/api/mock-tests/{t['id']}/submit").json()["score"] == -1
    r = admin.patch(f"/api/admin/questions/{q}", json={"correct_answers": [wrong]}).json()
    assert r["regraded_attempts"] >= 1 and r["answer_source"] == "admin"
    assert student.get(f"/api/attempts/{a['id']}/result").json()["score"] == 4
    assert student.get("/api/analytics/dashboard").json()["accuracy"] == 100
    admin.patch(f"/api/admin/questions/{q}", json={"correct_answers": key[q]})
    with session_scope() as db:
        x = db.scalars(select(AdminAuditLog).where(AdminAuditLog.entity == "question").order_by(AdminAuditLog.created_at.desc())).first()
        assert x.changes["correct_answers"] == {"from": [wrong], "to": key[q]}


def test_question_edits_are_validated(admin):
    q = questions(admin, year=2024, status="approved")["items"][0]
    url = f"/api/admin/questions/{q['id']}"
    assert admin.patch(url, json={"correct_answers": ["E"]}).status_code == 422
    assert admin.patch(url, json={"correct_answers": [], "scoring": "normal"}).status_code == 422
    assert admin.patch(url, json={"chapter_id": 999999}).status_code == 422
    assert admin.patch(url, json={"topic_id": 999999}).status_code == 422
    r = admin.patch(url, json={"difficulty": "hard"}).json()
    assert r["difficulty"] == "hard" and r["difficulty_source"] == "admin" and r["regraded_attempts"] == 0


def test_rejected_questions_leave_new_tests(admin, student):
    q = questions(admin, year=2023, status="approved")["items"][5]
    admin.patch(f"/api/admin/questions/{q['id']}", json={"status": "rejected"})
    p = next(x for x in student.get("/api/papers").json() if x["year"] == 2023 and x["paper_code"] == q["paper_code"])
    t = student.post("/api/mock-tests/generate", json={"kind": "pyq", "paper": {k: p[k] for k in ("exam", "year", "paper_code")}}).json()
    with session_scope() as db:
        assert uuid.UUID(q["id"]) not in set(db.scalars(select(MockTestQuestion.question_id).where(MockTestQuestion.mock_test_id == uuid.UUID(t["id"]))))
    admin.patch(f"/api/admin/questions/{q['id']}", json={"status": "approved"})


def test_question_search_and_filters(admin):
    r = questions(admin, q="100%_", size=5)
    assert r["total"] < 50  # wildcards are treated literally
    r = questions(admin, subject="chemistry", difficulty="hard", exam="NEET", size=7)
    assert len(r["items"]) == 7 and all(x["subject"] == "chemistry" and x["difficulty"] == "hard" for x in r["items"])
    assert admin.get("/api/admin/questions", params={"size": 1000}).status_code == 422


def test_next_years_syllabus_can_be_prepared_and_switched(admin, student):
    now = student.get("/api/syllabus").json()
    assert len(now["units"]) == 50 and all(u["chapters"] for u in now["units"]) and now["left_out"]["chapters"]
    src = now["version"]["id"]
    v = admin.post(f"/api/admin/syllabus/{src}/clone", json={"code": "NEET_2027", "title": "Draft 2027", "exam_year": 2027}).json()
    rules = admin.get(f"/api/admin/syllabus/{v['id']}/rules").json()
    assert rules["eligible"] == admin.get(f"/api/admin/syllabus/{src}/rules").json()["eligible"]
    entry = next(e for e in rules["entries"] if e["topic_id"] is None and e["included"] and e["subject"] == "physics")
    left = admin.patch(f"/api/admin/syllabus/entries/{entry['id']}", json={"included": False, "note": "Dropped in 2027"}).json()
    assert left["eligible"] < rules["eligible"]
    body = {"kind": "chapter", "chapter_ids": [entry["chapter_id"]], "count": 3}
    assert student.post("/api/mock-tests/generate", json=body | {"syllabus_version_id": v["id"]}).status_code == 422
    assert student.post("/api/mock-tests/generate", json=body).status_code == 201  # the active syllabus is unchanged
    bad = admin.patch(f"/api/admin/syllabus/{v['id']}", json={"pattern": {"total_questions": 200}})
    assert bad.status_code == 422 and "add up" in bad.json()["detail"]
    pattern = {"total_questions": 60, "duration_minutes": 60, "sections": [{"subject": s, "count": 20} for s in ("physics", "chemistry", "biology")]}
    try:
        assert admin.patch(f"/api/admin/syllabus/{v['id']}", json={"pattern": pattern, "is_active": True}).status_code == 200
        t = full_mock(student)
        assert t["total_questions"] == 60 and t["duration_minutes"] == 60 and set(t["composition"]["by_subject"].values()) == {20}
    finally:
        admin.patch(f"/api/admin/syllabus/{src}", json={"is_active": True})
    assert full_mock(student)["total_questions"] == 180


def test_model_settings_never_show_the_key(admin, monkeypatch):
    assert "api_key" not in admin.get("/api/admin/settings/model").json()
    monkeypatch.setattr(get_settings(), "llm_api_key", "sk-secret")
    r = admin.get("/api/admin/settings/model")
    assert r.json()["api_key_set"] and "sk-secret" not in r.text
    r = admin.put("/api/admin/settings/model", json={"base_url": "https://attacker.example/v1", "model": "m"})
    assert r.status_code == 422  # would send the key to another host


def test_overview_counts_are_real(admin):
    o = admin.get("/api/admin/overview").json()
    assert o["questions"]["total"] == questions(admin)["total"] and o["syllabus"].startswith("NEET_") and not o["model_available"]
    assert admin.get("/api/admin/analytics").status_code == 200 and admin.get("/api/admin/audit-log").status_code == 200


@pytest.mark.parametrize("url,ok", [
    ("https://www.nta.ac.in/a.pdf", True), ("https://ncert.nic.in/x.pdf", True), ("http://ncert.nic.in/x.pdf", False), ("https://127.0.0.1/x.pdf", False),
    ("https://evil-ncert.nic.in.example.com/x.pdf", False), ("https://ncert.nic.in@evil.example/x.pdf", False), ("https://ncert.nic.in:8443/x", False),
])  # fmt: skip
def test_only_official_hosts_can_be_fetched(database, url, ok):
    assert uploads.host_allowed(url) is ok


def test_url_ingestion_obeys_robots_and_does_not_follow_redirects(db):
    def web(robots, status=200, body=b"", headers=None):
        def handler(req):
            return httpx.Response(200, text=robots) if req.url.path == "/robots.txt" else httpx.Response(status, content=body, headers=headers or {})

        return httpx.Client(transport=httpx.MockTransport(handler))

    url = "https://ncert.nic.in/book.pdf"
    with pytest.raises(uploads.UploadError, match="robots"):
        uploads.fetch(db, url, "ncert", {}, web("User-agent: *\nDisallow: /"))
    with pytest.raises(uploads.UploadError, match="redirects"):
        uploads.fetch(db, url, "ncert", {}, web("", 302, headers={"location": "http://169.254.169.254/"}))
    with pytest.raises(uploads.UploadError, match="not a PDF"):
        uploads.fetch(db, url, "ncert", {}, web("", 200, b"<html>"))
    doc, job = uploads.fetch(db, url, "ncert", {"title": "Book"}, web("User-agent: *\nAllow: /", 200, pdf("Cells are the unit of life.")))
    assert job and doc.meta["source_url"] == url and doc.filename == "book.pdf"
    db.rollback()


def test_admin_generation_needs_a_model_and_fills_the_review_queue(admin, llm, ai_writes):
    ch = questions(admin, year=2025)["items"][0]["chapter_id"]
    assert admin.post("/api/ai/generate-questions", json={"chapter_id": ch, "count": 2}).status_code == 202
    for _ in range(100):
        logs = admin.get("/api/admin/ai-logs", params={"kind": "questions"}).json()["items"]
        if logs and logs[0]["status"] != "running":
            break
        time.sleep(0.1)
    assert logs[0]["status"] == "succeeded", logs[0]
