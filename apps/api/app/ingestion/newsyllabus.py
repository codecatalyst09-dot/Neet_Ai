"""Prepares next year's syllabus from its official PDF.

The new version starts as a copy of the active one with the new official text. Every difference goes on a checklist. The rule is
strict in one direction: what disappeared from the official text is left out at once, but nothing that was left out comes back,
and the version cannot be made active, until a person has checked each changed unit.
"""

import re
import uuid
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chapter, Question, QuestionEligibility, Subject, SyllabusExclusion, SyllabusTopic, SyllabusUnit, SyllabusVersion, Topic
from app.rag.store import STOP, _stem

from .syllabus import parse_units
from .textnorm import tokens

SUBJECTS = ("physics", "chemistry", "biology")
FILLER = STOP | set("its their other basic elementary idea ideas concept concepts simple general introduction application applications types type use uses".split())


class SyllabusProblem(Exception):
    """The PDF cannot be used. The message is shown to the administrator."""


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _stems(text: str) -> list[str]:
    return [_stem(w) for w in tokens(text) if w not in FILLER and len(w) > 1]


def phrases(text: str) -> list[str]:
    """The items of a unit. Line breaks inside an item do not matter."""
    parts = re.split(r"[,;:.()\u2022]|\s[-\u2013\u2014]\s", re.sub(r"\s+", " ", text))
    return [p.strip() for p in parts if len(_squash(p)) > 2]


def difference(old: str, new: str) -> tuple[list[str], list[str]]:
    """(removed, added) items. Moving an item or changing its punctuation is not a difference."""
    def count(p: str, text: str) -> int:
        return len(re.findall(rf"(?<= ){re.escape(_squash(p))}(?= )", f" {_squash(text)} "))

    def lost(x: str, y: str) -> list[str]:
        """Items of x that y has fewer times. Counting matters: "electric field" is still inside "electric field lines"."""
        out: dict[str, str] = {}
        for p in sorted(phrases(x), key=len, reverse=True):
            inside = sum(count(p, q) for k, q in out.items() if k != _squash(p))  # already explained by a longer item
            if count(p, x) - count(p, y) > inside:
                out.setdefault(_squash(p), p)
        return [p for p in dict.fromkeys(phrases(x)) if out.get(_squash(p)) == p]

    return lost(old, new), lost(new, old)


def match_units(old: list[dict], new: list[dict]) -> list[tuple[dict | None, dict | None]]:
    """Pairs units by title, then by number and text, so that renumbering is not read as removal."""
    pairs, left = [], list(new)

    def alike(a: str, b: str) -> float:
        return SequenceMatcher(None, _squash(a), _squash(b)).ratio()

    waiting = []
    for o in old:
        best = max((n for n in left if n["subject"] == o["subject"]), key=lambda n: (alike(o["title"], n["title"]), n["number"] == o["number"]), default=None)
        if best and alike(o["title"], best["title"]) >= 0.75:
            left.remove(best)
            pairs.append((o, best))
        else:
            waiting.append(o)
    for o in waiting:
        best = next((n for n in left if (n["subject"], n["number"]) == (o["subject"], o["number"]) and alike(o["text"], n["text"]) >= 0.4), None)
        if best:
            left.remove(best)
        pairs.append((o, best))
    order = {id(o): i for i, o in enumerate(old)}
    return sorted(pairs, key=lambda p: order[id(p[0])]) + [(None, n) for n in left]


def read(pdf: Path, old: list[dict]) -> list[dict]:
    units = [u for u in parse_units(pdf) if u["text"]]
    if missing := [s for s in SUBJECTS if not any(u["subject"] == s for u in units)]:
        raise SyllabusProblem(f"No units were found for {', '.join(missing)}. Use the official NEET (UG) syllabus PDF with selectable text, not a scan or a coaching website's copy.")
    if repeats := [k for k, n in Counter((u["subject"], u["number"]) for u in units).items() if n > 1]:
        raise SyllabusProblem(f"Unit {repeats[0][1]} of {repeats[0][0]} appears more than once, so this file cannot be read safely.")
    kept = sum(o is not None and n is not None for o, n in match_units(old, units))
    if kept < 0.6 * len(old):
        raise SyllabusProblem(f"Only {kept} of the {len(old)} units of the current syllabus were recognised in this file. It does not look like a NEET (UG) syllabus.")
    return units


def years_named(pdf: Path) -> set[int]:
    from app.core.pdf import pymupdf

    with pymupdf.open(stream=Path(pdf).read_bytes(), filetype="pdf") as doc:
        text = " ".join(p.get_text() for p in doc)
    return {int(y) for y in re.findall(r"NEET[^.]{0,40}?\b(20\d\d)\b", text)}


def copy_version(db: Session, src: SyllabusVersion, code: str, title: str, year: int, reference: str) -> SyllabusVersion:
    """An inactive copy with the same units, chapters, topics and rules."""
    v = SyllabusVersion(code=code, title=title, exam_year=year, pattern=src.pattern, excluded_questions=src.excluded_questions, reference=reference, review=[])
    db.add(v)
    db.flush()
    units = {}
    for u in db.scalars(select(SyllabusUnit).where(SyllabusUnit.version_id == src.id)):
        units[u.id] = SyllabusUnit(version_id=v.id, subject_id=u.subject_id, number=u.number, title=u.title, official_text=u.official_text, source_page=u.source_page)
        db.add(units[u.id])
    db.flush()
    for s in db.scalars(select(SyllabusTopic).where(SyllabusTopic.version_id == src.id)).all():
        db.add(SyllabusTopic(version_id=v.id, chapter_id=s.chapter_id, topic_id=s.topic_id, unit_id=units[s.unit_id].id if s.unit_id else None, included=s.included, note=s.note))
    for e in db.scalars(select(SyllabusExclusion).where(SyllabusExclusion.version_id == src.id)).all():
        db.add(SyllabusExclusion(version_id=v.id, label=e.label, chapter_ids=e.chapter_ids, pattern=e.pattern, absent_terms=e.absent_terms, is_enabled=e.is_enabled))
    db.flush()
    return v


def prepare(db: Session, src: SyllabusVersion, pdf: Path, document_id: uuid.UUID, code: str, title: str, year: int, filename: str) -> SyllabusVersion:
    """Copy the active syllabus, put the new official text in it, and list what a person must check."""
    subjects = {s.id: s.code for s in db.scalars(select(Subject))}
    old = [
        {"id": u.id, "subject": subjects[u.subject_id], "number": u.number, "title": u.title, "text": u.official_text}
        for u in db.scalars(select(SyllabusUnit).where(SyllabusUnit.version_id == src.id).order_by(SyllabusUnit.subject_id, SyllabusUnit.number))
    ]
    new = read(pdf, old)
    v = copy_version(db, src, code, title, year, f"Loaded from {filename}"[:120])
    v.document_id = document_id
    mine = {(subjects[u.subject_id], u.number): u for u in db.scalars(select(SyllabusUnit).where(SyllabusUnit.version_id == v.id))}
    pairs = match_units(old, new)
    for i, u in enumerate(mine.values()):
        u.number = 1000 + i  # two units may swap numbers, and a number is unique
    db.flush()
    checklist = []
    for o, n in pairs:
        if o is None:
            u = SyllabusUnit(version_id=v.id, subject_id=next(k for k, c in subjects.items() if c == n["subject"]), number=n["number"], title=n["title"],
                             official_text=n["text"], source_page=n["page"])  # fmt: skip
            db.add(u)
            item = _item("new", n, [], phrases(n["text"]))
        else:
            u = mine[o["subject"], o["number"]]
            if n is None:
                item = _item("gone", o, phrases(o["text"]), [])
                _leave_out_unit(db, v, u, title)
                db.delete(u)
            else:
                removed, added = difference(o["text"], n["text"])
                u.number, u.title, u.official_text, u.source_page = n["number"], n["title"], n["text"], n["page"]
                if not removed and not added:
                    continue
                item = _item("changed", n, removed, added)
                item |= _leave_out_removed(db, v, u, o["text"], removed, title)
        item["back"] = _may_be_back(db, v, item["added"], n["subject"] if n else "")
        checklist.append(item)
        db.flush()
    v.review = [c | {"id": i} for i, c in enumerate(checklist)]
    db.flush()
    return v


def _item(status: str, unit: dict, removed: list[str], added: list[str]) -> dict:
    return {"status": status, "subject": unit["subject"], "number": unit["number"], "title": unit["title"], "removed": removed, "added": added,
            "topics": [], "rules": [], "back": [], "checked": False}  # fmt: skip


def _entries(db: Session, v: SyllabusVersion, unit: SyllabusUnit) -> list[tuple[SyllabusTopic, Topic | None]]:
    return list(db.execute(
        select(SyllabusTopic, Topic).outerjoin(Topic, Topic.id == SyllabusTopic.topic_id)
        .where(SyllabusTopic.version_id == v.id, SyllabusTopic.unit_id == unit.id).order_by(SyllabusTopic.id)
    ).unique())  # fmt: skip


def _leave_out_unit(db: Session, v: SyllabusVersion, unit: SyllabusUnit, title: str) -> None:
    for entry, _ in _entries(db, v, unit):
        entry.unit_id = None
        if entry.included:
            entry.included, entry.note = False, f"Its unit is no longer in the {title}"[:300]
    db.flush()


def _leave_out_removed(db: Session, v: SyllabusVersion, unit: SyllabusUnit, old_text: str, removed: list[str], title: str) -> dict:
    """Topics and rules touched by removed items. A topic is left out when its own words are gone from the unit."""
    before, now = set(_stems(old_text)), set(_stems(unit.official_text + " " + unit.title))
    gone = [(p, set(_stems(p))) for p in removed]
    topics, chapters = [], set()
    for entry, topic in _entries(db, v, unit):
        chapters.add(entry.chapter_id)
        words = set(_stems(topic.name)) if topic else set()
        if not words or not entry.included:
            continue
        touched = any(len(words & w) >= max(1, len(words) / 2) for _, w in gone)
        dropped = touched and len(words & now) <= len(words) / 2 and len(words & now) < len(words & before)
        if dropped:
            entry.included, entry.note = False, f"Removed from the {title}"[:300]
        if touched:
            topics.append({"entry_id": entry.id, "name": topic.name, "left_out": dropped})
    rules = []
    for phrase, words in gone:
        # an item with a word the unit no longer uses becomes a rule, so that past questions about it stay out of tests
        parts = [w for w in tokens(phrase) if w not in FILLER and len(w) > 2]
        if not (words - now) or not 1 <= len(parts) <= 5:
            continue
        rule = SyllabusExclusion(version_id=v.id, label=phrase[:120], chapter_ids=sorted(chapters), is_enabled=True, absent_terms=[phrase.lower()[:200]],
                                 pattern=r"\b" + r"\w*\W+(?:\w+\W+)?".join(re.escape(_stem(w)) for w in parts) + r"\w*")  # fmt: skip
        db.add(rule)
        db.flush()
        rules.append({"id": rule.id, "label": rule.label})
    return {"topics": topics, "rules": rules}


def _may_be_back(db: Session, v: SyllabusVersion, added: list[str], subject: str) -> list[dict]:
    """Things the old syllabus left out whose words are in the new text. They stay out until a person lets them in."""
    text = f" {_squash(' ; '.join(added))} "
    words = set(_stems(text))
    if not words:
        return []
    out = []
    here = {c.id: c for c in db.scalars(select(Chapter).join(Subject, Subject.id == Chapter.subject_id).where(Subject.code == subject)).unique()}
    for r in db.scalars(select(SyllabusExclusion).where(SyllabusExclusion.version_id == v.id, SyllabusExclusion.is_enabled)):
        if set(r.chapter_ids) & set(here) and any(_squash(t) and f" {_squash(t)}" in text for t in r.absent_terms):
            out.append({"type": "rule", "id": r.id, "label": r.label})
    for e, c, t in db.execute(
        select(SyllabusTopic, Chapter, Topic).join(Chapter, Chapter.id == SyllabusTopic.chapter_id).outerjoin(Topic, Topic.id == SyllabusTopic.topic_id)
        .where(SyllabusTopic.version_id == v.id, ~SyllabusTopic.included, SyllabusTopic.chapter_id.in_(here))
    ).unique():  # fmt: skip
        name = set(_stems(t.name if t else c.name))
        if name and name <= words:
            out.append({"type": "topic" if t else "chapter", "id": e.id, "label": f"{c.name}: {t.name}" if t else c.name})
    ids = {p for pids in v.excluded_questions.values() for p in pids}
    home = dict(db.execute(select(Question.public_id, Question.chapter_id).where(Question.public_id.in_(ids))).all())
    for label, pids in v.excluded_questions.items():
        name = set(_stems(label))
        if any(home.get(p) in here for p in pids) and name and len(name & words) >= max(1, len(name) / 2):
            out.append({"type": "named", "label": label, "questions": pids, "allowed": False})
    return out


def allow_named(v: SyllabusVersion, item_id: int, label: str, allowed: bool) -> None:
    """Let a group of questions that was left out by name back in, or out again."""
    review = [dict(i) for i in v.review]
    item = next((i for i in review if i["id"] == item_id), None)
    back = next((b for b in (item or {}).get("back", []) if b["type"] == "named" and b["label"] == label), None)
    if back is None:
        raise SyllabusProblem("That group is not on this checklist")
    item["back"] = [b | {"allowed": allowed} if b is back else b for b in item["back"]]
    rest = {k: p for k, p in v.excluded_questions.items() if k != label}
    v.excluded_questions = rest if allowed else rest | {label: back["questions"]}
    v.review = review


def unchecked(v: SyllabusVersion) -> int:
    return sum(not i["checked"] for i in v.review)


def effect(db: Session, v: SyllabusVersion, active: SyllabusVersion | None) -> dict:
    """Which past questions this version stops or starts using, compared with the active one."""
    if active is None or active.id == v.id:
        return {"compared_with": None, "leaving": {"total": 0, "groups": []}, "coming": {"total": 0, "groups": []}}
    a, b = ({q: (ok, why) for q, ok, why in db.execute(
        select(QuestionEligibility.question_id, QuestionEligibility.eligible, QuestionEligibility.reason).join(Question, Question.id == QuestionEligibility.question_id)
        .where(QuestionEligibility.version_id == x.id, Question.deleted_at.is_(None), Question.duplicate_of.is_(None), Question.verified, Question.status == "approved")
    )} for x in (active, v))  # fmt: skip

    def grouped(ids: list, reason) -> dict:
        groups: dict[str, list] = defaultdict(list)
        for i in ids:
            groups[reason(i)].append(i)
        top = sorted(groups.items(), key=lambda g: (-len(g[1]), g[0]))
        some = {i for _, g in top for i in g[:3]}
        names = {q.id: q for q in db.scalars(select(Question).where(Question.id.in_(some))).unique()}
        return {"total": len(ids), "groups": [
            {"reason": k, "count": len(g), "examples": [{"public_id": names[i].public_id, "chapter": names[i].chapter.name, "stem": names[i].stem[:400]} for i in g[:3]]}
            for k, g in top
        ]}  # fmt: skip

    leaving = sorted((i for i, (ok, _) in a.items() if ok and i in b and not b[i][0]), key=str)
    coming = sorted((i for i, (ok, _) in b.items() if ok and i in a and not a[i][0]), key=str)
    return {"compared_with": active.code, "leaving": grouped(leaving, lambda i: b[i][1]), "coming": grouped(coming, lambda i: a[i][1])}
