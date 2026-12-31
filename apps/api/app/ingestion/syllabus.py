"""Loads a syllabus version: official unit text from the PDF plus the curated chapter/topic mapping."""

import json
import re
import uuid
from datetime import date
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.pdf import pymupdf
from app.models import (
    Chapter, Question, QuestionEligibility, Subject, SyllabusExclusion, SyllabusTopic, SyllabusUnit, SyllabusVersion,
    Topic,
)

from .rankup import stored_copies
from .textnorm import plain

SUBJECTS = [("physics", "Physics"), ("chemistry", "Chemistry"), ("biology", "Biology")]
_NOISE = re.compile(r"^(File No\.|Generated from|DFA/|\d{6,}|[A-Z]-\d{5}|I/\d+|\d{1,3}\s*$|•\s*$)")  # stamps of the e-office system and page numbers
_UNIT = re.compile(r"^UNITS?\s*(\d+|I)\s*:\s*(.*)$")


def parse_units(pdf: Path) -> list[dict]:
    """Official units in reading order: subject, number, title, text and page."""
    units: list[dict] = []
    subject = None
    for pno, page in enumerate(pymupdf.open(pdf)):
        for raw in page.get_text().splitlines():
            line = re.sub(r"\s+", " ", raw.replace("’", "'")).strip()
            if not line or _NOISE.match(line):
                continue
            if line.lower() in ("physics", "chemistry", "biology"):
                subject = line.lower()
                continue
            if subject and (m := _UNIT.match(line)):
                number = 1 if m.group(1) == "I" else int(m.group(1))
                units.append({"subject": subject, "number": number, "title": m.group(2).strip(), "text": "", "page": pno + 1})
            elif units:
                u = units[-1]
                if not u["text"] and u["title"].isupper() and line.isupper() and len(line) > 3:
                    u["title"] += " " + line  # a title that wraps
                else:
                    u["text"] += line + "\n"
    for u in units:
        if u["title"].isupper():
            u["title"] = re.sub(r"(?<=\s)(Of|And|In|The|For|Its)\b", lambda m: m.group().lower(), u["title"].title())
        u["text"] = u["text"].strip()
    return units


def read_chapters() -> list[dict]:
    rows = []
    for line in (get_settings().syllabus_dir / "chapters.psv").read_text(encoding="utf8").splitlines():
        if line and not line.startswith("#"):
            subject, section, slug, name, cls, unit, topics = line.split("|")
            named = [t.strip().partition("@") for t in topics.split(";")]
            rows.append({
                "subject": subject, "section": section, "slug": slug, "name": name, "class": int(cls),
                "unit": None if unit == "-" else int(unit), "topics": [t for t, _, _ in named],
                "topic_units": {t: int(n) for t, _, n in named if n},
            })  # fmt: skip
    return rows


def load_taxonomy(db: Session) -> dict[tuple[str, str], Chapter]:
    subs = {s.code: s for s in db.scalars(select(Subject))}
    for i, (code, name) in enumerate(SUBJECTS):
        if code not in subs:
            subs[code] = Subject(code=code, name=name, position=i)
            db.add(subs[code])
    db.flush()
    out: dict[tuple[str, str], Chapter] = {}
    existing = {(c.subject.code, c.slug): c for c in db.scalars(select(Chapter)).unique()}
    for i, r in enumerate(read_chapters()):
        key = (r["subject"], r["slug"])
        ch = existing.get(key)
        if ch is None:
            ch = Chapter(subject_id=subs[r["subject"]].id, slug=r["slug"], name=r["name"], section=r["section"],
                         class_level=r["class"], position=i)  # fmt: skip
            db.add(ch)
            db.flush()
        known = {t.name for t in db.scalars(select(Topic).where(Topic.chapter_id == ch.id))}
        db.add_all(Topic(chapter_id=ch.id, name=t, position=j) for j, t in enumerate(r["topics"]) if t not in known)
        out[key] = ch
    db.flush()
    return out


def load_version(db: Session, spec_path: Path, pdf: Path, document_id: uuid.UUID | None = None) -> SyllabusVersion:
    """Create or refresh a syllabus version from its JSON spec and official PDF, then make it active."""
    spec = json.loads(spec_path.read_text(encoding="utf8"))
    chapters = load_taxonomy(db)
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.code == spec["code"]))
    if v is None:
        v = SyllabusVersion(code=spec["code"], is_active=False)
        db.add(v)
    v.title, v.exam_year, v.pattern = spec["title"], spec["exam_year"], spec["pattern"]
    v.issued_on, v.reference = date.fromisoformat(spec["issued_on"]), spec["reference"]
    v.excluded_questions = spec.get("excluded_questions", {})
    v.document_id = document_id or v.document_id
    db.flush()

    for model in (SyllabusTopic, SyllabusExclusion, SyllabusUnit):
        db.execute(delete(model).where(model.version_id == v.id))
    subject_ids = {s.code: s.id for s in db.scalars(select(Subject))}
    units: dict[tuple[str, int], SyllabusUnit] = {}
    for u in parse_units(pdf):
        row = SyllabusUnit(version_id=v.id, subject_id=subject_ids[u["subject"]], number=u["number"], title=u["title"],
                           official_text=u["text"], source_page=u["page"])  # fmt: skip
        units[u["subject"], u["number"]] = row
        db.add(row)
    db.flush()

    dropped = spec["excluded_chapters"]
    for r in read_chapters():
        ch = chapters[r["subject"], r["slug"]]
        note = dropped.get(f"{r['subject']}/{r['slug']}", "")
        unit = units.get((r["subject"], r["unit"])) if r["unit"] else None
        if unit is None and not note:
            raise ValueError(f"{ch.name}: unit {r['unit']} is missing from the syllabus PDF")
        base = dict(version_id=v.id, chapter_id=ch.id, unit_id=unit.id if unit else None, included=not note, note=note)
        db.add(SyllabusTopic(**base))
        for t in db.scalars(select(Topic).where(Topic.chapter_id == ch.id)).all():
            own = units[r["subject"], r["topic_units"][t.name]].id if t.name in r["topic_units"] else base["unit_id"]
            db.add(SyllabusTopic(**base | {"unit_id": own}, topic_id=t.id))
    for e in spec["exclusions"]:
        ids = [chapters[tuple(k.split("/"))].id for k in e["chapters"]]
        db.add(SyllabusExclusion(version_id=v.id, label=e["label"], chapter_ids=ids, pattern=e["pattern"], absent_terms=e["absent"]))
    newer = db.scalar(select(SyllabusVersion.id).where(SyllabusVersion.is_active, SyllabusVersion.exam_year > v.exam_year))
    if newer is None:  # loading an old syllabus again must not take the place of a later one
        activate(db, v)
    return v


def activate(db: Session, v: SyllabusVersion) -> None:
    db.execute(update(SyllabusVersion).where(SyllabusVersion.id != v.id).values(is_active=False))
    db.flush()
    v.is_active = True
    db.flush()


class EligibilityChecker:
    """Decides whether a question belongs to one syllabus version. Used at ingestion and on every generated question."""

    def __init__(self, db: Session, version: SyllabusVersion):
        self.version = version
        self.chapters = {
            cid: (inc, note)
            for cid, inc, note in db.execute(
                select(SyllabusTopic.chapter_id, SyllabusTopic.included, SyllabusTopic.note).where(
                    SyllabusTopic.version_id == version.id, SyllabusTopic.topic_id.is_(None)
                )
            )
        }
        self.dropped_topics = {
            t: n
            for t, n in db.execute(
                select(SyllabusTopic.topic_id, SyllabusTopic.note).where(
                    SyllabusTopic.version_id == version.id, SyllabusTopic.topic_id.is_not(None), ~SyllabusTopic.included
                )
            )
        }
        self.by_name = {pid: label for label, pids in version.excluded_questions.items() for pid in pids}
        self.by_name |= {copy: self.by_name[past] for copy, past in stored_copies().items() if past in self.by_name}
        self.rules = [
            (e.label, set(e.chapter_ids), re.compile(e.pattern, re.I))
            for e in db.scalars(
                select(SyllabusExclusion).where(SyllabusExclusion.version_id == version.id, SyllabusExclusion.is_enabled)
            )
        ]

    def check(self, chapter_id: int, topic_id: int | None, stem: str, options: list[str], public_id: str = "") -> tuple[bool, str]:
        included, note = self.chapters.get(chapter_id, (False, "Chapter is not mapped to this syllabus"))
        if not included:
            return False, note or "Chapter is not in this syllabus"
        if topic_id in self.dropped_topics:
            return False, self.dropped_topics[topic_id] or "Topic is not in this syllabus"
        if label := self.by_name.get(public_id):
            return False, f"{label}: not in the {self.version.code.replace('_', ' ')} syllabus"
        text = stem + " " + " ".join(options)
        text += " " + plain(text)
        for label, chapters, rx in self.rules:
            if chapter_id in chapters and rx.search(text):
                return False, f"{label} is not in the {self.version.code.replace('_', ' ')} syllabus"
        return True, ""


def remap_eligibility(db: Session, version: SyllabusVersion, questions: list[Question] | None = None) -> dict[str, int]:
    """Recompute eligibility for all (or the given) questions under one version."""
    checker = EligibilityChecker(db, version)
    qs = questions if questions is not None else list(db.scalars(select(Question)).unique())
    if questions is None:
        db.execute(delete(QuestionEligibility).where(QuestionEligibility.version_id == version.id))
    else:
        db.execute(
            delete(QuestionEligibility).where(
                QuestionEligibility.version_id == version.id, QuestionEligibility.question_id.in_([q.id for q in qs])
            )
        )
    n = 0
    for q in qs:
        ok, why = checker.check(q.chapter_id, q.topic_id, q.stem, [o.text for o in q.options], q.public_id)
        n += ok
        db.add(QuestionEligibility(question_id=q.id, version_id=version.id, eligible=ok, reason=why))
    db.flush()
    return {"eligible": n, "ineligible": len(qs) - n}
