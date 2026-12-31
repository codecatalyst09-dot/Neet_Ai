"""Gives every question its syllabus topic and the place in the NCERT books that teaches it. No AI is involved.

Topic: the one chosen by reading the question (`data/syllabus/topics_reviewed.json`), otherwise words from `data/syllabus/topic_cues.txt`, weighted by how rare they are in the chapter, plus a little name similarity.
Place: the passage that matches best among the sections that teach that topic. A topic the books do not cover gets the official
syllabus unit instead, so a page number is never invented.
"""

import json
import math
import re
import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    Chapter, Document, KnowledgeChunk, Question, SyllabusTopic, SyllabusUnit, SyllabusVersion, Topic,
)
from app.rag.embeddings import get_embedder
from app.rag.store import STOP, _stem

from . import ncert
from .syllabus import EligibilityChecker
from .textnorm import plain, tokens

IN_STEM, IN_ANSWER, IN_OPTION = 1.0, 0.7, 0.3
NAME_WEIGHT = 0.1
K1, B = 1.2, 0.75


def _alternatives(pattern: str) -> list[re.Pattern]:
    """Split at the top level only: `a|b(c|d)` is two cues."""
    out, depth, bracket, cur, i = [], 0, False, "", 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\":
            cur += pattern[i : i + 2]
            i += 2
            continue
        bracket = ch == "[" or bracket and ch != "]"
        depth += 0 if bracket else (ch == "(") - (ch == ")")
        if ch == "|" and not depth and not bracket:
            out.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    return [re.compile(x, re.I) for x in [*out, cur] if x]


@lru_cache
def cues() -> dict[str, dict[str, list[re.Pattern]]]:
    """chapter key -> topic name -> cues"""
    out: dict[str, dict[str, list[re.Pattern]]] = {}
    chapter = ""
    for line in (get_settings().syllabus_dir / "topic_cues.txt").read_text(encoding="utf8").splitlines():
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            chapter = line.strip("[]")
            out[chapter] = {}
        else:
            name, _, pattern = line.partition(" = ")
            out[chapter][name] = _alternatives(pattern)
    return out


def _scale(a: np.ndarray) -> np.ndarray:
    return (a - a.min()) / (a.max() - a.min() + 1e-9)


def _parts(q: Question) -> tuple[str, str, str]:
    answer = " ".join(plain(o.text) for o in q.options if o.label in q.correct_answers)
    return plain(q.stem), answer, " ".join(plain(o.text) for o in q.options)


def _query(q: Question) -> str:
    stem, answer, _ = _parts(q)
    return f"{stem} {answer}"


@dataclass
class _Shelf:
    """The passages of the books that teach one chapter."""

    chunks: list[tuple]
    topics: list[frozenset[str]]
    vectors: np.ndarray
    words: list[Counter]
    lengths: np.ndarray
    df: Counter


@lru_cache
def reviewed() -> dict[str, tuple[str, str]]:
    """Public id -> chapter and topic, for the questions whose topic was chosen by reading them."""
    data = json.loads((get_settings().syllabus_dir / "topics_reviewed.json").read_text(encoding="utf8"))["topics"]
    return {pid: (chapter, topic) for chapter, topics in data.items() for topic, pids in topics.items() for pid in pids}


class Linker:
    def __init__(self, db: Session):
        self.db = db
        self.keys = {c.id: f"{c.subject.code}/{c.slug}" for c in db.scalars(select(Chapter)).unique()}
        self.topics: dict[int, list[Topic]] = defaultdict(list)
        for t in db.scalars(select(Topic).order_by(Topic.chapter_id, Topic.position)):
            self.topics[t.chapter_id].append(t)
        flat = [t for ts in self.topics.values() for t in ts]
        self.name_vec = dict(zip([t.id for t in flat], np.array(get_embedder().documents([t.name for t in flat]), np.float32), strict=True))
        self.version = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
        self.units: dict[tuple[int, int | None], SyllabusUnit] = {}
        if self.version:
            for cid, tid, unit in db.execute(
                select(SyllabusTopic.chapter_id, SyllabusTopic.topic_id, SyllabusUnit).join(SyllabusUnit, SyllabusUnit.id == SyllabusTopic.unit_id)
                .where(SyllabusTopic.version_id == self.version.id)
            ):  # fmt: skip
                self.units[cid, tid] = unit
        self._shelves = self._load_books()
        self._weights: dict[int, tuple[int, Counter]] = {}

    # -------------------------------------------------------------- topic

    def _hits(self, chapter_id: int, parts: tuple[str, str, str]) -> dict[tuple[str, str], float]:
        stem, answer, options = parts
        out = {}
        for topic, patterns in cues().get(self.keys[chapter_id], {}).items():
            for rx in patterns:
                w = IN_STEM if rx.search(stem) else IN_ANSWER if rx.search(answer) else IN_OPTION if rx.search(options) else 0
                if w:
                    out[topic, rx.pattern] = w
        return out

    def _chapter_weights(self, chapter_id: int) -> tuple[int, Counter]:
        """How many questions of the chapter each cue appears in."""
        if chapter_id not in self._weights:
            qs = self.db.scalars(select(Question).where(Question.chapter_id == chapter_id, Question.origin == "pyq")).unique().all()
            self._weights[chapter_id] = len(qs), Counter(k for q in qs for k in self._hits(chapter_id, _parts(q)))
        return self._weights[chapter_id]

    def topic(self, q: Question, vector: np.ndarray) -> Topic | None:
        topics = self.topics.get(q.chapter_id, [])
        if not topics:
            return None
        chapter, name = reviewed().get(q.public_id, ("", ""))
        if chapter == self.keys[q.chapter_id] and (chosen := next((t for t in topics if t.name == name), None)):
            return chosen
        n, df = self._chapter_weights(q.chapter_id)
        score = dict.fromkeys((t.name for t in topics), 0.0)
        for (name, pattern), w in self._hits(q.chapter_id, _parts(q)).items():
            if name in score:
                score[name] += w * math.log(1 + max(n, 1) / max(df[name, pattern], 1))
        s = np.array([score[t.name] for t in topics])
        s = s / s.max() if s.max() > 0 else s
        near = np.array([self.name_vec[t.id] @ vector for t in topics])
        return topics[int((s + NAME_WEIGHT * _scale(near)).argmax())]

    # -------------------------------------------------------------- place in the books

    def _load_books(self) -> dict[str, _Shelf]:
        groups: dict[str, list[tuple]] = defaultdict(list)
        for c, filename in self.db.execute(
            select(KnowledgeChunk, Document.filename).join(Document, Document.id == KnowledgeChunk.document_id)
            .where(Document.kind == "ncert", Document.deleted_at.is_(None), KnowledgeChunk.section != "", KnowledgeChunk.in_syllabus)
            .order_by(Document.filename, KnowledgeChunk.ordinal)
        ):  # fmt: skip
            book = ncert.identify(filename)
            section = next((s for s in book.sections if s.number == c.section), None) if book else None
            for key in {k for k, _ in section.topics} if section else ():
                groups[key].append((c, book, section, frozenset(n for k, n in section.topics if k == key)))
        out = {}
        for key, rows in groups.items():
            vectors = np.array(get_embedder().documents([f"{c.heading}. {plain(c.text)}" for c, *_ in rows]), np.float32)
            words = [Counter(_words(f"{c.heading} {c.heading} {c.text}")) for c, *_ in rows]
            lengths = np.array([sum(w.values()) for w in words], float)
            place = [(c.id, c.page, book, section) for c, book, section, _ in rows]
            out[key] = _Shelf(place, [r[3] for r in rows], vectors, words, lengths, Counter(w for ws in words for w in ws))
        return out

    def place(self, q: Question, topic: Topic | None, vector: np.ndarray) -> dict | None:
        shelf = self._shelves.get(self.keys[q.chapter_id])
        rows = [i for i, names in enumerate(shelf.topics) if topic and topic.name in names] if shelf else []
        if not rows:
            unit = self.units.get((q.chapter_id, topic.id if topic else None)) or self.units.get((q.chapter_id, None))
            if unit is None:
                return None
            return {"kind": "syllabus", "book": self.version.title, "chapter": unit.number, "title": unit.title, "page": unit.source_page}
        dense = shelf.vectors[rows] @ vector
        n, mean = len(shelf.chunks), shelf.lengths.mean()
        wanted = set(_words(_query(q)))
        keyword = np.array([
            sum(math.log(1 + (n - shelf.df[w] + 0.5) / (shelf.df[w] + 0.5)) * tf[w] * (K1 + 1) / (tf[w] + K1 * (1 - B + B * shelf.lengths[i] / mean))
                for w in wanted if w in tf)
            for i in rows for tf in (shelf.words[i],)
        ])  # fmt: skip
        chunk_id, page, book, section = shelf.chunks[rows[int((_scale(dense) + _scale(keyword)).argmax())]]
        return {
            "kind": "book", "book": book.name, "chapter": book.number, "title": book.title, "section": section.number if "." in section.number else "",
            "heading": section.title, "page": page, "chunk_id": str(chunk_id),
        }  # fmt: skip

    # -------------------------------------------------------------- all together

    def link(self, questions: Sequence[Question]) -> dict[str, int]:
        """Topics an administrator chose are kept. Questions outside the syllabus get no reference."""
        stats: Counter = Counter()
        checker = EligibilityChecker(self.db, self.version) if self.version else None
        vectors = np.array(get_embedder().documents([_query(q) for q in questions]), np.float32)
        for q, v in zip(questions, vectors, strict=True):
            topic = q.topic if q.updated_by and q.topic else self.topic(q, v)
            if (topic.id if topic else None) != q.topic_id:
                q.topic = topic
                q.topic_id = topic.id if topic else None
                stats["topics_changed"] += 1
            inside = checker is None or checker.check(q.chapter_id, q.topic_id, q.stem, [o.text for o in q.options], q.public_id)[0]
            ref = self.place(q, topic, v) if inside else None
            if inside and q.reference and q.reference.get("chosen") and self.db.get(KnowledgeChunk, uuid.UUID(q.reference["chunk_id"])):
                ref = q.reference  # an administrator picked this section
            if ref != q.reference:
                q.reference = ref
            stats[f"reference_{ref['kind'] if ref else 'none'}"] += 1
        self.db.flush()
        return dict(stats)


def chapter_sections(db: Session, chapter: Chapter) -> list[dict]:
    """Every book section that teaches this chapter, as a ready reference, with the topics it covers."""
    key = f"{chapter.subject.code}/{chapter.slug}"
    first: dict[tuple[str, str], tuple] = {}
    for filename, section, page, cid in db.execute(
        select(Document.filename, KnowledgeChunk.section, KnowledgeChunk.page, KnowledgeChunk.id).join(Document, Document.id == KnowledgeChunk.document_id)
        .where(Document.kind == "ncert", Document.deleted_at.is_(None), KnowledgeChunk.section != "", KnowledgeChunk.in_syllabus).order_by(KnowledgeChunk.ordinal)
    ):  # fmt: skip
        if book := ncert.identify(filename):
            first.setdefault((book.code, section), (page, cid))
    out = []
    for book in ncert.catalogue().values():
        for s in book.sections:
            names = [n for k, n in s.topics if k == key]
            if names and not s.outside and (book.code, s.number) in first:
                page, cid = first[book.code, s.number]
                out.append({"topics": names, "reference": {
                    "kind": "book", "book": book.name, "chapter": book.number, "title": book.title, "section": s.number if "." in s.number else "",
                    "heading": s.title, "page": page, "chunk_id": str(cid),
                }})  # fmt: skip
    return out


def reference_for(db: Session, q: Question, version: SyllabusVersion | None) -> dict | None:
    """A reference without a language or search model: the first section that teaches the topic, or the syllabus unit."""
    name = q.topic.name if q.topic else None
    if name and (s := next((s for s in chapter_sections(db, q.chapter) if name in s["topics"]), None)):
        return s["reference"]
    if version is None:
        return None
    unit = db.scalar(
        select(SyllabusUnit).join(SyllabusTopic, SyllabusTopic.unit_id == SyllabusUnit.id)
        .where(SyllabusTopic.version_id == version.id, SyllabusTopic.chapter_id == q.chapter_id, SyllabusTopic.topic_id.is_(None) | (SyllabusTopic.topic_id == q.topic_id))
        .order_by(SyllabusTopic.topic_id.is_(None)).limit(1)
    )  # fmt: skip
    return unit and {"kind": "syllabus", "book": version.title, "chapter": unit.number, "title": unit.title, "page": unit.source_page}


def _words(text: str) -> list[str]:
    return [_stem(w) for w in tokens(text) if w not in STOP]


def link_questions(db: Session, questions: Sequence[Question] | None = None) -> dict[str, int]:
    if questions is None:
        questions = db.scalars(select(Question).where(Question.origin.in_(("pyq", "bank")))).unique().all()
    if not questions:
        return {}
    # thousands of question-bank copies are never shown: they take the topic and the place of the question they repeat
    first = {q.id: q for q in questions if q.duplicate_of is None}
    copies = [q for q in questions if q.origin == "bank" and q.duplicate_of in first and first[q.duplicate_of].chapter_id == q.chapter_id and not q.updated_by]
    skip = {q.id for q in copies}
    stats = Linker(db).link([q for q in questions if q.id not in skip])
    for q in copies:
        same = first[q.duplicate_of]
        if q.topic_id != same.topic_id:
            q.topic, q.topic_id = same.topic, same.topic_id
        if q.reference != same.reference:
            q.reference = same.reference
    db.flush()
    return stats | ({"copies": len(copies)} if copies else {})
