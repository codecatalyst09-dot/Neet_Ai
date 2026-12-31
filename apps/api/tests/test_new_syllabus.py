"""Loading next year's official syllabus: what changed is found, removed parts are blocked, and a person must check the rest."""

import pymupdf
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.ingestion.newsyllabus import difference, match_units, phrases
from app.ingestion.syllabus import load_version, parse_units
from app.models import Question, QuestionEligibility, SyllabusVersion


def official(removed=(), added=()) -> bytes:
    """The real 2026 PDF with items taken out of, and written into, its text."""
    with pymupdf.open(get_settings().syllabus_pdf) as doc:
        for text in removed:
            page, hits = next((p, h) for p in doc if (h := p.search_for(text)))
            for r in hits:
                page.add_redact_annot(r + (0, 1, 0, -1))
            page.apply_redactions()
        for after, text in added:
            page, r = next((p, h[0]) for p in doc if (h := p.search_for(after)))
            page.insert_text((r.x0, r.y1 + 5), text, fontsize=5)
        return doc.tobytes()


def load(admin, data, year=2028):
    return admin.post("/api/admin/syllabus/load", files={"file": ("syllabus.pdf", data, "application/pdf")}, data={"year": year})


def test_every_removed_item_is_noticed():
    units = parse_units(get_settings().syllabus_pdf)
    assert all(difference(u["text"], u["text"]) == ([], []) for u in units)
    assert all(difference(u["text"], u["text"].replace("\n", " ").replace(",", ";")) == ([], []) for u in units)  # layout is not a change
    for u in units:
        for p in phrases(u["text"]):
            assert difference(u["text"], u["text"].replace("\n", " ").replace(p, "", 1)) != ([], []), (u["title"], p)
    assert difference("Electric field, electric field lines", "Electric field lines") == (["Electric field"], [])


def test_units_are_matched_when_they_are_renumbered():
    units = parse_units(get_settings().syllabus_pdf)
    moved = [u | {"number": 60 - u["number"]} for u in reversed(units)]
    assert all(a["title"] == b["title"] and a["subject"] == b["subject"] for a, b in match_units(units, moved))
    gone = [u for u in units if u["title"] != "Solutions"]
    assert [a["title"] for a, b in match_units(units, gone) if b is None] == ["Solutions"]


def test_files_that_are_not_a_new_syllabus_are_refused(admin):
    blank = pymupdf.open()
    blank.new_page().insert_text((50, 50), "Physics\nUNIT 1: Something else")
    for data, code, words in (
        (blank.tobytes(), 422, "official"), (b"hello", 415, ""), (get_settings().syllabus_pdf.read_bytes(), 409, "same file"),
    ):  # fmt: skip
        r = load(admin, data)
        assert r.status_code == code and words in r.json()["detail"], r.text
    assert load(admin, official(removed=["Beats"]), 2026).status_code == 409  # this year is already loaded
    with session_scope() as db:
        assert "NEET_2028" not in db.scalars(select(SyllabusVersion.code)).all()


@pytest.fixture
def draft(admin):
    active = admin.get("/api/syllabus").json()["version"]
    r = load(admin, official(removed=["Beats", "Simple pendulum"], added=[("Biodiversity and its conservation", "Doppler effect")]))
    assert r.status_code == 201, r.text
    yield r.json(), active["id"]
    admin.patch(f"/api/admin/syllabus/{active['id']}", json={"is_active": True})
    assert admin.delete(f"/api/admin/syllabus/{r.json()['id']}").status_code == 204


def test_a_new_syllabus_is_compared_blocked_and_checked_before_it_goes_live(admin, student, draft):
    made, active = draft
    assert "not 2028" in made["warning"]  # the test file still says 2026
    url = f"/api/admin/syllabus/{made['id']}"
    rules = admin.get(f"{url}/rules").json()
    waves = next(i for i in rules["review"] if i["title"] == "Oscillations and Waves")
    assert waves["status"] == "changed" and {"Beats", "Simple pendulum"} <= {p.strip() for p in waves["removed"]} and not waves["checked"]
    assert {r["label"] for r in waves["rules"]} >= {"Beats", "Simple pendulum"}
    assert not made["eligible"] >= admin.get(f"/api/admin/syllabus/{active}/rules").json()["eligible"]
    # questions about what was removed are out at once, and nothing came back in
    effect = admin.get(f"{url}/effect").json()
    assert effect["compared_with"] == "NEET_2026" and effect["leaving"]["total"] > 0 and effect["coming"]["total"] == 0
    assert all("beat" in e["stem"].lower() or "pendulum" in e["stem"].lower() or e["chapter"] for g in effect["leaving"]["groups"] for e in g["examples"])
    with session_scope() as db:
        ok = db.scalars(select(Question).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
                        .where(QuestionEligibility.version_id == made["id"], QuestionEligibility.eligible)).unique()  # fmt: skip
        assert not [q.public_id for q in ok if q.chapter.slug.startswith(("oscill", "waves")) and " beats" in q.stem.lower()]
    # students still use the old one, and the new one cannot go live unchecked
    assert student.get("/api/syllabus").json()["version"]["id"] == active
    r = admin.patch(url, json={"is_active": True})
    assert r.status_code == 409 and "first" in r.json()["detail"]
    assert admin.patch(f"{url}/review/999", json={"checked": True}).status_code == 404
    for i in rules["review"]:
        assert admin.patch(f"{url}/review/{i['id']}", json={"checked": True}).status_code == 200
    assert admin.patch(url, json={"is_active": True}).status_code == 200
    assert student.get("/api/syllabus").json()["version"]["id"] == made["id"]
    # loading the old syllabus again must not undo that
    with session_scope() as db:
        s = get_settings()
        old = db.scalar(select(SyllabusVersion).where(SyllabusVersion.code == "NEET_2026"))
        load_version(db, s.syllabus_dir / "neet_2026.json", s.syllabus_pdf, old.document_id)
        assert db.scalar(select(SyllabusVersion.code).where(SyllabusVersion.is_active)) == "NEET_2028"


def test_students_cannot_load_or_check_a_syllabus(student):
    assert load(student, b"x").status_code == 403
