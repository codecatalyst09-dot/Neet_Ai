"""Command line: python -m app.cli migrate | seed | link | reindex | publish | explain | eval-rag | eval-ai"""

import argparse
import logging
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope


def migrate() -> None:
    from alembic.config import Config

    from alembic import command

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    command.upgrade(cfg, "head")


def seed(limit: int | None = None) -> None:
    """Load accounts, the official syllabus, every supported paper, the NCERT books, the question bank and the formula sheets. Safe to run again."""
    from app.core.security import seed_users
    from app.ingestion.jobs import utcnow
    from app.ingestion.pipeline import ingest, register_document
    from app.ingestion.pyqbox import parse_paper
    from app.ingestion.syllabus import load_version
    from app.models import IngestionJob

    s = get_settings()
    with session_scope() as db:
        seed_users(db)
        doc, _ = register_document(db, s.syllabus_pdf, "syllabus", publisher="National Medical Commission", is_official=True,
                                   title="NEET (UG) 2026 syllabus")  # fmt: skip
        v = load_version(db, s.syllabus_dir / "neet_2026.json", s.syllabus_pdf, doc.id)
        stats, _ = ingest(db, doc)
        print(f"syllabus {v.code}: {stats}")
    papers = sorted(s.papers_dir.glob("neet-*.pdf"))[-limit:] if limit else sorted(s.papers_dir.glob("neet-*.pdf"))
    todo = []
    with session_scope() as db:
        for p in papers:
            doc, _ = register_document(db, p, "question_paper")
            done = db.scalar(select(IngestionJob.id).where(IngestionJob.document_id == doc.id, IngestionJob.status == "succeeded"))
            if not done:
                todo.append((p, doc.id))
    t = time.time()
    with ProcessPoolExecutor(5) as pool:
        for (path, doc_id), parsed in zip(todo, pool.map(parse_paper, [p for p, _ in todo]), strict=True):
            with session_scope() as db:
                from app.models import Document

                doc = db.get(Document, doc_id)
                job = IngestionJob(document_id=doc.id, status="running", attempts=1, started_at=utcnow())
                db.add(job)
                stats, warnings = ingest(db, doc, None, parsed)
                job.status, job.stage, job.progress, job.finished_at = "succeeded", "Done", 100, utcnow()
                job.stats, job.warnings = stats, warnings
            print(f"[{time.time() - t:5.0f}s] {path.name}: {stats} warnings={len(warnings)}", flush=True)
    skipped = [p.name for p in s.papers_dir.glob("*.pdf") if not p.name.startswith("neet-")]
    if skipped:
        print("Not ingested automatically (other layout or rights reserved):", ", ".join(skipped))

    sample = limit is not None
    books(s.books_dir, sample)
    question_bank(s.bank_dir, sample)
    formula_sheets(s.formulas_dir, sample)
    link()


def books(folder: Path, sample: bool = False) -> None:
    """Import the NCERT chapters that are not stored yet. They come after the papers, whose words help to read broken fonts."""
    from app.ingestion import ncert
    from app.ingestion.pipeline import known_words, register_document
    from app.models import IngestionJob

    found: dict[str, Path] = {}
    for p in sorted(folder.rglob("*.pdf")):
        if (book := ncert.identify(p.name)) and book.code not in found:
            found[book.code] = p
    codes = sorted(found)[::12] if sample else sorted(found)
    todo = []
    with session_scope() as db:
        for code in codes:
            doc, _ = register_document(db, found[code], "ncert")
            if not db.scalar(select(IngestionJob.id).where(IngestionJob.document_id == doc.id, IngestionJob.status == "succeeded")):
                todo.append((code, doc.id))
        words = known_words(db) if todo else frozenset()
    if missing := sorted(set(ncert.catalogue()) - set(found)):
        print(f"{len(missing)} NCERT chapters are not in {folder.name}:", ", ".join(missing[:8]), "..." if len(missing) > 8 else "")
    with ProcessPoolExecutor(5) as pool:
        _import([(c, d, pool.submit(ncert.read_chapter, found[c], ncert.catalogue()[c], words)) for c, d in todo])


def question_bank(folder: Path, sample: bool = False) -> None:
    """Import the coaching question banks, matched to past papers so that no question is used twice. Allen comes first: RankUp's list names its questions."""
    from app.ingestion import allen, rankup

    pdfs = sorted(folder.rglob("*.pdf"))
    books = _waiting({k: p for p in pdfs if (k := allen.identify(p.name))}, "question_bank")
    chapters = {k: p for p in pdfs if (k := rankup.identify(p.name))}
    if unknown := [p.name for p in pdfs if not allen.identify(p.name) and not rankup.identify(p.name)]:
        print("Not a known question bank:", ", ".join(unknown))
    todo = _waiting(dict(list(chapters.items())[::9]) if sample else chapters, "question_bank")
    with ProcessPoolExecutor(4) as pool:
        _import([*((k, d, pool.submit(_read_bank, p, 3 if sample else None)) for k, p, d in books), *((k, d, pool.submit(rankup.parse, p)) for k, p, d in todo)])


def _read_bank(path: Path, units: int | None) -> tuple:
    from app.ingestion import allen

    questions, warnings = allen.parse_book(path)
    return [q for q in questions if units is None or q.unit < units], warnings


def formula_sheets(folder: Path, sample: bool = False) -> None:
    from app.ingestion import formulas

    found: dict[str, Path] = {}
    for p in sorted(folder.rglob("*.pdf")):
        if name := formulas.identify(p.relative_to(folder)):
            found.setdefault(name, p)
        else:
            print("Not a known formula sheet:", p.name)
    names = sorted(found)[::8] if sample else sorted(found)
    todo = _waiting({n: found[n] for n in names}, "formula_sheet")
    with ProcessPoolExecutor(5) as pool:
        _import([(n, d, pool.submit(formulas.read_sheet, p)) for n, p, d in todo])


def _waiting(files: dict[str, Path], kind: str) -> list[tuple]:
    """Register the files; returns the ones that are not imported yet as (name, path, document id)."""
    from app.ingestion.pipeline import register_document
    from app.models import IngestionJob

    out = []
    with session_scope() as db:
        for name, path in files.items():
            doc, _ = register_document(db, path, kind)
            if kind == "formula_sheet":
                doc.meta = doc.meta | {"subject": name.partition("/")[0]}
            if not db.scalar(select(IngestionJob.id).where(IngestionJob.document_id == doc.id, IngestionJob.status == "succeeded")):
                out.append((name, path, doc.id))
    return out


def _import(todo: list[tuple]) -> None:
    """Store documents that other processes are reading: (name, document id, future)."""
    from app.ingestion.pipeline import ingest
    from app.models import Document, IngestionJob
    from app.models.base import utcnow

    t = time.time()
    for name, doc_id, parsed in todo:
        with session_scope() as db:
            doc = db.get(Document, doc_id)
            job = IngestionJob(document_id=doc.id, status="running", attempts=1, started_at=utcnow())
            db.add(job)
            stats, warnings = ingest(db, doc, None, parsed.result())
            job.status, job.stage, job.progress, job.finished_at = "succeeded", "Done", 100, utcnow()
            job.stats, job.warnings = stats, warnings
        print(f"[{time.time() - t:5.0f}s] {name}: {stats} warnings={len(warnings)}", flush=True)


def link() -> None:
    """Give every question its topic, its place in the books and its syllabus status again. Run it after changing `data/syllabus`."""
    from app.ingestion.linking import link_questions
    from app.ingestion.repair import link_repeats, repair
    from app.ingestion.syllabus import remap_eligibility
    from app.models import Question, SyllabusVersion
    from app.rag.index import index_questions

    with session_scope() as db:
        print("corrected:", repair(db, db.scalars(select(Question)).unique().all()))
        print("more repeats found:", link_repeats(db))
        print("linked:", link_questions(db))
        for v in db.scalars(select(SyllabusVersion)).all():
            print(v.code, remap_eligibility(db, v))
    with session_scope() as db:
        print("questions indexed:", index_questions(db, list(db.scalars(select(Question)).unique())))


def reindex() -> None:
    from app.models import KnowledgeChunk, Question
    from app.rag.index import index_chunks, index_questions

    with session_scope() as db:
        qs = list(db.scalars(select(Question)).unique())
        print("questions indexed:", index_questions(db, qs))
        print("passages indexed:", index_chunks(db, list(db.scalars(select(KnowledgeChunk)))))


def main() -> None:
    logging.basicConfig(level="WARNING")
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["migrate", "seed", "link", "reindex", "publish", "explain", "eval-rag", "eval-ai"])
    ap.add_argument("--limit", type=int, help="seed: only the most recent N papers. explain: only N questions")
    a = ap.parse_args()
    if a.command == "migrate":
        migrate()
    elif a.command == "seed":
        migrate()
        seed(a.limit)
    elif a.command == "link":
        migrate()
        link()
    elif a.command == "reindex":
        reindex()
    elif a.command == "publish":
        from app.services.publish import PublishError
        from app.services.publish import run as publish

        try:
            publish()
        except PublishError as e:
            sys.exit(str(e))
    elif a.command == "explain":
        from app.services.explain_ahead import ExplainError
        from app.services.explain_ahead import run as explain

        try:
            explain(a.limit)
        except ExplainError as e:
            sys.exit(str(e))
    elif a.command == "eval-ai":
        from app.agents.evaluate import run

        run()
    else:
        from app.rag.evaluate import run

        run()


if __name__ == "__main__":
    sys.exit(main())
