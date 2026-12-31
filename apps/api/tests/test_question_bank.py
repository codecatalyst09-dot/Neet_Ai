"""The coaching question bank and the formula sheets: read from the PDFs, filed by chapter, used in tests and explanations."""

import json
from collections import Counter
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import func, select

from app.agents import prompts as P
from app.core.config import get_settings
from app.core.db import session_scope
from app.ingestion import allen, formulas
from app.ingestion.linking import reviewed
from app.ingestion.pipeline import _find_duplicates
from app.ingestion.repair import corrections
from app.models import Chapter, Document, KnowledgeChunk, Question, QuestionEligibility, SyllabusVersion
from app.rag.retriever import question_citation

S = get_settings()
SIZES = {"PHY": 200, "Chem": 200, "Botany": 158, "Zology": 142}
bank = pytest.mark.skipif(not list(S.bank_dir.rglob("*.pdf")), reason="the question bank is not on this computer")
private = pytest.mark.skipif(not allen.private()["keys"], reason="the answer keys are not on this computer")
sheets = pytest.mark.skipif(not list(S.formulas_dir.rglob("*.pdf")), reason="the formula sheets are not on this computer")


def names(tail: str):
    return next(p for p in S.formulas_dir.rglob("*.pdf") if tail in p.name)


# ------------------------------------------------------------------ the lists that go with the PDFs


@private
def test_every_question_has_a_key_and_a_known_chapter(db):
    known = {f"{c.subject.code}/{c.slug}": {t.name for t in c.topics} for c in db.scalars(select(Chapter)).unique()}
    for name, book in allen.catalogue().items():
        assert sum(len(key) for _, _, key, _ in book["units"]) == SIZES[name]
        for title, page, key, chapters in book["units"]:
            assert title and page > 1 and set(key) <= set("1234") and chapters and set(chapters) <= set(known)
    placed = {k: v for k, v in reviewed().items() if k.startswith("ALLEN_")}
    assert len(placed) == 696  # four questions are about the cockroach, which has no topic because the syllabus dropped it
    for pid, (chapter, topic) in placed.items():
        assert topic in known[chapter], pid


def test_a_copy_without_the_private_file_still_names_its_sources(monkeypatch, tmp_path):
    """What a server built from GitHub has: the names, no keys, and a refusal to import a book without them."""
    from app.ingestion.pipeline import _store_bank

    for name in ("allen_bank.json", "corrections.json"):
        (tmp_path / name).write_bytes((S.syllabus_dir / name).read_bytes())
    monkeypatch.setattr(get_settings(), "syllabus_dir", tmp_path)
    for f in (allen.private, allen.catalogue, corrections):
        f.cache_clear()
    try:
        assert allen.source_name("PHY-05") == "Allen Question Bank: Physics, Rotational Motion"
        assert not [k for k in corrections()["text"] if k.startswith("ALLEN_")]
        with pytest.raises(ValueError, match="answer keys"):
            _store_bank(None, NS(), "PHY", None, None)
    finally:
        for f in (allen.private, allen.catalogue, corrections):
            f.cache_clear()


def test_every_formula_sheet_has_known_chapters(db):
    known = {f"{c.subject.code}/{c.slug}" for c in db.scalars(select(Chapter)).unique()}
    found = formulas.catalogue()
    assert len(found) == 86 and {c for s in found.values() for c in s.chapters} <= known
    dropped = {s.name for s in found.values() if not s.chapters}
    assert "Polymers" in dropped and "Surface Chemistry" in dropped and "Waves" not in dropped


def test_file_names():
    assert allen.identify("Zology.pdf") == "Zology" and allen.identify("notes.pdf") is None
    assert formulas.identify("Physics PDF/Formula Sheet - Thermodynamics.pdf") == "physics/thermodynamics"
    assert formulas.identify("Formula Sheet - Thermodynamics (2).pdf", "chemistry") == "chemistry/thermodynamics"
    assert formulas.identify("Formula Sheet - Thermodynamics.pdf") is None  # there are two, so a guess could be wrong


# ------------------------------------------------------------------ reading


@bank
@pytest.mark.parametrize("name", SIZES)
def test_a_book_is_read_completely(name):
    questions, warnings = allen.parse_book(next(S.bank_dir.rglob(f"{name}.pdf")))
    assert not warnings and len(questions) == SIZES[name]
    assert sum(bool(q.issues) for q in questions) <= 20
    for q in questions:
        assert q.crops and (q.issues or (q.stem and set(q.options) == set("ABCD"))), (q.unit, q.number)
        for t in (q.stem, *q.options.values()):
            assert t.count("$") % 2 == 0 and t.count("{") == t.count("}"), (q.unit, q.number)


@sheets
def test_formulas_keep_their_shape():
    passages, warnings = formulas.read_sheet(names("Equilibrium"))
    text = "\n".join(p.text for p in passages)
    assert not warnings and r"\frac{\left[\mathrm{C}\right]^{\mathrm{c}}\left[\mathrm{D}\right]^{\mathrm{d}}}" in text and "⇌" in text
    for p in passages:
        assert 60 < len(p.text) < 1500 and p.page > 0 and p.text.count("$") % 2 == 0


# ------------------------------------------------------------------ stored


@bank
def test_bank_questions_are_stored_like_past_ones(db):
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    rows = db.execute(select(Question, QuestionEligibility.eligible).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
                      .where(Question.exam == "ALLEN", QuestionEligibility.version_id == v.id)).unique().all()  # fmt: skip
    assert len(rows) > 80 and {q.chapter.subject.code for q, _ in rows} == {"physics", "chemistry", "biology"}
    code = {short: name for name, short in allen.CODES.items()}
    for q, eligible in rows:
        book, unit = q.paper_code.split("-")
        assert q.correct_answers == ["ABCD"[int(allen.catalogue()[code[book]]["units"][int(unit) - 1][2][q.number - 1]) - 1]]
        assert q.year is None and len(q.options) == 4 and q.sources[0].document.publisher == "Allen" and "permission" in q.sources[0].document.rights_note
        assert (q.topic is not None and q.reference is not None) if eligible else q.reference is None, q.public_id
        if q.duplicate_of:
            assert db.get(Question, q.duplicate_of).origin == "pyq" or q.public_id > db.get(Question, q.duplicate_of).public_id
    label = question_citation(rows[0][0])["label"]
    assert label.startswith("Allen Question Bank: ") and ", Q" in label


@sheets
def test_formula_passages_are_filed_under_their_chapters(db):
    docs = db.scalars(select(Document).where(Document.kind == "formula_sheet")).all()
    assert len(docs) == 11 and all(d.title.startswith("Formula sheet: ") and d.publisher == "Unacademy" for d in docs)
    for d in docs:
        chunks = db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == d.id)).all()
        sheet = formulas.catalogue()[formulas.identify(d.filename, d.meta["subject"])]
        assert {f"{c.subject.code}/{c.slug}" for c in db.scalars(select(Chapter).where(Chapter.id.in_([k.chapter_id for k in chunks if k.chapter_id]))).unique()} == set(sheet.chapters)
        assert sheet.chapters or not any(c.in_syllabus for c in chunks)


def test_a_wrong_key_in_the_bank_never_doubts_a_past_paper():
    def q(pid, origin, right, year):
        return NS(id=pid, public_id=pid, origin=origin, chapter_id=1, year=year, number=1, stem="What is the SI unit of force used in mechanics?", figures=[], show_original=False,
                  options=[NS(label=k, text=t) for k, t in zip("ABCD", ("newton", "joule", "watt", "pascal"), strict=True)], correct_answers=[right],
                  content_hash="same", duplicate_of=None, verified=True, answer_source="publisher_key")  # fmt: skip

    past, copy = q("P", "pyq", "A", 2020), q("B", "bank", "B", None)
    db = NS(scalars=lambda _: NS(unique=lambda: [past]))
    warnings: list[str] = []
    assert _find_duplicates(db, [copy], warnings) == 1 and warnings
    assert copy.duplicate_of == "P" and not copy.verified and past.verified and past.answer_source == "publisher_key"


# ------------------------------------------------------------------ in the app


def origins(test_id: str) -> Counter:
    from app.models import MockTestQuestion

    with session_scope() as db:
        return Counter(db.scalars(select(Question.origin).join(MockTestQuestion, MockTestQuestion.question_id == Question.id).where(MockTestQuestion.mock_test_id == test_id)))


@bank
def test_the_student_chooses_where_questions_come_from(new_student):
    student = new_student()
    chapter = next(c for c in student.get("/api/chapters?subject=physics").json() if c["bank_count"] >= 8)
    base = {"kind": "chapter", "chapter_ids": [chapter["id"]], "count": 8}
    made = {c: student.post("/api/mock-tests/generate", json=base | {"collection": c}).json() for c in ("past", "bank")}
    assert origins(made["past"]["id"]) == {"pyq": 8} and origins(made["bank"]["id"]) == {"bank": 8}
    assert made["bank"]["composition"] | {"pyq": 0, "bank": 8, "ai": 0} == made["bank"]["composition"]
    every = student.post("/api/mock-tests/generate", json=base | {"count": min(180, chapter["bank_count"] + chapter["pyq_count"])}).json()
    assert origins(every["id"]) == {"pyq": chapter["pyq_count"], "bank": chapter["bank_count"]}
    too_many = student.post("/api/mock-tests/generate", json=base | {"collection": "bank", "count": chapter["bank_count"] + 1})
    assert too_many.status_code == 422 and str(chapter["bank_count"]) in too_many.json()["detail"]
    topics = student.get(f"/api/topics?chapter_id={chapter['id']}").json()
    assert sum(t["bank_count"] for t in topics) == chapter["bank_count"]
    assert student.post("/api/mock-tests/generate", json=base | {"collection": "web"}).status_code == 422


@bank
def test_the_question_bank_by_chapter(student, anon):
    rows = student.get("/api/question-bank").json()
    with session_scope() as db:
        assert sum(r["questions"] for r in rows) == db.scalar(select(func.count()).select_from(Question).where(Question.origin == "bank"))
    for r in rows:
        assert r["questions"] == r["usable"] + r["repeats"] + r["outside"] + r["unverified"] and r["unit"]
    usable = {c["id"]: c["bank_count"] for c in student.get("/api/chapters").json()}
    assert all(r["usable"] == usable[r["id"]] for r in rows)
    kinematics = next(r for r in rows if "One Dimension" in r["name"] or "Straight" in r["name"])
    assert "Kinematics" in kinematics["unit"]["title"].title()
    assert anon.get("/api/question-bank").status_code == 401


@bank
def test_a_bank_question_can_be_found_and_shown_as_printed(admin):
    found = admin.get("/api/admin/questions?origin=bank&size=5").json()
    assert found["total"] > 80 and all(q["origin"] == "bank" for q in found["items"])
    picture = admin.get(found["items"][0]["original_url"])
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/png" and len(picture.content) > 2000
    o = admin.get("/api/admin/overview").json()
    assert o["questions"]["bank"] == found["total"] and o["formula_passages"] > 50 and o["documents"]["question_bank"] == 4 + 9


@sheets
def test_an_explanation_is_given_the_chapters_formula_sheet(student, llm):
    with session_scope() as db:
        chapter = db.scalar(select(KnowledgeChunk.chapter_id).join(Document).where(Document.kind == "formula_sheet", KnowledgeChunk.in_syllabus).limit(1))
        q = db.scalar(select(Question).where(Question.chapter_id == chapter, Question.solution.is_(None), Question.figures == [], ~Question.show_original,
                                             Question.verified, Question.reference.is_not(None)).limit(1))  # fmt: skip
        qid = str(q.id)
    r = student.post("/api/ai/explain-question", json={"question_id": qid}).json()
    kinds = Counter(c["kind"] for c in r["citations"])
    assert kinds["formula_sheet"] == 1 and "Formula sheet: " in json.dumps(llm.calls[-1], default=str)
    assert "can contain misprints" in P.EXPLAIN and "can contain misprints" in P.TUTOR  # the model is told to check it against NCERT


def test_the_home_page_counts_only_what_a_test_can_use(anon, student):
    got, chapters = anon.get("/api/public/stats").json(), student.get("/api/chapters").json()
    assert got["from_papers"] == sum(c["pyq_count"] for c in chapters) and got["from_banks"] == sum(c["bank_count"] for c in chapters) > 0
    assert got["questions"] == got["from_papers"] + got["from_banks"] >= got["with_book"]
    with session_scope() as db:
        assert got["total"] == db.scalar(select(func.count()).select_from(Question).where(Question.origin != "ai", Question.deleted_at.is_(None))) > got["questions"]
    assert got["papers"] and got["first_year"] <= got["last_year"] and got["chapters"] == len(chapters)
