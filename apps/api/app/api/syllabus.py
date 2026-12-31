import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from app.agents import pattern
from app.core.security import DB, CurrentUser
from app.models import (
    Chapter, Document, KnowledgeChunk, Question, QuestionEligibility, Subject, SyllabusExclusion, SyllabusTopic, SyllabusUnit, SyllabusVersion, Topic,
)
from app.services.tutor import active_version

router = APIRouter(prefix="/api", tags=["syllabus"])


def pick_version(db: DB, version_id: uuid.UUID | None) -> SyllabusVersion:
    if version_id is None:
        return active_version(db)
    v = db.get(SyllabusVersion, version_id)
    if v is None:
        raise HTTPException(404, "Syllabus version not found")
    return v


def version_out(v: SyllabusVersion) -> dict:
    return {"id": str(v.id), "code": v.code, "title": v.title, "exam_year": v.exam_year, "issued_on": v.issued_on,
            "reference": v.reference, "pattern": v.pattern, "is_active": v.is_active}  # fmt: skip


@router.get("/syllabus")
def syllabus(user: CurrentUser, db: DB, version_id: uuid.UUID | None = None) -> dict:
    """The selected syllabus: official units with the chapters mapped to each, and what the version leaves out."""
    v = pick_version(db, version_id)
    rows = db.execute(
        select(SyllabusTopic, Chapter).join(Chapter, Chapter.id == SyllabusTopic.chapter_id)
        .where(SyllabusTopic.version_id == v.id, SyllabusTopic.topic_id.is_(None)).order_by(Chapter.position)
    ).unique().all()  # fmt: skip
    by_unit: dict[int | None, list[dict]] = {}
    for st, c in rows:
        by_unit.setdefault(st.unit_id, []).append({"id": c.id, "name": c.name, "included": st.included, "note": st.note})
    for uid, c in db.execute(  # units covered by some topics of a chapter that belongs to another unit
        select(SyllabusTopic.unit_id, Chapter).join(Chapter, Chapter.id == SyllabusTopic.chapter_id).distinct(SyllabusTopic.unit_id, Chapter.id)
        .where(SyllabusTopic.version_id == v.id, SyllabusTopic.topic_id.is_not(None), SyllabusTopic.included, SyllabusTopic.unit_id.is_not(None))
    ).unique():  # fmt: skip
        if all(x["id"] != c.id for x in by_unit.get(uid, [])):
            by_unit.setdefault(uid, []).append({"id": c.id, "name": c.name, "included": True, "note": ""})
    names = {s.id: s.code for s in db.scalars(select(Subject))}
    units = db.scalars(select(SyllabusUnit).where(SyllabusUnit.version_id == v.id).order_by(SyllabusUnit.subject_id, SyllabusUnit.number))
    return {
        "version": version_out(v),
        "versions": [version_out(x) for x in db.scalars(select(SyllabusVersion).order_by(SyllabusVersion.exam_year.desc()))],
        "units": [{"id": u.id, "subject": names[u.subject_id], "number": u.number, "title": u.title, "official_text": u.official_text,
                   "page": u.source_page, "chapters": by_unit.get(u.id, [])} for u in units],
        "left_out": {
            "chapters": [{"name": c.name, "subject": c.subject.code, "reason": st.note} for st, c in rows if not st.included],
            "subtopics": list(db.scalars(select(SyllabusExclusion.label).where(SyllabusExclusion.version_id == v.id, SyllabusExclusion.is_enabled))),
        },
    }  # fmt: skip


@router.get("/pattern")
def paper_pattern(user: CurrentUser, db: DB) -> dict:
    """What recent papers look like: questions per chapter, kinds of question and difficulty. Full mocks follow it."""
    return pattern.report(db, active_version(db))


@router.get("/subjects")
def subjects(user: CurrentUser, db: DB) -> list[dict]:
    v = active_version(db)
    n = dict(db.execute(
        select(Question.subject_id, func.count()).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(QuestionEligibility.version_id == v.id, QuestionEligibility.eligible, Question.status == "approved",
               Question.deleted_at.is_(None), Question.duplicate_of.is_(None)).group_by(Question.subject_id)
    ).all())  # fmt: skip
    return [{"id": s.id, "code": s.code, "name": s.name, "questions": n.get(s.id, 0)} for s in db.scalars(select(Subject).order_by(Subject.position))]


@router.get("/chapters")
def chapters(user: CurrentUser, db: DB, subject: str | None = None, version_id: uuid.UUID | None = None, include_excluded: bool = False) -> list[dict]:
    """Chapters of the syllabus with the number of verified questions available for each."""
    v = pick_version(db, version_id)
    counts: dict[int, dict] = {}
    for cid, origin, n in db.execute(
        select(Question.chapter_id, Question.origin, func.count()).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(QuestionEligibility.version_id == v.id, QuestionEligibility.eligible, Question.status == "approved", Question.verified,
               Question.scoring == "normal", Question.deleted_at.is_(None), Question.duplicate_of.is_(None))
        .group_by(Question.chapter_id, Question.origin)
    ):  # fmt: skip
        counts.setdefault(cid, {})[origin] = n
    q = (
        select(Chapter, SyllabusTopic.included).join(SyllabusTopic, SyllabusTopic.chapter_id == Chapter.id)
        .join(Subject, Subject.id == Chapter.subject_id).where(SyllabusTopic.version_id == v.id, SyllabusTopic.topic_id.is_(None))
        .order_by(Subject.position, Chapter.position)
    )  # fmt: skip
    if subject:
        q = q.where(Subject.code == subject)
    if not include_excluded:
        q = q.where(SyllabusTopic.included)
    return [
        {"id": c.id, "name": c.name, "slug": c.slug, "subject": c.subject.code, "section": c.section, "class_level": c.class_level,
         "included": inc, "pyq_count": counts.get(c.id, {}).get("pyq", 0),
         "bank_count": counts.get(c.id, {}).get("bank", 0), "ai_count": counts.get(c.id, {}).get("ai", 0)}
        for c, inc in db.execute(q).unique()
    ]  # fmt: skip


@router.get("/topics")
def topics(chapter_id: int, user: CurrentUser, db: DB, version_id: uuid.UUID | None = None) -> list[dict]:
    v = pick_version(db, version_id)
    n = {t: (every, bank) for t, every, bank in db.execute(
        select(Question.topic_id, func.count(), func.count().filter(Question.origin == "bank")).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(Question.chapter_id == chapter_id, QuestionEligibility.version_id == v.id, QuestionEligibility.eligible,
               Question.status == "approved", Question.verified, Question.deleted_at.is_(None), Question.duplicate_of.is_(None))
        .group_by(Question.topic_id)
    )}  # fmt: skip
    rows = db.execute(
        select(Topic, SyllabusTopic.included, SyllabusTopic.note).join(SyllabusTopic, SyllabusTopic.topic_id == Topic.id)
        .where(Topic.chapter_id == chapter_id, SyllabusTopic.version_id == v.id).order_by(Topic.position)
    )  # fmt: skip
    return [{"id": t.id, "name": t.name, "included": inc, "note": note, "question_count": n.get(t.id, (0, 0))[0], "bank_count": n.get(t.id, (0, 0))[1]} for t, inc, note in rows]


@router.get("/question-bank")
def question_bank(user: CurrentUser, db: DB) -> list[dict]:
    """The coaching question bank by syllabus chapter, with the syllabus unit, the NCERT chapters and the formula sheets that cover each."""
    v = active_version(db)
    ok = QuestionEligibility.eligible
    counts = {cid: n for cid, *n in db.execute(
        select(Question.chapter_id, func.count(), func.count().filter(ok & Question.verified & Question.duplicate_of.is_(None)),
               func.count().filter(ok & Question.duplicate_of.is_not(None)), func.count().filter(~ok),
               func.count().filter(ok & ~Question.verified & Question.duplicate_of.is_(None)))
        .join(QuestionEligibility, (QuestionEligibility.question_id == Question.id) & (QuestionEligibility.version_id == v.id))
        .where(Question.origin == "bank", Question.status == "approved", Question.deleted_at.is_(None))
        .group_by(Question.chapter_id)
    )}  # fmt: skip
    found = db.scalars(select(Chapter).join(Subject, Subject.id == Chapter.subject_id).where(Chapter.id.in_(counts)).order_by(Subject.position, Chapter.position)).unique()
    units = {cid: {"number": n, "title": t} for cid, n, t in db.execute(
        select(SyllabusTopic.chapter_id, SyllabusUnit.number, SyllabusUnit.title).join(SyllabusUnit, SyllabusUnit.id == SyllabusTopic.unit_id)
        .where(SyllabusTopic.version_id == v.id, SyllabusTopic.topic_id.is_(None))
    )}  # fmt: skip
    ref = Question.reference
    books: dict[int, list[str]] = {}
    taught = db.execute(
        select(Question.chapter_id, ref["book"].astext, ref["chapter"].astext, ref["title"].astext).distinct()
        .where(Question.origin == "bank", ref["kind"].astext == "book", Question.deleted_at.is_(None))
    ).all()  # fmt: skip
    for cid, book, n, title in sorted(taught, key=lambda r: (r[1], int(r[2]) if r[2].isdigit() else 0, r[3])):
        books.setdefault(cid, []).append(f"{book}, ch. {n} {title}")
    sheets: dict[int, list[str]] = {}
    for cid, title in db.execute(
        select(KnowledgeChunk.chapter_id, Document.title).join(Document, Document.id == KnowledgeChunk.document_id)
        .where(Document.kind == "formula_sheet", Document.deleted_at.is_(None), KnowledgeChunk.in_syllabus).distinct().order_by(Document.title)
    ):  # fmt: skip
        sheets.setdefault(cid, []).append(title)
    return [
        {"id": c.id, "name": c.name, "subject": c.subject.code, "unit": units.get(c.id), "books": books.get(c.id, []), "sheets": sheets.get(c.id, []),
         "questions": n, "usable": usable, "repeats": repeats, "outside": outside, "unverified": unverified}
        for c in found for n, usable, repeats, outside, unverified in (counts[c.id],)
    ]  # fmt: skip


@router.get("/papers")
def papers(user: CurrentUser, db: DB) -> list[dict]:
    """Previous-year papers in the bank, and how many of their questions the active syllabus still covers."""
    v = active_version(db)
    rows = db.execute(
        select(Question.exam, Question.year, Question.paper_code, func.count(),
               func.count().filter(QuestionEligibility.eligible & Question.verified))
        .join(QuestionEligibility, (QuestionEligibility.question_id == Question.id) & (QuestionEligibility.version_id == v.id))
        .where(Question.origin == "pyq", Question.status == "approved", Question.deleted_at.is_(None))
        .group_by(Question.exam, Question.year, Question.paper_code).order_by(Question.year.desc(), Question.paper_code)
    )  # fmt: skip
    return [{"exam": e, "year": y, "paper_code": c, "questions": n, "eligible": k} for e, y, c, n, k in rows]
