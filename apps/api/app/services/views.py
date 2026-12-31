"""JSON shapes for questions. `exam_view` never contains the answer, the solution or a solution link."""

import re

from app.models import Question
from app.rag.retriever import question_citation


def reference_label(ref: dict) -> str:
    if ref["kind"] == "syllabus":
        return f"{ref['book']}, unit {ref['chapter']} {ref['title']}" + (f", p. {ref['page']}" if ref["page"] else "")
    section = f", section {ref['section']}" if ref["section"] else ""
    return f"{ref['book']}, ch. {ref['chapter']} {ref['title']}{section}, p. {ref['page']}"


def _names_an_option(name: str, q: Question) -> bool:
    """Would showing this name during a test point at one of the options?"""
    name = " ".join(re.findall(r"[a-z]+", name.lower()))
    options = (" ".join(re.findall(r"[a-z]+", o.text.lower())) for o in q.options)
    return any(len(o) > 3 and (o in name or name in o) for o in options)


def _place(q: Question, in_test: bool) -> dict:
    """The topic and where to read about it. During a test nothing here may give an option away."""
    ref, topic = q.reference, q.topic.name if q.topic else None
    if in_test and topic and _names_an_option(topic, q):
        topic = None
    return {
        "chapter": q.chapter.name, "topic": topic,
        "reference": ref and {"kind": ref["kind"], "label": reference_label(ref), "heading": None if in_test else ref.get("heading")},
    }  # fmt: skip


def exam_view(q: Question) -> dict:
    figs: dict[str, list[str]] = {}
    for i, f in enumerate(q.figures):
        figs.setdefault(f["slot"], []).append(f"/api/media/questions/{q.id}/figures/{i}")
    return {
        "id": str(q.id), "stem": q.stem, "options": [{"label": o.label, "text": o.text, "figures": figs.get(o.label, [])} for o in q.options],
        "figures": figs.get("stem", []), "type": q.question_type, "origin": q.origin,
    } | _place(q, in_test=True)  # fmt: skip


def review_view(q: Question) -> dict:
    return exam_view(q) | _place(q, in_test=False) | {
        "public_id": q.public_id, "correct_answers": q.correct_answers, "scoring": q.scoring, "answer_source": q.answer_source,
        "solution": q.solution, "solution_source": q.solution_source, "difficulty": q.difficulty, "difficulty_source": q.difficulty_source,
        "chapter_id": q.chapter_id,
        "subject": q.chapter.subject.code, "source": question_citation(q), "verified": q.verified, "quality": q.quality,
    }  # fmt: skip


def admin_view(q: Question) -> dict:
    """Only administrators see the page of the source paper, to check the typed text against it."""
    return review_view(q) | {
        "show_original": q.show_original, "original_url": f"/api/media/questions/{q.id}/original" if q.crops else None,
        "status": q.status, "exam": q.exam, "year": q.year, "paper_code": q.paper_code, "number": q.number, "topic_id": q.topic_id,
        "parse_issues": q.parse_issues, "duplicate_of": str(q.duplicate_of) if q.duplicate_of else None, "updated_at": q.updated_at,
    }  # fmt: skip
