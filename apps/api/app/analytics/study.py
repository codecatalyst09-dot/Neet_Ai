"""What to study next: the three chapters that cost the most marks in a full paper, the pages that teach what was missed, and a short test."""

import uuid
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import pattern
from app.models import KnowledgeChunk, MockTest, Question, QuestionEligibility, StudentResponse, SyllabusVersion, TestAttempt

LATEST = 30  # older answers say little about what the student knows today
ENOUGH = 2  # one full mock has about two questions from a chapter
PRIOR = 3  # this many questions at the student's average, so that three unlucky answers do not outrank a real weakness
QUESTIONS = 10
SECTIONS = 4


def study_next(db: Session, user_id: uuid.UUID, version: SyllabusVersion, top: int = 3) -> list[dict]:
    rows = db.execute(
        select(Question.chapter_id, Question.reference, StudentResponse.selected, StudentResponse.marks, MockTest.marks_correct)
        .join(StudentResponse, StudentResponse.question_id == Question.id).join(TestAttempt, TestAttempt.id == StudentResponse.attempt_id)
        .join(MockTest, MockTest.id == TestAttempt.mock_test_id).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(TestAttempt.user_id == user_id, TestAttempt.status != "in_progress", QuestionEligibility.version_id == version.id, QuestionEligibility.eligible,
               StudentResponse.selected.is_not(None) | (StudentResponse.time_spent_seconds > 0))  # a question never opened says nothing about the chapter
        .order_by(TestAttempt.submitted_at.desc(), StudentResponse.question_id)
    ).all()  # fmt: skip
    seen: dict[int, list] = defaultdict(list)
    for r in rows:
        if len(seen[r.chapter_id]) < LATEST:
            seen[r.chapter_id].append((r.marks_correct - (r.marks or 0), r))
    total = sum(len(v) for v in seen.values())
    if not total:
        return []
    usual = sum(lost for v in seen.values() for lost, _ in v) / total
    info = {c["id"]: c | {"subject": s["subject"]} for s in pattern.report(db, version)["sections"] for c in s["chapters"]}
    ranked = []
    for cid, v in seen.items():
        lost = sum(x for x, _ in v)
        if cid in info and len(v) >= ENOUGH and lost > 0:
            ranked.append((info[cid]["expected"] * (lost + PRIOR * usual) / (len(v) + PRIOR), cid, lost, v))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    out = []
    for per_paper, cid, lost, v in ranked[:top]:
        out.append({
            "chapter_id": cid, "chapter": info[cid]["name"], "subject": info[cid]["subject"], "marks_per_paper": round(per_paper),
            "marks_lost": lost, "questions": len(v), "wrong": sum(r.selected is not None and x > 0 for x, r in v),
            "skipped": sum(r.selected is None and x > 0 for x, r in v), "expected_questions": info[cid]["expected"],
            "read": _sections(db, [(x, r.reference) for x, r in v if x > 0 and r.reference]),
            "config": {"kind": "chapter", "source": "pyq", "count": min(QUESTIONS, info[cid]["bank"]), "chapter_ids": [cid], "title": f"{info[cid]['name']}: short test"},
        })  # fmt: skip
    return out


def _sections(db: Session, lost: list[tuple[int, dict]]) -> list[dict]:
    """The book sections behind the lost marks, the costliest first, with every page of each section."""
    groups: dict[tuple, dict] = {}
    for marks, ref in lost:
        g = groups.setdefault((ref["kind"], ref["book"], ref["chapter"], ref.get("section") or ""), {"marks": 0, "ref": ref, "pages": set()})
        g["marks"] += marks
        if ref["page"]:
            g["pages"].add(ref["page"])
    out = []
    for g in sorted(groups.values(), key=lambda g: (g["ref"]["kind"] != "book", -g["marks"], g["ref"]["page"] or 0))[:SECTIONS]:
        ref, pages = g["ref"], g["pages"]
        first, last = (min(pages), max(pages)) if pages else (None, None)
        chunk = db.get(KnowledgeChunk, uuid.UUID(ref["chunk_id"])) if ref.get("chunk_id") else None
        if chunk:
            first, last = db.execute(
                select(func.min(KnowledgeChunk.page), func.max(KnowledgeChunk.page))
                .where(KnowledgeChunk.document_id == chunk.document_id, KnowledgeChunk.section == chunk.section)
            ).one()  # fmt: skip
        out.append({"kind": ref["kind"], "book": ref["book"], "chapter": ref["chapter"], "title": ref["title"], "section": ref.get("section") or "",
                    "heading": ref.get("heading"), "first_page": first, "last_page": last, "marks": g["marks"]})  # fmt: skip
    return out
