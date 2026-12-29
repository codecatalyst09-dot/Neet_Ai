from fastapi import APIRouter
from sqlalchemy import func, select

from app.core.security import DB
from app.models import Question, SyllabusTopic, SyllabusVersion

router = APIRouter(prefix="/api/public", tags=["public"])


@router.get("/stats")
def stats(db: DB) -> dict:
    """Size of the question bank for the landing page. Counts only; no questions, no accounts."""
    live = (Question.origin == "pyq", Question.status == "approved", Question.deleted_at.is_(None), Question.duplicate_of.is_(None))
    n, first, last = db.execute(select(func.count(), func.min(Question.year), func.max(Question.year)).where(*live)).one()
    papers = db.scalar(select(func.count()).select_from(select(Question.exam, Question.year, Question.paper_code).where(*live).distinct().subquery()))
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    chapters = db.scalar(
        select(func.count()).select_from(SyllabusTopic).where(SyllabusTopic.version_id == v.id, SyllabusTopic.topic_id.is_(None), SyllabusTopic.included)
    ) if v else 0  # fmt: skip
    return {"questions": n, "papers": papers, "first_year": first, "last_year": last, "chapters": chapters, "syllabus": v.code if v else None}
