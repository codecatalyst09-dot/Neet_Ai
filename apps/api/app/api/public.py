from fastapi import APIRouter
from sqlalchemy import func, select

from app.core.security import DB
from app.models import Document, Question, QuestionEligibility, SyllabusTopic, SyllabusVersion

router = APIRouter(prefix="/api/public", tags=["public"])


@router.get("/stats")
def stats(db: DB) -> dict:
    """Size of the question collection for the landing page. Counts only; no questions, no accounts."""
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    live = (Question.status == "approved", Question.deleted_at.is_(None), Question.duplicate_of.is_(None))
    # the same rule as picking questions for a test, so the page never promises one that a test cannot use
    usable = (*live, Question.verified, Question.scoring == "normal", QuestionEligibility.version_id == (v.id if v else None), QuestionEligibility.eligible)
    in_book = func.count().filter(Question.reference["kind"].astext == "book")
    rows = db.execute(
        select(Question.origin, func.count(), in_book)
        .join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(*usable, Question.origin.in_(("pyq", "bank"))).group_by(Question.origin)
    ).all()  # fmt: skip
    count = {origin: n for origin, n, _ in rows}
    total = db.scalar(select(func.count()).select_from(Question).where(Question.origin.in_(("pyq", "bank")), Question.deleted_at.is_(None)))
    past = (*live, Question.origin == "pyq")
    first, last = db.execute(select(func.min(Question.year), func.max(Question.year)).where(*past)).one()
    papers = db.scalar(select(func.count()).select_from(select(Question.exam, Question.year, Question.paper_code).where(*past).distinct().subquery()))
    sheets = db.scalar(select(func.count()).select_from(Document).where(Document.kind == "formula_sheet", Document.deleted_at.is_(None)))
    chapters = db.scalar(
        select(func.count()).select_from(SyllabusTopic).where(SyllabusTopic.version_id == v.id, SyllabusTopic.topic_id.is_(None), SyllabusTopic.included)
    ) if v else 0  # fmt: skip
    return {
        "total": total,  # everything read from the papers and banks, repeats included
        "questions": sum(count.values()), "from_papers": count.get("pyq", 0), "from_banks": count.get("bank", 0),
        "with_book": sum(b for *_, b in rows), "formula_sheets": sheets, "papers": papers, "first_year": first, "last_year": last,
        "chapters": chapters, "syllabus": v.code if v else None,
    }  # fmt: skip
