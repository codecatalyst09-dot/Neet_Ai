"""Where the time went: slow questions, rushed mistakes, and answers changed from right to wrong."""

import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chapter, MockTest, Question, StudentResponse, TestAttempt

SLOW = 2  # times the pace of the test
RUSHED = 1 / 3


def pace(minutes: int, questions: int) -> int:
    """Seconds per question. An unusually long or short clock must not turn every answer into a slow or a rushed one."""
    return round(min(max(60 * minutes / max(questions, 1), 30), 75))


def tags(correct: list[str], selected: str | None, seconds: int, path: str, changes: int, pace_seconds: int, right: bool | None, dropped: bool = False) -> set[str]:
    out = set()
    if selected is None and seconds == 0:
        return {"unopened"}
    if seconds > SLOW * pace_seconds:
        out.add("slow")
    if dropped:
        return out  # everyone gets the marks, so no choice was a mistake
    if right is False and seconds < RUSHED * pace_seconds:
        out.add("rushed")
    before = path[:-1]
    if not right and any(c in correct for c in before):
        out.add("lost")
    elif right and any(c != "-" and c not in correct for c in before):
        out.add("gained")
    if changes and not path:
        out.add("unknown")  # answered before the order of choices was recorded
    return out


def of_attempt(questions: list[dict], minutes: int, plus: int, minus: int) -> dict:
    """`questions` are the rows of the analysis endpoint. Lists hold question ids, in the order of the test."""
    p = pace(minutes, len(questions))
    ids: dict[str, list[str]] = defaultdict(list)
    seconds = right = marks_lost = 0
    for q in questions:
        for t in tags(q["correct_answers"], q["selected"], q["time_spent_seconds"], q["answer_path"], q["answer_changes"], p, q["is_correct"], q["scoring"] == "dropped"):
            ids[t].append(q["id"])
            if t == "slow":
                seconds += q["time_spent_seconds"]
                right += bool(q["is_correct"])
            elif t == "lost":
                marks_lost += plus - q["marks"]
    return {
        "pace_seconds": p, "slow_over": SLOW * p, "rushed_under": round(RUSHED * p),
        "slow": ids["slow"], "slow_seconds": seconds, "slow_right": right,
        "rushed": ids["rushed"], "rushed_marks": -minus * len(ids["rushed"]),
        "changed_to_wrong": ids["lost"], "changed_to_wrong_marks": marks_lost,
        "changed_to_right": ids["gained"], "changed_to_right_marks": (plus - minus) * len(ids["gained"]),
        "unopened": len(ids["unopened"]), "changes_not_recorded": len(ids["unknown"]),
    }  # fmt: skip


def overall(db: Session, user_id: uuid.UUID) -> dict:
    """The same signals over every finished test, by subject, and the chapters that take longest."""
    rows = db.execute(
        select(StudentResponse, Question.correct_answers, Question.scoring, Question.chapter_id, MockTest.duration_minutes, MockTest.total_questions,
               MockTest.marks_correct, MockTest.marks_wrong)
        .join(TestAttempt, TestAttempt.id == StudentResponse.attempt_id).join(MockTest, MockTest.id == TestAttempt.mock_test_id)
        .join(Question, Question.id == StudentResponse.question_id).where(TestAttempt.user_id == user_id, TestAttempt.status != "in_progress")
    ).all()  # fmt: skip
    chapters = {c.id: c for c in db.scalars(select(Chapter)).unique()}
    keys = ("answered", "slow", "slow_right", "slow_seconds", "rushed", "rushed_marks", "changed_to_wrong", "changed_to_wrong_marks",
            "changed_to_right", "changed_to_right_marks")  # fmt: skip
    subj: dict[str, dict] = defaultdict(lambda: dict.fromkeys(keys, 0))
    slow: dict[int, list[int]] = defaultdict(list)
    unknown = 0
    for r, correct, scoring, cid, minutes, total, plus, minus in rows:
        s = subj[chapters[cid].subject.code]
        t = tags(correct, r.selected, r.time_spent_seconds, r.answer_path, r.answer_changes, pace(minutes, total), r.is_correct, scoring == "dropped")
        s["answered"] += r.selected is not None
        unknown += "unknown" in t
        if "slow" in t:
            s["slow"] += 1
            s["slow_right"] += bool(r.is_correct)
            s["slow_seconds"] += r.time_spent_seconds
            slow[cid].append(r.time_spent_seconds)
        if "rushed" in t:
            s["rushed"] += 1
            s["rushed_marks"] -= minus
        if "lost" in t:
            s["changed_to_wrong"] += 1
            s["changed_to_wrong_marks"] += plus - r.marks
        if "gained" in t:
            s["changed_to_right"] += 1
            s["changed_to_right_marks"] += plus - minus
    longest = sorted(slow.items(), key=lambda x: -sum(x[1]))[:5]
    return {
        "subjects": [{"subject": k} | subj[k] for k in ("physics", "chemistry", "biology") if k in subj],
        "slow_chapters": [{"chapter_id": c, "chapter": chapters[c].name, "subject": chapters[c].subject.code, "questions": len(v), "seconds": sum(v)} for c, v in longest],
        "changes_not_recorded": unknown,
    }  # fmt: skip
