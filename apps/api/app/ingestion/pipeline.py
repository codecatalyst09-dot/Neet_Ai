"""Document ingestion: extract -> validate -> deduplicate -> map -> store -> embed."""

import hashlib
import logging
import re
import uuid
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.pdf import pymupdf
from app.models import (
    Chapter, Document, IngestionJob, KnowledgeChunk, Question, QuestionOption, QuestionSource, SyllabusVersion, Topic,
)
from app.rag import index
from app.rag.embeddings import get_embedder
from app.rag.store import Filters, get_store

from . import classify, generic
from .pyqbox import ParsedPaper, paper_identity, parse_paper
from .syllabus import remap_eligibility
from .textnorm import content_hash, jaccard, paper_name, plain, shingles

log = logging.getLogger("ingestion")
CODE = {"physics": "PHY", "chemistry": "CHE", "botany": "BOT", "zoology": "ZOO", "biology": "BIO"}
PYQBOX_RIGHTS = (
    "Third-party typeset copy by PYQBox, not the exam body's original paper; answers come from PYQBox's key. "
    "Obtain permission before redistributing page images commercially."
)


class IngestionError(Exception):
    """A problem with the document itself: retrying will not help."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def register_document(db: Session, path: Path, kind: str, **fields) -> tuple[Document, bool]:
    """Idempotent by content hash. Returns (document, created)."""
    digest = sha256_file(path)
    if doc := db.scalar(select(Document).where(Document.sha256 == digest)):
        if doc.deleted_at is not None:
            doc.deleted_at, doc.storage_path, doc.kind = None, str(path), kind
            return doc, True
        return doc, False
    with pymupdf.open(path) as pdf:
        pages, first = len(pdf), pdf[0].get_text() if len(pdf) else ""
    meta = {}
    if kind == "question_paper" and "PYQBox" in first:
        exam, year, code = paper_identity(fields.get("filename", path.name))
        fields = {"exam": exam, "year": year, "paper_code": code, "publisher": "PYQBox", "rights_note": PYQBOX_RIGHTS} | {
            k: v for k, v in fields.items() if v
        }
        meta["format"] = "pyqbox"
    fields.setdefault("filename", path.name)
    doc = Document(kind=kind, storage_path=str(path), sha256=digest, size_bytes=path.stat().st_size, pages=pages, meta=meta, **fields)
    db.add(doc)
    db.flush()
    return doc, True


class _Progress:
    def __init__(self, db: Session, job: IngestionJob | None):
        self.db, self.job = db, job

    def __call__(self, stage: str, pct: int) -> None:
        if self.job:
            self.job.stage, self.job.progress = stage, pct
            self.db.commit()


# ------------------------------------------------------------------ question papers


def _chapter_map(db: Session) -> dict[tuple[str, str], Chapter]:
    """(site subject, slug) -> chapter. Papers say botany/zoology where the syllabus says biology."""
    out = {}
    for c in db.scalars(select(Chapter)).unique():
        out[c.section if c.subject.code == "biology" else c.subject.code, c.slug] = c
    return out


class TopicAssigner:
    """Nearest syllabus topic inside the known chapter, by embedding similarity."""

    def __init__(self, db: Session):
        self.by_chapter: dict[int, list[Topic]] = defaultdict(list)
        for t in db.scalars(select(Topic).order_by(Topic.chapter_id, Topic.position)):
            self.by_chapter[t.chapter_id].append(t)
        flat = [t for ts in self.by_chapter.values() for t in ts]
        vecs = get_embedder().documents([t.name for t in flat])
        self.vec = {t.id: np.asarray(v) for t, v in zip(flat, vecs, strict=True)}

    def assign(self, chapter_id: int, vector: list[float]) -> int | None:
        ts = self.by_chapter.get(chapter_id, [])
        if not ts:
            return None
        v = np.asarray(vector)
        return max(ts, key=lambda t: float(v @ self.vec[t.id])).id


def answers_agree(a: Question, b: Question) -> bool:
    """Do two copies of a question have the same answer? Options may be reordered or punctuated differently."""

    def norm(t: str) -> str:
        return re.sub(r"[^a-z0-9α-ω+/<>=√]", "", plain(t).lower())

    theirs = {o.label: norm(o.text) for o in b.options}
    for o in a.options:
        if o.label in a.correct_answers:
            best = max(theirs, key=lambda k: (SequenceMatcher(None, norm(o.text), theirs[k]).ratio(), k == o.label))
            if best in b.correct_answers:
                return True
    return False


def _find_duplicates(db: Session, new: list[Question], warnings: list[str]) -> int:
    """Link repeats to the earliest copy. A repeat whose key gives a different answer loses its verified flag."""
    chapters = {q.chapter_id for q in new}
    ids = {q.id for q in new}
    pool: dict[int, list[Question]] = defaultdict(list)
    for q in db.scalars(
        select(Question).where(Question.chapter_id.in_(chapters), Question.origin == "pyq", Question.duplicate_of.is_(None))
    ).unique():
        if q.id not in ids:
            pool[q.chapter_id].append(q)

    def opts(q):
        return {o.label: o.text for o in q.options}

    def visual(q):
        return any(f["slot"] != "stem" for f in q.figures) or q.show_original

    cache: dict[uuid.UUID, frozenset] = {}

    def grams(q):
        if q.id not in cache:
            cache[q.id] = shingles(q.stem, opts(q))
        return cache[q.id]

    n = 0
    for q in sorted(new, key=lambda x: (x.year or 0, x.number or 0)):
        match = None
        if not visual(q):  # picture-only options look identical as text
            for other in pool[q.chapter_id]:
                if visual(other):
                    continue
                if other.content_hash == q.content_hash or jaccard(grams(q), grams(other)) >= 0.88:
                    match = other
                    break
        if match is None:
            pool[q.chapter_id].append(q)
            continue
        q.duplicate_of = match.id
        n += 1
        if not answers_agree(q, match):
            q.verified = match.verified = False
            q.answer_source = match.answer_source = "conflicting_keys"
            warnings.append(f"{q.public_id} repeats {match.public_id} but the keys give different answers")
    return n


def _store_paper(db: Session, doc: Document, paper: ParsedPaper, progress: _Progress) -> tuple[dict, list[str]]:
    warnings = list(paper.warnings)
    chapters = _chapter_map(db)
    counters: Counter = Counter()
    stats: Counter = Counter()
    existing = {
        q.public_id: q
        for q in db.scalars(
            select(Question).join(QuestionSource, QuestionSource.question_id == Question.id).where(
                QuestionSource.document_id == doc.id, QuestionSource.relation == "extracted_from"
            )
        ).unique()
    }
    fresh: list[Question] = []
    for pq in paper.questions:
        ch = chapters.get((pq.subject, pq.chapter_slug))
        if ch is None:
            warnings.append(f"Q{pq.number}: unknown chapter '{pq.subject}/{pq.chapter_slug}'")
            stats["skipped"] += 1
            continue
        counters[pq.subject] += 1
        code = "" if paper.paper_code == "main" else f"_{paper.paper_code.upper()}"
        pid = f"{paper.exam}_{paper.year}{code}_{CODE[pq.subject]}_{counters[pq.subject]:03d}"
        if not pq.answer:
            warnings.append(f"Q{pq.number}: no answer in the key")
            stats["skipped"] += 1
            continue
        if len(pq.options) != 4:
            warnings.append(f"Q{pq.number}: {len(pq.options)} options found")
            stats["skipped"] += 1
            continue
        q = existing.get(pid)
        if q is not None and q.updated_by is not None:
            stats["kept_admin_edits"] += 1
            continue
        if q is None:
            q = Question(id=uuid.uuid5(uuid.NAMESPACE_URL, f"neet-ai/{pid}"), public_id=pid)
            db.add(q)
            stats["created"] += 1
        else:
            stats["updated"] += 1
        qtype = classify.question_type(pq.stem, pq.options, bool(pq.figures))
        dropped = pq.answer.lower() in ("dropped", "bonus")
        answers = [] if dropped else sorted(set(re.findall(r"[A-D]", pq.answer)))
        q.origin, q.status, q.exam, q.year = "pyq", "approved", paper.exam, paper.year
        q.paper_code, q.number = paper.paper_code, pq.number
        q.subject_id, q.chapter_id, q.chapter = ch.subject_id, ch.id, ch
        if q.difficulty_source != "observed":
            q.difficulty, q.difficulty_source = classify.difficulty(pq.stem, pq.options, qtype, ch.subject.code), "heuristic"
        q.question_type, q.stem = qtype, pq.stem
        q.correct_answers = answers
        q.scoring = "dropped" if dropped else "multiple" if len(answers) > 1 else "normal"
        q.answer_source, q.verified, q.duplicate_of = "publisher_key", True, None
        q.show_original = pq.needs_original
        q.crops = [{"page": p, "rect": [round(v, 1) for v in r]} for p, r in pq.crops]
        q.figures = [{"page": f.page, "rect": [round(v, 1) for v in f.rect], "slot": f.slot} for f in pq.figures]
        q.parse_issues = pq.issues
        q.content_hash = content_hash(pq.stem, pq.options)
        q.options = [QuestionOption(question_id=q.id, label=k, text=v) for k, v in pq.options.items()]
        q.sources = [QuestionSource(relation="extracted_from", document_id=doc.id, page=pq.page, url=pq.source_url)]
        fresh.append(q)
        stats["flagged_layout"] += pq.needs_original
        stats["with_figures"] += bool(pq.figures)
    db.flush()
    progress("Finding duplicates", 45)
    stats["duplicates"] = _find_duplicates(db, fresh, warnings)
    progress("Assigning topics", 55)
    vecs = get_embedder().documents([index.question_text(q) for q in fresh])
    assigner = TopicAssigner(db)
    for q, v in zip(fresh, vecs, strict=True):
        q.topic_id = assigner.assign(q.chapter_id, v)
    db.flush()
    progress("Mapping to syllabus", 70)
    for version in db.scalars(select(SyllabusVersion)):
        r = remap_eligibility(db, version, fresh)
        stats[f"eligible_{version.code}"] = r["eligible"]
    progress("Indexing", 80)
    stats["indexed"] = index.index_questions(db, fresh, vecs)
    stats["extracted"] = len(paper.questions)
    doc.title = paper_name(paper.exam, paper.year, paper.paper_code)
    doc.meta = doc.meta | {"numbering": paper.numbering, "marking_note": paper.marking_note}
    return dict(stats), warnings


def predict_chapter(text: str, subject: str | None, k: int = 9, exclude: list[uuid.UUID] | None = None) -> tuple[int | None, float]:
    """Similarity-weighted vote of the nearest labelled previous-year questions."""
    f = Filters(kind="question", subject=subject, origin="pyq", exclude_ids=exclude or [])
    hits = get_store().dense(get_embedder().query(text), f, k)
    votes: Counter = Counter()
    for h in hits:
        votes[h.payload["chapter_id"]] += max(h.score, 0) ** 4
    if not votes:
        return None, 0.0
    cid, w = votes.most_common(1)[0]
    return cid, w / sum(votes.values())


def _store_generic(db: Session, doc: Document, progress: _Progress) -> tuple[dict, list[str]]:
    if not (doc.exam and doc.year):
        raise IngestionError("Set the exam and year for this paper before ingesting it")
    pages, warnings = generic.read_pages(Path(doc.storage_path), lambda i, n: progress(f"Reading page {i}/{n}", 5 + 40 * i // n))
    raw = generic.extract_questions(pages)
    if not raw:
        raise IngestionError("No numbered questions with (a)-(d) or (1)-(4) options were found in this PDF")
    chapters = {c.id: c for c in db.scalars(select(Chapter)).unique()}
    stats: Counter = Counter(extracted=len(raw), ocr_pages=sum(p.ocr for p in pages))
    added: list[Question] = []
    prefix = f"{doc.exam}_{doc.year}_{(doc.paper_code or 'X').upper()}_{doc.sha256[:4]}"
    for r in raw:
        pid = f"{prefix}_Q{r.number:03d}"
        if len(r.options) != 4:
            warnings.append(f"Q{r.number}: options not recognised, skipped")
            stats["skipped"] += 1
            continue
        if db.scalar(select(Question.id).where(Question.public_id == pid)):
            stats["kept_existing"] += 1
            continue
        subject = "biology" if r.subject in ("botany", "zoology") else r.subject
        cid, conf = predict_chapter(f"{r.stem} {' ; '.join(r.options.values())}", subject)
        if cid is None:
            raise IngestionError("Ingest at least one labelled paper first: chapters are predicted from labelled questions")
        ch = chapters[cid]
        qtype = classify.question_type(r.stem, r.options, False)
        q = Question(
            public_id=pid, origin="pyq", status="pending", exam=doc.exam, year=doc.year, paper_code=doc.paper_code,
            number=r.number, subject_id=ch.subject_id, chapter_id=cid, question_type=qtype, stem=r.stem,
            difficulty=classify.difficulty(r.stem, r.options, qtype, ch.subject.code), scoring="dropped",
            correct_answers=[], answer_source="missing", verified=False, content_hash=content_hash(r.stem, r.options),
            parse_issues=r.issues + ([f"chapter_guess_{conf:.2f}"] if conf < 0.6 else []),
            crops=[{"page": r.page - 1, "rect": None}],
        )  # fmt: skip
        q.options = [QuestionOption(label=k, text=v) for k, v in r.options.items()]
        q.sources = [QuestionSource(relation="extracted_from", document_id=doc.id, page=r.page)]
        db.add(q)
        added.append(q)
        stats["pending_review"] += 1
    db.flush()
    for version in db.scalars(select(SyllabusVersion)):  # so reviewers see at once what is out of syllabus
        remap_eligibility(db, version, added)
    if n := stats["pending_review"]:
        warnings.append(f"{n} questions need an answer and a review before students can see them")
    return dict(stats), warnings


# ------------------------------------------------------------------ other document kinds


def _apply_answer_key(db: Session, doc: Document, progress: _Progress) -> tuple[dict, list[str]]:
    if not (doc.exam and doc.year):
        raise IngestionError("An answer key needs the exam and year of its paper")
    pages, warnings = generic.read_pages(Path(doc.storage_path))
    key = generic.parse_answer_key(pages)
    if not key:
        raise IngestionError("No 'number answer' pairs were found in this document")
    progress("Checking answers", 60)
    qs = db.scalars(
        select(Question).where(Question.origin == "pyq", Question.exam == doc.exam, Question.year == doc.year,
                               Question.paper_code == (doc.paper_code or "main"))
    ).unique().all()  # fmt: skip
    if not qs:
        raise IngestionError(f"No questions are stored for {doc.exam} {doc.year} {doc.paper_code or 'main'}")
    source = db.scalar(select(Document).join(QuestionSource, QuestionSource.document_id == Document.id).where(QuestionSource.question_id == qs[0].id))
    if source and source.meta.get("numbering") == "chapter-grouped":
        raise IngestionError(
            "This paper's questions are grouped by chapter, so its numbers are not the printed paper's numbers. "
            "An official key cannot be matched to it by question number."
        )
    stats: Counter = Counter(answers_in_key=len(key))
    for q in qs:
        a = key.get(q.number)
        if a is None:
            stats["not_in_key"] += 1
        elif q.answer_source == "missing":
            q.correct_answers, q.scoring = [a], "normal"
            q.answer_source, q.verified = "official_key" if doc.is_official else "uploaded_key", True
            stats["filled"] += 1
        elif a in q.correct_answers:
            if doc.is_official:
                q.answer_source = "official_key"
            stats["confirmed"] += 1
        else:
            q.verified, q.answer_source = False, "conflicting_keys"
            stats["conflicts"] += 1
            warnings.append(f"{q.public_id}: stored {q.correct_answers}, this key says {a}")
        db.add(QuestionSource(question_id=q.id, relation="answer_key", document_id=doc.id))
    db.flush()
    index.index_questions(db, qs)
    return dict(stats), warnings


def _store_passages(db: Session, doc: Document, progress: _Progress) -> tuple[dict, list[str]]:
    pages, warnings = generic.read_pages(Path(doc.storage_path), lambda i, n: progress(f"Reading page {i}/{n}", 5 + 50 * i // n))
    pieces = generic.chunk_pages(pages)
    if not pieces:
        raise IngestionError("No readable text was found in this document")
    old = list(db.scalars(select(KnowledgeChunk.id).where(KnowledgeChunk.document_id == doc.id)))
    if old:
        index.remove_points(db, old)
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.id.in_(old)))
    progress("Mapping passages to chapters", 60)
    subject = doc.meta.get("subject")
    labelled = db.scalar(select(func.count()).select_from(Question)) or 0
    chunks = []
    for i, (page, heading, text) in enumerate(pieces):
        cid = None
        if doc.kind == "ncert" and labelled:
            cid, conf = predict_chapter(text, subject)
            cid = cid if conf > 0.35 else None
        chunks.append(KnowledgeChunk(document_id=doc.id, document=doc, chapter_id=cid, page=page, ordinal=i, heading=heading, text=text))
    db.add_all(chunks)
    db.flush()
    progress("Indexing", 80)
    n = index.index_chunks(db, chunks)
    return {"passages": n, "pages": len(pages), "ocr_pages": sum(p.ocr for p in pages), "mapped_to_chapter": sum(c.chapter_id is not None for c in chunks)}, warnings


def _store_syllabus(db: Session, doc: Document, progress: _Progress) -> tuple[dict, list[str]]:
    """Index the official units as citable passages."""
    from app.models import SyllabusTopic, SyllabusUnit

    version = db.scalar(select(SyllabusVersion).where(SyllabusVersion.document_id == doc.id))
    if version is None:
        stats, w = _store_passages(db, doc, progress)
        return stats, w + ["Stored as reference text. To use it for tests, add a version under Admin > Syllabus."]
    old = list(db.scalars(select(KnowledgeChunk.id).where(KnowledgeChunk.document_id == doc.id)))
    if old:
        index.remove_points(db, old)
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.id.in_(old)))
    unit_chapters: dict[int, list[int]] = defaultdict(list)
    for uid, cid in db.execute(
        select(SyllabusTopic.unit_id, SyllabusTopic.chapter_id).distinct()
        .where(SyllabusTopic.version_id == version.id, SyllabusTopic.unit_id.is_not(None)).order_by(SyllabusTopic.chapter_id)
    ):  # fmt: skip
        unit_chapters[uid].append(cid)
    chunks = []
    for u in db.scalars(select(SyllabusUnit).where(SyllabusUnit.version_id == version.id)):
        for cid in unit_chapters.get(u.id, []):
            chunks.append(KnowledgeChunk(document_id=doc.id, document=doc, chapter_id=cid, page=u.source_page or 1, ordinal=len(chunks),
                                         heading=f"Unit {u.number}: {u.title}", text=u.official_text))  # fmt: skip
    db.add_all(chunks)
    db.flush()
    return {"passages": index.index_chunks(db, chunks)}, []


def ingest(db: Session, doc: Document, job: IngestionJob | None = None, parsed: ParsedPaper | None = None) -> tuple[dict, list[str]]:
    progress = _Progress(db, job)
    progress("Extracting", 5)
    if not Path(doc.storage_path).exists():
        raise IngestionError(f"The stored file is missing: {Path(doc.storage_path).name}")
    if doc.kind == "question_paper":
        if doc.meta.get("format") == "pyqbox":
            paper = parsed
            if paper is None:
                # uploads are stored under a random name; parse_paper needs the original one
                paper = parse_paper(doc.storage_path, doc.filename)
            return _store_paper(db, doc, paper, progress)
        return _store_generic(db, doc, progress)
    if doc.kind == "answer_key":
        return _apply_answer_key(db, doc, progress)
    if doc.kind == "syllabus":
        return _store_syllabus(db, doc, progress)
    return _store_passages(db, doc, progress)


__all__ = ["IngestionError", "ingest", "predict_chapter", "register_document", "get_settings"]
