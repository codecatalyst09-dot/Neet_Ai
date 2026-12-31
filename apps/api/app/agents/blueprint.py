"""Turns a test request into slots (chapter, kind of question, difficulty) that follow the pattern of recent papers."""

import random
from collections import defaultdict
from dataclasses import asdict, dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Chapter, ChapterPerformance, Question, QuestionEligibility, SyllabusTopic, SyllabusVersion

from . import pattern
from .bank import kept

RECENCY = 0.88  # each year back counts 12% less
ORIGINS = {"all": ["pyq", "bank"], "past": ["pyq"], "bank": ["bank"]}  # what a test may draw on


class BlueprintError(Exception):
    """The request cannot be met under the chosen syllabus."""


@dataclass
class Slot:
    index: int
    subject: str
    chapter_id: int
    chapter: str
    difficulty: str
    topic_ids: list[int]
    qtype: str = "conceptual"
    level_first: bool = False  # the student asked for this difficulty, so it matters more than the kind

    def dict(self) -> dict:
        return asdict(self)


def apportion(total: int, weights: dict, rng: random.Random | None = None) -> dict:
    """Largest-remainder split of `total` in proportion to weights; always sums exactly to total."""
    s = sum(weights.values())
    if not weights or s <= 0:
        raise BlueprintError("Nothing to choose from")
    raw = {k: total * w / s for k, w in weights.items()}
    out = {k: int(v) for k, v in raw.items()}
    tie = {k: (rng.random() * 1e-6 if rng else 0) for k in raw}
    for k in sorted(raw, key=lambda k: -(raw[k] - out[k] + tie[k]))[: total - sum(out.values())]:
        out[k] += 1
    return out


def eligible_chapters(db: Session, version: SyllabusVersion) -> dict[int, Chapter]:
    ids = select(SyllabusTopic.chapter_id).where(
        SyllabusTopic.version_id == version.id, SyllabusTopic.topic_id.is_(None), SyllabusTopic.included
    )
    return {c.id: c for c in db.scalars(select(Chapter).where(Chapter.id.in_(ids)).order_by(Chapter.position)).unique()}


def historical_weights(db: Session, version: SyllabusVersion) -> dict[int, float]:
    """Recency-weighted share of eligible questions per chapter, averaged over each year's papers."""
    rows = db.execute(
        select(Question.chapter_id, Question.year, func.count())
        .join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(
            Question.origin == "pyq", Question.status == "approved", Question.deleted_at.is_(None), pattern.whole_papers(),
            QuestionEligibility.version_id == version.id, QuestionEligibility.eligible,
        )
        .group_by(Question.chapter_id, Question.year)
    ).all()  # fmt: skip
    per_year: dict[int, int] = defaultdict(int)
    for _, year, n in rows:
        per_year[year] += n
    latest = max(per_year, default=0)
    out: dict[int, float] = defaultdict(float)
    for cid, year, n in rows:
        out[cid] += RECENCY ** (latest - year) * n / per_year[year]
    return dict(out)


def chapter_weights(db: Session, version: SyllabusVersion, chapters: dict[int, Chapter]) -> dict[int, float]:
    """Historical share, with a small floor so that no chapter of the syllabus is ever ignored."""
    base = kept(("weights", version.id), lambda: historical_weights(db, version))
    floor = 0.15 * (sum(base.values()) / max(len(base), 1))
    return {cid: base.get(cid, 0.0) + floor for cid in chapters}


def _assign_types(slots: list[Slot], share: dict[str, float], bank: dict[tuple[int, str], int], rng: random.Random) -> None:
    """Give each slot a kind of question so the whole follows `share`, but only kinds its chapter really has."""
    left = dict(bank)
    supply = {t: sum(left.get((c, t), 0) for c in {s.chapter_id for s in slots}) for t in pattern.TYPES}
    open_ = list(slots)
    total = {s.chapter_id: sum(left.get((s.chapter_id, x), 0) for x in pattern.TYPES) for s in slots}
    for t, n in sorted(apportion(len(slots), share, rng).items(), key=lambda x: supply.get(x[0], 0)):
        for _ in range(n):
            can = [s for s in open_ if left.get((s.chapter_id, t), 0) > 0]
            if not can:
                break
            odds = [left[s.chapter_id, t] / total[s.chapter_id] for s in can]
            s = rng.choices(can, odds)[0]
            s.qtype = t
            left[s.chapter_id, t] -= 1
            total[s.chapter_id] -= 1
            open_.remove(s)
    for s in open_:  # nothing of the wanted kind is left in these chapters
        s.qtype = max(pattern.TYPES, key=lambda x: left.get((s.chapter_id, x), 0))


def _bank(db: Session, version: SyllabusVersion, topic_ids: list[int], collection: str) -> dict[tuple[int, str], int]:
    q = (
        select(Question.chapter_id, Question.question_type, func.count())
        .join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
        .where(
            Question.origin.in_(ORIGINS[collection]), Question.status == "approved", Question.verified, Question.scoring == "normal", Question.deleted_at.is_(None),
            Question.duplicate_of.is_(None), QuestionEligibility.version_id == version.id, QuestionEligibility.eligible,
        )
        .group_by(Question.chapter_id, Question.question_type)
    )  # fmt: skip
    if topic_ids:
        q = q.where(Question.topic_id.in_(topic_ids))
    return {(c, t): n for c, t, n in db.execute(q)}


def build(db: Session, version: SyllabusVersion, config: dict, user_id=None, seed: int | None = None) -> list[Slot]:
    rng = random.Random(seed)
    chapters = eligible_chapters(db, version)
    kind = config["kind"]
    want_ch: list[int] = config.get("chapter_ids") or []
    topic_ids: list[int] = config.get("topic_ids") or []
    outside = [c for c in want_ch if c not in chapters]
    if outside:
        names = db.scalars(select(Chapter.name).where(Chapter.id.in_(outside))).all()
        raise BlueprintError(f"Not in the {version.code.replace('_', ' ')} syllabus: {', '.join(names) or 'unknown chapter'}")

    if kind == "full":
        sections = [(s["subject"], s["count"]) for s in version.pattern["sections"]]
    else:
        count = config["count"]
        subjects = config.get("subjects") or []
        if want_ch:
            chapters = {k: v for k, v in chapters.items() if k in want_ch}
        elif subjects:
            chapters = {k: v for k, v in chapters.items() if v.subject.code in subjects}
        sections = [(None, count)]
        if len(subjects) > 1 and not want_ch:
            ratio = {s["subject"]: s["count"] for s in version.pattern["sections"] if s["subject"] in subjects}
            sections = list(apportion(count, ratio).items())

    weights = chapter_weights(db, version, chapters)
    if kind == "adaptive":
        perf = {p.chapter_id: p for p in db.scalars(select(ChapterPerformance).where(ChapterPerformance.user_id == user_id))}
        if not perf:
            raise BlueprintError("Take at least one test first, so the adaptive test has something to adapt to")
        # weak chapters dominate; untested chapters keep a small exploratory share
        weights = {cid: w * (0.2 + 4 * perf[cid].weakness if cid in perf else 0.5) for cid, w in weights.items()}

    asked = {k: v for k, v in (config.get("difficulty_mix") or {}).items() if v > 0}
    recent = kept(("recent", version.id), lambda: pattern.recent(db, version))["subjects"]
    collection = config.get("collection", "all")
    bank = _bank(db, version, topic_ids, collection) if topic_ids else kept(("supply", version.id, collection), lambda: _bank(db, version, [], collection))
    slots: list[Slot] = []
    for subject, count in sections:
        pool = {cid: w for cid, w in weights.items() if subject is None or chapters[cid].subject.code == subject}
        if not pool:
            raise BlueprintError("No chapters match this selection")
        per_chapter = apportion(count, pool, rng)
        order = [cid for cid, n in per_chapter.items() for _ in range(n)]
        part = []
        for code in dict.fromkeys(chapters[cid].subject.code for cid in order):
            mine = [cid for cid in order if chapters[cid].subject.code == code]
            real = recent.get(code) or {"levels": {"medium": 1}, "types": {"conceptual": 1}}
            levels = [d for d, n in apportion(len(mine), asked or real["levels"], rng).items() for _ in range(n)]
            rng.shuffle(levels)
            group = []
            for cid, d in zip(mine, levels, strict=True):
                c = chapters[cid]
                tids = [t.id for t in c.topics if t.id in topic_ids] if topic_ids else []
                group.append(Slot(0, code, cid, c.name, d, tids, level_first=bool(asked)))
            _assign_types(group, real["types"], bank, rng)
            part += group
        rng.shuffle(part)
        slots += part
    if kind != "full":
        rank = {s["subject"]: i for i, s in enumerate(version.pattern["sections"])}
        slots.sort(key=lambda s: rank.get(s.subject, 9))
    for i, s in enumerate(slots):
        s.index = i
    return slots
