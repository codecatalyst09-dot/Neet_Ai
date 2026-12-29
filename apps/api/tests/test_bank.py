"""The seeded bank: real papers, the official syllabus, and compliance between them."""

import json
import re
from collections import Counter

import pymupdf
import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.ingestion.pyqbox import parse_paper
from app.ingestion.syllabus import EligibilityChecker, parse_units
from app.models import (
    Chapter,
    Document,
    Question,
    QuestionEligibility,
    SyllabusTopic,
    SyllabusUnit,
    SyllabusVersion,
)


@pytest.fixture(scope="module")
def spec():
    return json.loads((get_settings().syllabus_dir / "neet_2026.json").read_text(encoding="utf8"))


def test_the_2026_paper_parses_completely():
    p = parse_paper(get_settings().papers_dir / "neet-2026-question-paper.pdf")
    assert len(p.questions) == 180
    assert Counter("biology" if q.subject in ("botany", "zoology") else q.subject for q in p.questions) == {"physics": 45, "chemistry": 45, "biology": 90}
    for q in p.questions:
        assert set(q.options) == set("ABCD") and q.answer and q.stem.strip()
        for t in [q.stem, *q.options.values()]:
            assert t.count("$") % 2 == 0 and t.count("{") == t.count("}")


def test_pattern_matches_the_official_exam(spec):
    p = spec["pattern"]
    assert {s["subject"]: s["count"] for s in p["sections"]} == {"physics": 45, "chemistry": 45, "biology": 90}
    assert (p["total_questions"], p["duration_minutes"], p["marks_correct"], p["marks_wrong"]) == (180, 180, 4, -1)


def test_exclusion_rules_are_supported_by_the_official_pdf(spec):
    """A subtopic may only be excluded if the official syllabus text really does not mention it."""
    text = " ".join(page.get_text() for page in pymupdf.open(get_settings().syllabus_pdf))
    text = re.sub(r"\s+", " ", text).lower()
    assert len(text) > 5000
    for e in spec["exclusions"]:
        for term in e["absent"]:
            assert not re.search(rf"\b{re.escape(term.lower())}\b", text), f"{e['label']}: '{term}' is in the official syllabus"


def test_every_official_unit_is_mapped(db):
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    assert len(parse_units(get_settings().syllabus_pdf)) == 50 == db.scalar(select(func.count()).select_from(SyllabusUnit).where(SyllabusUnit.version_id == v.id))
    used = set(db.scalars(select(SyllabusTopic.unit_id).where(SyllabusTopic.version_id == v.id, SyllabusTopic.included)))
    assert used >= set(db.scalars(select(SyllabusUnit.id).where(SyllabusUnit.version_id == v.id)))


def test_every_question_has_provenance_options_and_answer(db):
    qs = db.scalars(select(Question).where(Question.origin == "pyq", Question.status == "approved")).unique().all()
    assert len(qs) > 1500
    for q in qs:
        assert len(q.options) == 4 and (q.correct_answers or q.scoring == "dropped")
        src = [s for s in q.sources if s.relation == "extracted_from"]
        assert src and src[0].document.publisher == "PYQBox" and src[0].page
        assert not src[0].document.is_official  # third-party copies must never be called official


def test_latest_papers_are_inside_the_syllabus(db):
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    bad = db.scalars(select(Question.public_id).join(QuestionEligibility, QuestionEligibility.question_id == Question.id).where(
        QuestionEligibility.version_id == v.id, ~QuestionEligibility.eligible, Question.year.in_([2025, 2026]))).all()  # fmt: skip
    assert bad == []


def test_removed_content_is_refused(db):
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    check = EligibilityChecker(db, v)
    chapter = {c.slug: c.id for c in db.scalars(select(Chapter)).unique()}
    ok, why = check.check(chapter["solid-state"], None, "The packing efficiency of a bcc lattice is", ["68%", "74%", "52%", "32%"])
    assert not ok and why
    assert check.check(chapter["laws-of-motion"], None, "The force on a body of mass 2 kg accelerating at 3 m/s2 is", ["6 N", "5 N", "1 N", "9 N"])[0]


def test_only_the_syllabus_is_marked_official(db):
    assert {d.kind for d in db.scalars(select(Document).where(Document.is_official))} == {"syllabus"}
