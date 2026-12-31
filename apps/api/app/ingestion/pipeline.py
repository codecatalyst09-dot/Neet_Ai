"""Document ingestion: extract -> validate -> deduplicate -> map -> store -> embed."""

import hashlib
import logging
import re
import uuid
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.pdf import pymupdf
from app.models import (
    Chapter, Document, IngestionJob, KnowledgeChunk, Question, QuestionOption, QuestionSource, SyllabusVersion,
)
from app.rag import index
from app.rag.embeddings import get_embedder
from app.rag.store import Filters, get_store

from . import allen, classify, formulas, generic, ncert, rankup
from .linking import link_questions, reviewed
from .pyqbox import ParsedPaper, paper_identity, parse_paper
from .repair import corrections, link_repeats, other_words, repair
from .syllabus import EligibilityChecker, remap_eligibility
from .textnorm import content_hash, jaccard, paper_name, plain, shingles

log = logging.getLogger("ingestion")
CODE = {"physics": "PHY", "chemistry": "CHE", "botany": "BOT", "zoology": "ZOO", "biology": "BIO"}
PYQBOX_RIGHTS = (
    "Third-party typeset copy by PYQBox, not the exam body's original paper; answers come from PYQBox's key. "
    "Obtain permission before redistributing page images commercially."
)
COACHING_RIGHTS = "Copyright {}. Kept on this computer for private study. Obtain permission before publishing or selling it."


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
    """Link repeats to the earliest copy. A repeat whose key gives a different answer loses its verified flag. A question-bank copy is
    always the repeat of a past paper, never the other way round, and its key never puts the past paper's in doubt."""
    chapters = {q.chapter_id for q in new}
    ids = {q.id for q in new}
    pool: dict[int, list[Question]] = defaultdict(list)
    origins = {"pyq"} | {q.origin for q in new}
    for q in db.scalars(
        select(Question).where(Question.chapter_id.in_(chapters), Question.origin.in_(origins), Question.duplicate_of.is_(None))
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
                if other.content_hash == q.content_hash or jaccard(grams(q), grams(other)) >= 0.88 and not other_words(q, other):
                    match = other
                    break
        if match is None:
            pool[q.chapter_id].append(q)
            continue
        q.duplicate_of = match.id
        n += 1
        if not answers_agree(q, match):
            for copy in (q,) if match.origin != q.origin else (q, match):
                copy.verified, copy.answer_source = False, "conflicting_keys"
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
    by_key = {f"{c.subject.code}/{c.slug}": c for c in chapters.values()}
    refiled = corrections()["chapters"]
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
        ch = by_key[refiled[pid]] if pid in refiled else ch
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
    stats.update(repair(db, fresh))
    progress("Finding duplicates", 45)
    stats["duplicates"] = _find_duplicates(db, [q for q in fresh if q.verified], warnings) + link_repeats(db)
    progress("Assigning topics", 55)
    stats.update(link_questions(db, fresh))
    progress("Mapping to syllabus", 70)
    for version in db.scalars(select(SyllabusVersion)):
        r = remap_eligibility(db, version, fresh)
        stats[f"eligible_{version.code}"] = r["eligible"]
    progress("Indexing", 80)
    stats["indexed"] = index.index_questions(db, fresh)
    stats["extracted"] = len(paper.questions)
    doc.title = paper_name(paper.exam, paper.year, paper.paper_code)
    doc.meta = doc.meta | {"numbering": paper.numbering, "marking_note": paper.marking_note}
    return dict(stats), warnings


def _store_bank(db: Session, doc: Document, book: str, parsed: tuple | None, progress: _Progress) -> tuple[dict, list[str]]:
    """One book of the question bank. Its key is typed in `allen_private.json`; chapter and topic come from `topics_reviewed.json`."""
    info = allen.catalogue()[book]
    if not all(key for _, _, key, _ in info["units"]):
        raise ValueError("The answer keys of this book are missing: data/syllabus/allen_private.json is not on this computer")
    questions, warnings = parsed or allen.parse_book(doc.storage_path, doc.filename)
    warnings = list(warnings)
    prefix = allen.CODES[book]
    chapters = {f"{c.subject.code}/{c.slug}": c for c in db.scalars(select(Chapter)).unique()}
    existing = {q.public_id: q for q in db.scalars(select(Question).where(Question.public_id.startswith(f"ALLEN_{prefix}_"))).unique()}
    stats: Counter = Counter(extracted=len(questions))
    fresh: list[Question] = []
    for bq in questions:
        _, _, key, possible = info["units"][bq.unit]
        pid = f"ALLEN_{prefix}_{bq.unit + 1:02d}_{bq.number:02d}"
        fixed = corrections()["text"].get(pid, {})
        options = {label: fixed.get("options", {}).get(label, bq.options.get(label, "")) for label in "ABCD"}
        stem = fixed.get("stem", bq.stem)
        issues = [] if {"stem", "options"} <= fixed.keys() else bq.issues
        q = existing.get(pid)
        if q is not None and q.updated_by is not None:
            stats["kept_admin_edits"] += 1
            continue
        stats["updated" if q else "created"] += 1
        if q is None:
            q = Question(id=uuid.uuid5(uuid.NAMESPACE_URL, f"neet-ai/{pid}"), public_id=pid)
            db.add(q)
        ch = chapters[reviewed().get(pid, (possible[0],))[0]]
        qtype = classify.question_type(stem, options, bool(bq.figures))
        q.origin, q.status, q.exam, q.year, q.paper_code, q.number = "bank", "approved", "ALLEN", None, f"{prefix}-{bq.unit + 1:02d}", bq.number
        q.subject_id, q.chapter_id, q.chapter = ch.subject_id, ch.id, ch
        if q.difficulty_source != "observed":
            q.difficulty, q.difficulty_source = classify.difficulty(stem, options, qtype, ch.subject.code), "heuristic"
        q.question_type, q.stem = qtype, stem
        q.correct_answers, q.scoring = ["ABCD"[int(key[bq.number - 1]) - 1]], "normal"
        q.answer_source, q.verified, q.duplicate_of = "publisher_key", True, None
        q.show_original = bool(issues)
        q.crops = [{"page": p, "rect": [round(v, 1) for v in r]} for p, r in bq.crops]
        q.figures = [{"page": f.page, "rect": [round(v, 1) for v in f.rect], "slot": f.slot} for f in bq.figures]
        q.parse_issues, q.content_hash = issues, content_hash(stem, options)
        q.options = [QuestionOption(question_id=q.id, label=k, text=v) for k, v in options.items()]
        q.sources = [QuestionSource(relation="extracted_from", document_id=doc.id, page=bq.page)]
        fresh.append(q)
        stats["flagged_layout"] += q.show_original
        stats["with_figures"] += bool(bq.figures)
    db.flush()
    stats.update(repair(db, fresh))
    progress("Finding duplicates", 45)
    stats["duplicates"] = _find_duplicates(db, [q for q in fresh if q.verified], warnings) + link_repeats(db)
    progress("Assigning topics", 55)
    stats.update(link_questions(db, fresh))
    progress("Mapping to syllabus", 70)
    for version in db.scalars(select(SyllabusVersion)):
        stats[f"eligible_{version.code}"] = remap_eligibility(db, version, fresh)["eligible"]
    progress("Indexing", 80)
    stats["indexed"] = index.index_questions(db, fresh)
    doc.title, doc.publisher, doc.rights_note = info["title"], "Allen", COACHING_RIGHTS.format("Allen Career Institute")
    return dict(stats), warnings


def _store_rankup(db: Session, doc: Document, file: str, parsed: tuple | None, progress: _Progress) -> tuple[dict, list[str]]:
    """A RankUp chapter: past questions with a key. `rankup.json` lists the copies that were stored before; only the others are new.

    The command line imports many files and links them all at the end, so with `parsed` given that step is left to it."""
    questions, warnings = parsed or rankup.parse(doc.storage_path)
    warnings = [*warnings, *(f"Q{q.number}: {i}" for q in questions for i in q.issues)]
    info = rankup.catalogue()[file]
    if len(questions) > len(info["stored_as"]):
        raise IngestionError(f"{file}.pdf has {len(questions)} questions, but the list of stored copies knows {len(info['stored_as'])}")
    ids = {q.number: rankup.public_id(file, q.number) for q in questions}
    copies = rankup.stored_copies()
    existing = {q.public_id: q for q in db.scalars(select(Question).where(Question.public_id.in_([*ids.values(), *(copies[i] for i in ids.values() if i in copies)]))).unique()}
    chapters = {f"{c.subject.code}/{c.slug}": c for c in db.scalars(select(Chapter)).unique()}
    stats: Counter = Counter(extracted=len(questions))
    fresh: list[Question] = []
    for rq in questions:
        pid = ids[rq.number]
        q, past = existing.get(pid), existing.get(copies.get(pid, ""))
        if rq.issues:
            stats["skipped"] += 1
            continue
        if q is not None and q.updated_by is not None:
            stats["kept_admin_edits"] += 1
            continue
        stats["updated" if q else "created"] += 1
        stats["new" if past is None else "stored_before"] += 1
        if q is None:
            q = Question(id=uuid.uuid5(uuid.NAMESPACE_URL, f"neet-ai/{pid}"), public_id=pid)
            db.add(q)
        ch = chapters[reviewed()[pid][0]] if pid in reviewed() else past.chapter if past else chapters[info["chapter"]]
        qtype = classify.question_type(rq.stem, rq.options, False)
        q.origin, q.status, q.exam, q.year, q.number = "bank", "approved", "RANKUP", rq.year, rq.number
        q.paper_code = f"{info['code']} {rq.exam} {rq.year} {rq.session}".strip()
        q.subject_id, q.chapter_id, q.chapter = ch.subject_id, ch.id, ch
        if q.difficulty_source != "observed":
            q.difficulty, q.difficulty_source = classify.difficulty(rq.stem, rq.options, qtype, ch.subject.code), "heuristic"
        q.question_type, q.stem = qtype, rq.stem
        q.correct_answers, q.scoring = rq.answers, "normal"
        q.answer_source, q.verified, q.duplicate_of = "publisher_key", True, None
        q.show_original, q.figures, q.parse_issues = False, [], []
        q.crops = [{"page": p - 1, "rect": [round(v, 1) for v in r]} for p, r in rq.crops]
        q.content_hash = content_hash(rq.stem, rq.options)
        q.options = [QuestionOption(question_id=q.id, label=k, text=v) for k, v in rq.options.items()]
        q.sources = [QuestionSource(relation="extracted_from", document_id=doc.id, page=rq.page)]
        fresh.append(q)
    db.flush()
    doc.title, doc.publisher = f"RankUp Question Bank: {rankup.SUBJECTS[info['code'][:3]]}, {info['title']}"[:200], "RankUp"
    doc.rights_note = COACHING_RIGHTS.format("RankUp (rankupp.in)")
    if parsed is None:
        stats.update(repair(db, fresh))
        progress("Finding duplicates", 45)
        stats["duplicates"] = link_repeats(db)
        progress("Assigning topics", 55)
        used = [q for q in fresh if q.duplicate_of is None]
        stats.update(link_questions(db, used))
        progress("Mapping to syllabus", 70)
        for version in db.scalars(select(SyllabusVersion)):
            stats[f"eligible_{version.code}"] = remap_eligibility(db, version, fresh)["eligible"]
        progress("Indexing", 80)
        stats["indexed"] = index.index_questions(db, fresh)
    return dict(stats), warnings


def predict_chapter(db: Session, text: str, subject: str | None, k: int = 9, exclude: list[uuid.UUID] | None = None) -> tuple[int | None, float]:
    """Similarity-weighted vote of the nearest labelled previous-year questions."""
    f = Filters(kind="question", subject=subject, origin="pyq", exclude_ids=exclude or [])
    hits = get_store(db).dense(get_embedder().query(text), f, k)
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
        cid, conf = predict_chapter(db, f"{r.stem} {' ; '.join(r.options.values())}", subject)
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


def _remove_passages(db: Session, doc: Document) -> None:
    old = list(db.scalars(select(KnowledgeChunk.id).where(KnowledgeChunk.document_id == doc.id)))
    if old:
        index.remove_points(db, old)
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.id.in_(old)))


def known_words(db: Session) -> frozenset[str]:
    """Correctly spelled words from the questions, needed to read the three NCERT chapters with a broken font."""
    seen = Counter(w for t in db.scalars(select(Question.stem)) for w in set(re.findall(r"[a-z]{3,}", plain(t).lower())))
    return frozenset(w for w, n in seen.items() if n > 1)


def _store_book(db: Session, doc: Document, book: ncert.Book, parsed: tuple | None) -> tuple[dict, list[str]]:
    """An NCERT chapter: passages that know their section, printed page and syllabus chapter."""
    passages, warnings = parsed or ncert.read_chapter(Path(doc.storage_path), book, known_words(db))
    if not passages:
        raise IngestionError("No readable text was found in this chapter")
    _remove_passages(db, doc)
    ids = {f"{c.subject.code}/{c.slug}": c.id for c in db.scalars(select(Chapter)).unique()}
    chunks = []
    for i, p in enumerate(passages):
        key = next((k for k, _ in p.section.topics), book.chapter)
        chunks.append(KnowledgeChunk(id=uuid.uuid5(doc.id, str(i)), document_id=doc.id, document=doc, chapter_id=ids[key], page=p.page, ordinal=i,
                                     section=p.section.number, heading=p.section.title[:300], text=p.text, in_syllabus=not p.section.outside))  # fmt: skip
    db.add_all(chunks)
    db.flush()
    doc.title, doc.publisher = f"{book.name}, ch. {book.number} {book.title}"[:200], "NCERT"
    doc.rights_note = doc.rights_note or "NCERT textbook, copyright NCERT. Kept on this computer to check questions and give references."
    doc.meta = doc.meta | {"subject": book.subject, "ncert": book.code}
    n = index.index_chunks(db, chunks)
    return {"passages": n, "sections": len({p.section.number for p in passages}), "outside_syllabus": sum(p.section.outside for p in passages)}, warnings


def _store_formulas(db: Session, doc: Document, name: str, parsed: tuple | None) -> tuple[dict, list[str]]:
    """A chapter's formula sheet. A sheet that covers two syllabus chapters is found under both."""
    sheet = formulas.catalogue()[name]
    passages, warnings = parsed or formulas.read_sheet(doc.storage_path)
    if not passages:
        raise IngestionError("No readable text was found in this formula sheet")
    _remove_passages(db, doc)
    ids = {f"{c.subject.code}/{c.slug}": c.id for c in db.scalars(select(Chapter)).unique()}
    version = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    checker = EligibilityChecker(db, version) if version else None
    chunks = []
    for i, p in enumerate(passages):
        for key in sheet.chapters or (None,):
            groups: dict[bool, list[str]] = {True: [], False: []}
            for part in p.parts:
                groups[key is not None and (checker is None or checker.check(ids[key], None, part, [])[0])].append(part)
            for inside, parts in groups.items():
                if parts:
                    heading = p.heading if parts[0] == p.parts[0] else parts[0].partition("\n")[0]
                    chunks.append(KnowledgeChunk(id=uuid.uuid5(doc.id, f"{i}/{key}/{inside}"), document_id=doc.id, document=doc, chapter_id=ids[key] if key else None,
                                                 page=p.page, ordinal=len(chunks), heading=heading[:300], text="\n".join(parts), in_syllabus=inside))  # fmt: skip
    db.add_all(chunks)
    db.flush()
    doc.title, doc.publisher, doc.rights_note = f"Formula sheet: {sheet.name}"[:200], "Unacademy", COACHING_RIGHTS.format("Unacademy")
    doc.meta = doc.meta | {"subject": sheet.subject}
    n = index.index_chunks(db, chunks)
    return {"passages": n, "chapters": len(sheet.chapters), "outside_syllabus": sum(not c.in_syllabus for c in chunks)}, warnings


def _store_passages(db: Session, doc: Document, progress: _Progress) -> tuple[dict, list[str]]:
    pages, warnings = generic.read_pages(Path(doc.storage_path), lambda i, n: progress(f"Reading page {i}/{n}", 5 + 50 * i // n))
    pieces = generic.chunk_pages(pages)
    if not pieces:
        raise IngestionError("No readable text was found in this document")
    _remove_passages(db, doc)
    progress("Mapping passages to chapters", 60)
    subject = doc.meta.get("subject")
    labelled = db.scalar(select(func.count()).select_from(Question)) or 0
    chunks = []
    for i, (page, heading, text) in enumerate(pieces):
        cid = None
        if doc.kind == "ncert" and labelled:
            cid, conf = predict_chapter(db, text, subject)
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
    _remove_passages(db, doc)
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


def ingest(db: Session, doc: Document, job: IngestionJob | None = None, parsed: ParsedPaper | tuple | None = None) -> tuple[dict, list[str]]:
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
    if doc.kind == "ncert" and (book := ncert.identify(doc.filename)):
        return _store_book(db, doc, book, parsed)
    if doc.kind == "question_bank" and (name := allen.identify(doc.filename)):
        return _store_bank(db, doc, name, parsed, progress)
    if doc.kind == "question_bank" and (name := rankup.identify(doc.filename)):
        return _store_rankup(db, doc, name, parsed, progress)
    if doc.kind == "formula_sheet" and (name := formulas.identify(doc.filename, doc.meta.get("subject"))):
        return _store_formulas(db, doc, name, parsed)
    return _store_passages(db, doc, progress)


__all__ = ["IngestionError", "ingest", "predict_chapter", "register_document", "get_settings"]
