"""What recent papers look like: chapters, kinds of question and difficulty. Counted from the bank, never assumed."""

from collections import Counter, defaultdict

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app.models import Chapter, Question, QuestionEligibility, Subject, SyllabusVersion

YEARS = 3  # NEET changed a lot: statement and matching questions were rare before 2021, so only the newest years count
TYPES = ("conceptual", "numerical", "statements", "match", "assertion_reason", "diagram")
LEVELS = ("easy", "medium", "hard")


MIN_PAPER = 90  # approved questions, half a paper


def whole_papers():
    """Condition: the question belongs to a paper that is approved at least by half. A paper that was just uploaded, or of which only a
    few questions are approved so far, says nothing about the pattern, and as the newest one it would outweigh all the others."""
    paper = (Question.exam, Question.year, Question.paper_code)
    return tuple_(*paper).in_(
        select(*paper).where(Question.origin == "pyq", Question.status == "approved", Question.deleted_at.is_(None))
        .group_by(*paper).having(func.count() >= MIN_PAPER)
    )  # fmt: skip


def _rows(db: Session, version: SyllabusVersion) -> list:
    """Every printed question of the active bank that the syllabus still covers. Repeats count: they were asked twice."""
    return db.execute(
        select(Subject.code.label("subject"), Question.chapter_id, Question.exam, Question.year, Question.paper_code,
               Question.question_type.label("type"), Question.difficulty)
        .join(Subject, Subject.id == Question.subject_id)
        .join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(Question.origin == "pyq", Question.status == "approved", Question.deleted_at.is_(None), whole_papers(),
               QuestionEligibility.version_id == version.id, QuestionEligibility.eligible)
    ).all()  # fmt: skip


def _shares(counts: Counter, keys: tuple) -> dict[str, float]:
    n = sum(counts.values())
    return {k: counts[k] / n for k in keys if counts[k]} if n else {}


def recent(db: Session, version: SyllabusVersion, rows: list | None = None) -> dict:
    """subject -> {types, levels} as shares of 1, from the newest YEARS exam years."""
    rows = rows if rows is not None else _rows(db, version)
    latest = max((r.year for r in rows), default=0)
    types, levels, papers = defaultdict(Counter), defaultdict(Counter), set()
    for r in rows:
        if r.year > latest - YEARS:
            types[r.subject][r.type] += 1
            levels[r.subject][r.difficulty] += 1
            papers.add((r.exam, r.year, r.paper_code))
    return {
        "years": sorted({p[1] for p in papers}), "papers": len(papers),
        "subjects": {s: {"types": _shares(types[s], TYPES), "levels": _shares(levels[s], LEVELS)} for s in types},
    }  # fmt: skip


def report(db: Session, version: SyllabusVersion) -> dict:
    """The analysis shown to students, with the number of questions per chapter a full mock is built from."""
    from .blueprint import chapter_weights, eligible_chapters

    rows = _rows(db, version)
    now = recent(db, version, rows)
    latest = max((r.year for r in rows), default=0)
    span = list(range(latest - 4, latest + 1))
    papers: dict[int, set] = defaultdict(set)
    per_chapter: dict[int, Counter] = defaultdict(Counter)
    before: dict[str, Counter] = defaultdict(Counter)
    total: Counter = Counter()
    for r in rows:
        papers[r.year].add((r.exam, r.paper_code))
        per_chapter[r.chapter_id][r.year] += 1
        total[r.chapter_id] += 1
        if r.year < 2019:
            before[r.subject][r.type] += 1
    chapters: dict[int, Chapter] = eligible_chapters(db, version)
    weights = chapter_weights(db, version, chapters)
    out = []
    for sec in version.pattern["sections"]:
        mine = [c for c in chapters.values() if c.subject.code == sec["subject"]]
        s = sum(weights[c.id] for c in mine)
        mix = now["subjects"].get(sec["subject"], {"types": {}, "levels": {}})
        out.append({
            "subject": sec["subject"], "count": sec["count"], "types": mix["types"], "levels": mix["levels"],
            "types_before_2019": _shares(before[sec["subject"]], TYPES),
            "chapters": sorted(({
                "id": c.id, "name": c.name, "expected": round(sec["count"] * weights[c.id] / s, 1), "bank": total[c.id],
                "per_paper": [round(per_chapter[c.id][y] / len(papers[y]), 1) if papers[y] else None for y in span],
            } for c in mine), key=lambda x: -x["expected"]),
        })  # fmt: skip
    return {"years": now["years"], "papers": now["papers"], "span": span, "sections": out}
