"""Command line: python -m app.cli migrate | seed | reindex | publish | eval-rag | eval-ai"""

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
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    command.upgrade(cfg, "head")


def seed(limit: int | None = None) -> None:
    """Load accounts, the official syllabus and every supported paper. Safe to run again."""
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


def reindex() -> None:
    from app.models import KnowledgeChunk, Question
    from app.rag.index import index_chunks, index_questions

    with session_scope() as db:
        qs = list(db.scalars(select(Question)).unique())
        print("questions indexed:", index_questions(db, qs))
        from sqlalchemy import delete

        from app.models import EmbeddingRecord

        db.execute(delete(EmbeddingRecord).where(EmbeddingRecord.chunk_id.is_not(None)))
        print("passages indexed:", index_chunks(db, list(db.scalars(select(KnowledgeChunk)))))


def main() -> None:
    logging.basicConfig(level="WARNING")
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["migrate", "seed", "reindex", "publish", "eval-rag", "eval-ai"])
    ap.add_argument("--limit", type=int, help="only the most recent N papers")
    a = ap.parse_args()
    if a.command == "migrate":
        migrate()
    elif a.command == "seed":
        migrate()
        seed(a.limit)
    elif a.command == "reindex":
        reindex()
    elif a.command == "publish":
        from app.services.publish import PublishError
        from app.services.publish import run as publish

        try:
            publish()
        except PublishError as e:
            sys.exit(str(e))
    elif a.command == "eval-ai":
        from app.agents.evaluate import run

        run()
    else:
        from app.rag.evaluate import run

        run()


if __name__ == "__main__":
    sys.exit(main())
