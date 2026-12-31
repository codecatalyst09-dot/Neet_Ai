"""RankUp's chapter files: read, matched to the stored copies, used only where they add something, and the answers they put right."""

import re

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.ingestion import rankup
from app.ingestion.linking import reviewed
from app.ingestion.repair import DAMAGED, DISPUTED, corrections, link_repeats, repair
from app.models import Chapter, Question, QuestionEligibility, SyllabusVersion
from app.rag.retriever import question_citation

from .test_exam_api import begin, full_mock, keys, say

FILES = {k: p for p in sorted(get_settings().bank_dir.rglob("*.pdf")) if (k := rankup.identify(p.name))}
have = pytest.mark.skipif(not FILES, reason="the RankUp files are not on this computer")


# ------------------------------------------------------------------ the list


def test_the_list_of_stored_copies(db):
    files = rankup.catalogue()
    known = {f"{c.subject.code}/{c.slug}" for c in db.scalars(select(Chapter)).unique()}
    assert len(files) == 79 and len({f["code"] for f in files.values()}) == 79 and {f["chapter"] for f in files.values()} <= known
    assert sum(len(f["stored_as"]) for f in files.values()) == 4170
    copies = rankup.stored_copies()
    assert 4170 - len(copies) == 240  # new questions
    assert all(re.fullmatch(r"(NEET|AIPMT)_\d{4}_(.+_)?(PHY|CHE|BOT|ZOO)_\d{3}|ALLEN_[A-Z]+_\d\d_\d\d|RANKUP_[A-Z]+_\d\d_\d{3}", p) for p in copies.values())
    assert not set(copies) & set(copies.values())  # a copy never points at another copy
    assert max(len(rankup.public_id(f, 999)) for f in files) <= 60


def test_every_new_question_was_read_and_filed():
    """Each new question has a reviewed topic, or a reason in the syllabus list or its word rules (checked on the stored ones below)."""
    placed = {p for p in reviewed() if p.startswith("RANKUP_")}
    assert len(placed) == 199 and placed <= {rankup.public_id(f, i) for f, info in rankup.catalogue().items() for i in range(1, len(info["stored_as"]) + 1)}


def test_names():
    assert rankup.identify("animal-kingdom.pdf") == "animal-kingdom" and rankup.identify("Animal-Kingdom.PDF") == "animal-kingdom"
    assert rankup.identify("PHY.pdf") is None and rankup.identify("animal-kingdom.txt") is None
    assert rankup.label("BIO_02 NEET 2017 (Gujarati paper)", 28) == "RankUp Question Bank: Biology, Animal Kingdom, Q28, asked in NEET 2017 (Gujarati paper)"
    assert rankup.label("PHY-05", 3) is None  # an Allen unit


# ------------------------------------------------------------------ reading


@have
@pytest.mark.parametrize("name", ["animal-kingdom", "equilibrium", "waves", "coordination-compounds"])
def test_a_file_is_read_completely(name):
    questions, warnings = rankup.parse(FILES[name])
    assert not warnings and len(questions) == len(rankup.catalogue()[name]["stored_as"])
    for q in questions:
        assert not q.issues and set(q.options) == set("ABCD") and len(q.answers) == 1 and 2005 <= q.year <= 2026 and q.crops, q.number
        assert "RankUp" not in q.stem and "rankupp" not in q.stem.lower()


# ------------------------------------------------------------------ stored


@have
def test_only_what_is_new_is_used(db):
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    rows = db.execute(select(Question, QuestionEligibility.eligible).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
                      .where(Question.exam == "RANKUP", QuestionEligibility.version_id == v.id)).unique().all()  # fmt: skip
    assert len(rows) > 300
    copies = rankup.stored_copies()
    stored = {q.public_id: q for q in db.scalars(select(Question).where(Question.public_id.in_(copies.values()))).unique()}
    for q, eligible in rows:
        assert q.origin == "bank" and q.verified and len(q.correct_answers) == 1 and len(q.options) == 4 and q.sources[0].document.publisher == "RankUp"
        past = stored.get(copies.get(q.public_id, ""))
        if past and past.answer_source != DAMAGED:
            assert q.duplicate_of and not db.get(Question, q.duplicate_of).duplicate_of, q.public_id
        if q.public_id not in copies:
            assert q.duplicate_of is None, q.public_id
            assert not eligible or q.public_id in reviewed(), q.public_id
        if q.duplicate_of is None:
            assert (q.topic is not None and q.reference is not None) if eligible else q.reference is None, q.public_id
    assert "permission" in rows[0][0].sources[0].document.rights_note
    assert re.match(r"RankUp Question Bank: \w+, .+, Q\d+, asked in (NEET|AIPMT) \d{4}", question_citation(rows[0][0])["label"])


@have
def test_a_sound_copy_replaces_a_damaged_question_but_never_a_disputed_one(db):
    copies = {a: b for a, b in rankup.stored_copies().items() if not b.startswith("RANKUP")}
    linked = db.scalars(select(Question).where(Question.exam == "RANKUP", Question.duplicate_of.is_not(None))).unique().all()
    pairs = [(q, db.get(Question, q.duplicate_of)) for q in linked if copies.get(q.public_id)]
    pairs = [(q, p) for q, p in pairs if p.verified and p.public_id == copies[q.public_id] and p.origin == "pyq"]
    (spare, damaged), (copy, disputed) = pairs[0], pairs[1]
    damaged.stem = "See the picture [IMG: x.png]"
    disputed.verified, disputed.answer_source = False, DISPUTED
    copy.duplicate_of = None
    db.flush()
    repair(db, [damaged])
    assert spare.duplicate_of is None
    link_repeats(db)
    assert spare.duplicate_of is None and spare.verified and not damaged.verified
    assert copy.duplicate_of == disputed.id
    db.rollback()


def test_a_corrected_key_marks_finished_tests_again(student, monkeypatch):
    t = full_mock(student)
    a, key = begin(student, t["id"]), keys(t["id"])
    qid = a["questions"][0]["id"]
    right = next(x for x in "ABCD" if x not in key[qid])
    say(student, a["id"], qid, right)
    assert student.post(f"/api/mock-tests/{t['id']}/submit").json()["score"] == -1
    try:
        with session_scope() as db:
            q = db.get(Question, qid)
            q.solution, q.solution_source = "Because of the wrong option", "model"
            monkeypatch.setitem(corrections()["answers"], q.public_id, right)
            n = repair(db, [q])
            assert n["answers_corrected"] == 1 and n["tests_marked_again"] >= 1
            assert q.solution is None and q.answer_source == "corrected_key" and q.verified
            assert repair(db, [q])["answers_corrected"] == 0  # safe to run again
        assert student.get(f"/api/attempts/{a['id']}/result").json()["score"] == 4
    finally:
        with session_scope() as db:
            q = db.get(Question, qid)
            q.correct_answers, q.answer_source = key[qid], "publisher_key"


def test_the_corrected_answers_are_consistent(db):
    c = corrections()
    assert len(c["answers"]) == 35 and set(c["answers"].values()) <= set("ABCD")
    assert not set(c["answers"]) & (set(c["withdrawn"]) | set(c["disputed"]))
    found = db.scalars(select(Question).where(Question.public_id.in_([*c["answers"], *c["disputed"]]))).unique().all()
    assert found
    for q in found:
        if q.public_id in c["answers"]:
            assert q.correct_answers == [c["answers"][q.public_id]] and q.answer_source == "corrected_key"
        else:
            assert not q.verified and q.answer_source == DISPUTED
