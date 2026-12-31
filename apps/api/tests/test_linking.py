"""Topics, book references and the syllabus list: the data files, the method and what students see."""

import json
import re
import uuid
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.ingestion import linking, ncert, repair, syllabus
from app.ingestion.pyqbox import _LEFTOVER, _LEFTOVER_HEAD
from app.models import Chapter, Document, KnowledgeChunk, Question, QuestionEligibility, SyllabusVersion
from app.services.views import exam_view, reference_label, review_view

from .test_exam_api import begin, full_mock

books = pytest.mark.skipif(not list(get_settings().books_dir.rglob("*.pdf")), reason="the NCERT books are not in this copy")


@pytest.fixture(scope="module")
def topics():
    return {f"{r['subject']}/{r['slug']}": r["topics"] for r in syllabus.read_chapters()}


def test_the_data_files_name_only_real_chapters_and_topics(topics):
    for chapter, cues in linking.cues().items():
        assert set(cues) == set(topics[chapter]), chapter
    assert set(topics) - set(linking.cues()) == {"chemistry/solid-state", "chemistry/polymers"}  # not in the syllabus
    assert len(ncert.catalogue()) == 79
    for book in ncert.catalogue().values():
        assert book.chapter in topics
        for s in book.sections:
            assert s.outside != bool(s.topics), (book.code, s.number)
            assert all(not name or name in topics[key] for key, name in s.topics), (book.code, s.number)
    assert set(repair.corrections()["chapters"].values()) <= set(topics)


def test_a_cue_is_split_only_at_the_top_level():
    assert [r.pattern for r in linking._alternatives(r"a|b(c|d)|[e|f]|g\|h")] == ["a", "b(c|d)", "[e|f]", r"g\|h"]


def test_notes_of_the_typesetter_are_removed():
    assert _LEFTOVER.sub("", "6... wait") == "6" and _LEFTOVER.sub("", "1... wait: $\\sqrt{2}$") == "1"
    assert _LEFTOVER.sub("", "wait... for it") == "wait... for it"
    assert _LEFTOVER_HEAD.sub("", "Passage for Questions 137 to 171 Given below") == "Given below"


def test_the_list_of_excluded_questions(db):
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    listed = [p for ids in v.excluded_questions.values() for p in ids]
    spec = json.loads((get_settings().syllabus_dir / "neet_2026.json").read_text(encoding="utf8"))
    assert v.excluded_questions == spec["excluded_questions"] and len(listed) == len(set(listed)) > 100
    assert max(int(p.split("_")[1]) for p in listed if not p.startswith(("ALLEN_", "RANKUP_"))) < 2024  # what recent papers ask is in the syllabus
    assert not db.scalars(select(Question.public_id).where(Question.public_id.in_(listed), Question.exam == "RANKUP", Question.year >= 2024)).all()
    for eligible, reason in db.execute(
        select(QuestionEligibility.eligible, QuestionEligibility.reason).join(Question, Question.id == QuestionEligibility.question_id)
        .where(QuestionEligibility.version_id == v.id, Question.public_id.in_(listed))
    ):  # fmt: skip
        assert not eligible and "syllabus" in reason


def test_every_eligible_question_has_a_topic_and_a_reference(db):
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    rows = db.execute(select(Question, QuestionEligibility.eligible).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
                      .where(QuestionEligibility.version_id == v.id, Question.origin == "pyq")).unique().all()  # fmt: skip
    assert len(rows) > 1500
    for q, eligible in rows:
        if eligible:
            assert q.topic and q.topic.chapter_id == q.chapter_id and q.reference and reference_label(q.reference), q.public_id
        else:
            assert q.reference is None, q.public_id


@books
def test_references_point_at_real_passages_that_teach_the_topic(db):
    qs = [q for q in db.scalars(select(Question)).unique() if q.reference and q.reference["kind"] == "book"]
    assert len(qs) > 50
    chunks = {c.id: c for c in db.scalars(select(KnowledgeChunk))}
    keys = {c.id: f"{c.subject.code}/{c.slug}" for c in db.scalars(select(Chapter)).unique()}
    for q in qs:
        c = chunks[uuid.UUID(q.reference["chunk_id"])]
        book = ncert.identify(c.document.filename)
        section = next(s for s in book.sections if s.number == c.section)
        assert (keys[q.chapter_id], q.topic.name) in section.topics and c.in_syllabus
        assert (q.reference["page"], q.reference["book"], q.reference["heading"]) == (c.page, book.name, section.title)


@books
def test_an_ncert_chapter_is_read_with_its_sections_and_printed_pages(db):
    path = next(get_settings().books_dir.rglob("*keph105*.pdf"))
    book = ncert.identify(path.name)
    passages, warnings = ncert.read_chapter(path, book)
    assert not warnings and {p.section.number for p in passages} >= {"5.2", "5.8", "5.11"}
    assert all(book.first_page <= p.page < book.first_page + 25 and p.text for p in passages)
    assert [p.page for p in passages] == sorted(p.page for p in passages)
    doc = db.scalars(select(Document).where(Document.kind == "ncert")).first()
    assert doc and doc.publisher == "NCERT" and not doc.is_official and "copyright" in doc.rights_note


@pytest.mark.parametrize("slug,stem,answer,topic", [
    ("center-of-mass-momentum-and-collision", "Two balls collide elastically and exchange velocities. Find the final velocity", "2 m/s", "ollision"),
    ("evolution", "In a population at Hardy-Weinberg equilibrium the frequency of allele A is", "0.1", "Hardy"),
    ("amines", "Aniline reacts with nitrous acid at 273 K. The product is", "benzenediazonium chloride", "Diazonium"),
])  # fmt: skip
def test_topics_come_from_the_words_of_the_question(db, slug, stem, answer, topic):
    ch = db.scalars(select(Chapter).where(Chapter.slug == slug)).unique().first()
    q = Question(chapter=ch, chapter_id=ch.id, stem=stem, correct_answers=["A"], options=[])
    q.options = [linking.Question.options.property.mapper.class_(label="A", text=answer)]
    linker = linking.Linker(db)
    v = linking.np.array(linking.get_embedder().documents([linking._query(q)])[0])
    assert topic in linker.topic(q, v).name
    db.expunge_all()


def test_a_test_shows_topic_and_book_but_gives_no_option_away(student):
    t = full_mock(student)
    a = begin(student, t["id"])
    shown = 0
    for q in a["questions"]:
        assert q["chapter"] and q["reference"]["label"] and q["reference"]["heading"] is None
        assert "chunk_id" not in json.dumps(q) and "correct_answers" not in q
        if q["topic"]:
            shown += 1
            words = " ".join(re.findall("[a-z]+", q["topic"].lower()))
            assert not any(len(o["text"]) > 3 and o["text"].lower() in words for o in q["options"])
    assert shown > 120


def test_a_topic_that_names_the_answer_waits_until_the_result():
    q = NS(id=1, stem="Finches of the Galapagos show", figures=[], question_type="conceptual", origin="pyq", show_original=False, crops=[],
           options=[NS(label="A", text="adaptive radiation"), NS(label="B", text="genetic drift")],
           chapter=NS(name="Evolution"), topic=NS(name="Adaptive Radiation"),
           reference={"kind": "book", "book": "NCERT Class 12 Biology", "chapter": 6, "title": "Evolution", "section": "6.4", "heading": "What is Adaptive Radiation?", "page": 116})  # fmt: skip
    v = exam_view(q)
    assert v["topic"] is None and v["reference"] == {"kind": "book", "label": "NCERT Class 12 Biology, ch. 6 Evolution, section 6.4, p. 116", "heading": None}


def test_the_result_shows_the_full_reference(db):
    q = next(q for q in db.scalars(select(Question)).unique() if q.reference and q.topic)
    v = review_view(q)
    assert v["topic"] == q.topic.name and v["reference"]["heading"] == q.reference.get("heading")


def test_topics_chosen_by_reading_win_over_the_rules(db, topics):
    read = linking.reviewed()
    assert len(read) > 2500 and all(topic in topics[chapter] for chapter, topic in read.values())
    data = json.loads((get_settings().syllabus_dir / "topics_reviewed.json").read_text(encoding="utf8"))["topics"]
    assert sum(len(pids) for t in data.values() for pids in t.values()) == len(read)  # no question is listed twice
    keys = {c.id: f"{c.subject.code}/{c.slug}" for c in db.scalars(select(Chapter)).unique()}
    seen = 0
    for q in db.scalars(select(Question).where(Question.public_id.in_(read), Question.updated_by.is_(None))).unique():
        assert (keys[q.chapter_id], q.topic.name) == read[q.public_id], q.public_id
        seen += 1
    assert seen > 500


def test_an_administrators_topic_is_kept(db):
    from app.models import User

    q = db.scalars(select(Question).where(Question.reference.is_not(None))).unique().first()
    other = next(t for t in reversed(q.chapter.topics) if t.id != q.topic_id)
    q.topic, q.topic_id, q.updated_by = other, other.id, db.scalar(select(User.id))
    linking.link_questions(db, [q])
    assert q.topic_id == other.id and q.reference
    db.rollback()


@books
def test_explanations_read_the_passage_the_question_refers_to(student, llm):
    from app.agents import prompts as P
    from app.core.db import session_scope
    from app.models import KnowledgeChunk as C

    with session_scope() as db:
        q = next(q for q in db.scalars(select(Question).where(Question.figures == [], ~Question.show_original, Question.solution.is_(None))).unique()
                 if q.reference and q.reference["kind"] == "book")  # fmt: skip
        text = db.get(C, uuid.UUID(q.reference["chunk_id"])).text
    seen = []

    def answer(system, user, *a, **k):
        seen.append(user)
        return P.Explanation(concept="Taught in the book [1].", steps="s [9]", why_others_are_wrong="w", my_answer=q.correct_answers[0], agrees_with_key=True)

    llm.structured = answer
    r = student.post("/api/ai/explain-question", json={"question_id": str(q.id)}).json()
    assert text[:200] in seen[0]
    assert "[" not in r["explanation"] and f"**Read more.** NCERT Class {q.reference['book'][12:14]}" in r["explanation"]
