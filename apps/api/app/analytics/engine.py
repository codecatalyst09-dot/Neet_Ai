"""Student analytics, computed only from stored responses."""

import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, lazyload

from app.models import (
    Chapter, ChapterPerformance, MockTest, Question, Result, StudentResponse, SyllabusTopic, SyllabusVersion, TestAttempt,
)
from app.models.base import utcnow

TARGET_SECONDS = 60  # 180 questions in 180 minutes
MIN_RESPONSES = 20  # before observed difficulty replaces the heuristic


def weakness(seen: int, attempted: int, correct: int, low_conf: int, repeated: int, avg_seconds: float | None) -> float:
    """0 (strong) to 1 (weak). Accuracy dominates and is smoothed so that two answers do not decide a chapter."""
    acc = (correct + 2) / (attempted + 4)
    slow = min(max(((avg_seconds or 0) - TARGET_SECONDS) / 120, 0), 1)
    unsure = low_conf / attempted if attempted else 0
    skipped = 1 - attempted / seen if seen else 0
    again = min(repeated / 3, 1)
    return round(0.60 * (1 - acc) + 0.12 * slow + 0.10 * unsure + 0.08 * skipped + 0.10 * again, 4)


def refresh(db: Session, user_id: uuid.UUID) -> None:
    rows = db.execute(
        select(Question.chapter_id, Question.topic_id, StudentResponse.attempt_id, StudentResponse.selected, StudentResponse.is_correct,
               StudentResponse.time_spent_seconds, StudentResponse.low_confidence)
        .join(TestAttempt, TestAttempt.id == StudentResponse.attempt_id).join(Question, Question.id == StudentResponse.question_id)
        .where(TestAttempt.user_id == user_id, TestAttempt.status != "in_progress")
    ).all()  # fmt: skip
    agg: dict[int, Counter] = defaultdict(Counter)
    wrong_in: dict[int, dict[int, set]] = defaultdict(lambda: defaultdict(set))
    for r in rows:
        cid, c = r.chapter_id, agg[r.chapter_id]
        c["seen"] += 1
        if r.selected:
            c["attempted"] += 1
            c["seconds"] += r.time_spent_seconds
            c["correct"] += bool(r.is_correct)
            c["low"] += r.low_confidence
            if r.is_correct is False:
                wrong_in[cid][r.topic_id or 0].add(r.attempt_id)
    new = []
    for cid, c in agg.items():
        avg = c["seconds"] / c["attempted"] if c["attempted"] else None
        repeated = sum(len(a) >= 2 for a in wrong_in[cid].values())  # topics missed in two or more tests
        new.append(dict(user_id=user_id, chapter_id=cid, seen=c["seen"], attempted=c["attempted"], correct=c["correct"], low_confidence=c["low"], repeated_mistakes=repeated,
                    avg_seconds=avg, weakness=weakness(c["seen"], c["attempted"], c["correct"], c["low"], repeated, avg), updated_at=utcnow()))  # fmt: skip
    if new:
        stmt = insert(ChapterPerformance)
        db.execute(stmt.on_conflict_do_update(
            index_elements=["user_id", "chapter_id"], set_={k: stmt.excluded[k] for k in new[0] if k not in ("user_id", "chapter_id")}), new)
    db.flush()
    from app.services import notebook

    notebook.refresh(db, user_id)


def recalibrate(db: Session, question_ids: list[uuid.UUID]) -> int:
    """Replace heuristic difficulty with the observed success rate once enough students have answered."""
    level: dict[uuid.UUID, str] = {}
    for qid, total, right in db.execute(
        select(StudentResponse.question_id, func.count(), func.sum(case((StudentResponse.is_correct, 1), else_=0)))
        .where(StudentResponse.question_id.in_(question_ids), StudentResponse.selected.is_not(None), StudentResponse.is_correct.is_not(None))
        .group_by(StudentResponse.question_id).having(func.count() >= MIN_RESPONSES)
    ):  # fmt: skip
        p = right / total
        level[qid] = "easy" if p > 0.7 else "hard" if p < 0.35 else "medium"
    if level:  # only the few that change are loaded and written, so students submitting together do not wait for each other
        now = db.execute(select(Question.id, Question.difficulty, Question.difficulty_source).where(Question.id.in_(level))).all()
        moved = [q.id for q in now if (q.difficulty, q.difficulty_source) != (level[q.id], "observed")]
        for q in db.scalars(select(Question).where(Question.id.in_(moved)).options(lazyload(Question.options), lazyload(Question.sources))) if moved else ():
            q.difficulty, q.difficulty_source = level[q.id], "observed"
    return len(level)


def _pct(a: int, b: int) -> float | None:
    return round(100 * a / b, 1) if b else None


def _perf_row(p: ChapterPerformance, c: Chapter) -> dict:
    return {
        "chapter_id": c.id, "chapter": c.name, "subject": c.subject.code, "seen": p.seen, "attempted": p.attempted, "correct": p.correct,
        "accuracy": _pct(p.correct, p.attempted), "avg_seconds": round(p.avg_seconds, 1) if p.avg_seconds is not None else None,
        "low_confidence": p.low_confidence, "repeated_mistakes": p.repeated_mistakes, "weakness": p.weakness,
        "enough_data": p.attempted >= 3,
    }  # fmt: skip


def chapter_rows(db: Session, user_id: uuid.UUID) -> list[dict]:
    rows = db.execute(
        select(ChapterPerformance, Chapter).join(Chapter, Chapter.id == ChapterPerformance.chapter_id)
        .where(ChapterPerformance.user_id == user_id).order_by(ChapterPerformance.weakness.desc())
    ).unique()  # fmt: skip
    return [_perf_row(p, c) for p, c in rows]


def recommend(rows: list[dict], tests_taken: int) -> list[dict]:
    """Other useful tests, each with the evidence behind it. The chapters that cost the most marks come from study.py."""
    if not tests_taken:
        return [{"title": "Take a full mock test", "reason": "One full test shows where you stand in every subject.",
                 "config": {"kind": "full", "source": "pyq"}}]  # fmt: skip
    out = []
    solid = [r for r in rows if r["enough_data"] and r["accuracy"] is not None]
    slow = max((r for r in solid if r["accuracy"] >= 60 and (r["avg_seconds"] or 0) > 90), key=lambda r: r["avg_seconds"], default=None)
    if slow:
        out.append({"title": f"{slow['chapter']}: speed drill", "reason": f"Accurate ({slow['accuracy']:.0f}%) but slow: {slow['avg_seconds']:.0f} s per question",
                    "config": {"kind": "chapter", "source": "pyq", "count": 15, "duration_minutes": 13, "chapter_ids": [slow["chapter_id"]]}})  # fmt: skip
    if len(rows) >= 3:
        out.append({"title": "Adaptive test: 45 questions", "reason": "Weighted towards your weakest chapters",
                    "config": {"kind": "adaptive", "source": "pyq", "count": 45}})  # fmt: skip
    out.append({"title": "Full mock test", "reason": "Check your overall progress", "config": {"kind": "full", "source": "pyq"}})
    return out[:4]


def dashboard(db: Session, user_id: uuid.UUID) -> dict:
    results = db.execute(
        select(Result, TestAttempt, MockTest).join(TestAttempt, TestAttempt.id == Result.attempt_id)
        .join(MockTest, MockTest.id == TestAttempt.mock_test_id).where(Result.user_id == user_id).order_by(TestAttempt.submitted_at)
    ).unique().all()  # fmt: skip
    rows = chapter_rows(db, user_id)
    subj: dict[str, Counter] = defaultdict(Counter)
    diff: dict[str, Counter] = defaultdict(Counter)
    pace: dict[str, Counter] = defaultdict(Counter)
    for r, _, _ in results:
        for key, acc in (("subject", subj), ("difficulty", diff)):
            for k, b in r.breakdown[key].items():
                acc[k].update({x: b[x] for x in ("total", "correct", "incorrect", "score", "seconds")})
        for k, b in r.breakdown["pace"].items():
            pace[k].update(b)
    right, wrong = sum(r.correct for r, _, _ in results), sum(r.incorrect for r, _, _ in results)
    percents = [100 * r.score / r.max_score for r, _, _ in results if r.max_score]
    total_chapters = db.scalar(
        select(func.count()).select_from(SyllabusTopic).join(SyllabusVersion, SyllabusVersion.id == SyllabusTopic.version_id)
        .where(SyllabusVersion.is_active, SyllabusTopic.topic_id.is_(None), SyllabusTopic.included)
    ) or 0  # fmt: skip
    seconds = sum(c["seconds"] for c in subj.values())
    full = [r.score for r, _, t in results if t.kind == "full"]
    return {
        "tests_attempted": len(results),
        "average_percent": round(sum(percents) / len(percents), 2) if percents else None,
        "best_percent": round(max(percents), 1) if percents else None,
        "best_full_mock_score": max(full) if full else None,
        "accuracy": _pct(right, right + wrong),
        "questions_answered": right + wrong,
        "average_seconds_per_question": round(seconds / (right + wrong), 1) if right + wrong else None,
        "subjects": [
            {"subject": k, "accuracy": _pct(c["correct"], c["correct"] + c["incorrect"]), "answered": c["correct"] + c["incorrect"],
             "percent": round(100 * c["score"] / (4 * c["total"]), 1) if c["total"] else None,
             "avg_seconds": round(c["seconds"] / n, 1) if (n := c["correct"] + c["incorrect"]) else None}
            for k in ("physics", "chemistry", "biology") if (c := subj.get(k))
        ],
        "difficulty": [{"level": k, "accuracy": _pct(c["correct"], c["correct"] + c["incorrect"]), "answered": c["correct"] + c["incorrect"]}
                       for k in ("easy", "medium", "hard") if (c := diff.get(k))],
        "pace": [{"bucket": k, "answered": c["count"], "accuracy": _pct(c["correct"], c["count"])}
                 for k in ("under_30s", "30_to_60s", "60_to_120s", "over_120s") if (c := pace.get(k))],
        "trend": [{"attempt_id": str(a.id), "title": t.title, "date": a.submitted_at, "percent": round(100 * r.score / r.max_score, 1),
                   "score": r.score, "max_score": r.max_score, "accuracy": r.accuracy, "kind": t.kind} for r, a, t in results[-20:]],
        "weak_chapters": [r for r in rows if r["enough_data"] and (r["accuracy"] or 0) < 70][:6],
        "chapters": rows,
        "progress": {"chapters_practised": sum(r["attempted"] > 0 for r in rows), "chapters_total": total_chapters},
        "recommendations": recommend(rows, len(results)),
        "generated_at": datetime.now(UTC),
    }  # fmt: skip
