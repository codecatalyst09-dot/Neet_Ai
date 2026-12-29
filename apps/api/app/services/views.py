"""JSON shapes for questions. `exam_view` never contains the answer, the solution or a solution link."""

from app.models import Question
from app.rag.retriever import question_citation


def exam_view(q: Question) -> dict:
    figs: dict[str, list[str]] = {}
    for i, f in enumerate(q.figures):
        figs.setdefault(f["slot"], []).append(f"/api/media/questions/{q.id}/figures/{i}")
    return {
        "id": str(q.id), "stem": q.stem, "options": [{"label": o.label, "text": o.text, "figures": figs.get(o.label, [])} for o in q.options],
        "figures": figs.get("stem", []), "type": q.question_type, "origin": q.origin, "show_original": q.show_original,
        "original_url": f"/api/media/questions/{q.id}/original" if q.crops else None,
    }  # fmt: skip


def review_view(q: Question) -> dict:
    return exam_view(q) | {
        "public_id": q.public_id, "correct_answers": q.correct_answers, "scoring": q.scoring, "answer_source": q.answer_source,
        "solution": q.solution, "solution_source": q.solution_source, "difficulty": q.difficulty, "difficulty_source": q.difficulty_source,
        "chapter_id": q.chapter_id, "chapter": q.chapter.name, "topic": q.topic.name if q.topic else None,
        "subject": q.chapter.subject.code, "source": question_citation(q), "verified": q.verified, "quality": q.quality,
    }  # fmt: skip


def admin_view(q: Question) -> dict:
    return review_view(q) | {
        "status": q.status, "exam": q.exam, "year": q.year, "paper_code": q.paper_code, "number": q.number, "topic_id": q.topic_id,
        "parse_issues": q.parse_issues, "duplicate_of": str(q.duplicate_of) if q.duplicate_of else None, "updated_at": q.updated_at,
    }  # fmt: skip
