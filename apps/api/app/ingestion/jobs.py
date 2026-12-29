"""Background ingestion worker. Jobs live in PostgreSQL, so they survive restarts and can be retried."""

import logging
import threading
import uuid

from sqlalchemy import select, update

from app.core.db import session_scope
from app.models import Document, IngestionJob
from app.models.base import utcnow

from .pipeline import IngestionError, ingest

log = logging.getLogger("ingestion.jobs")
_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None


def enqueue(db, document: Document) -> IngestionJob:
    job = IngestionJob(document_id=document.id)
    db.add(job)
    db.flush()
    return job


def notify() -> None:
    """Call after the transaction that queued a job has committed."""
    _wake.set()


def run_job(job_id: uuid.UUID) -> None:
    with session_scope() as db:
        job = db.get(IngestionJob, job_id)
        job.status, job.attempts, job.started_at, job.error = "running", job.attempts + 1, utcnow(), None
        db.commit()
        try:
            stats, warnings = ingest(db, job.document, job)
            db.flush()
            job.status, job.stage, job.progress, job.stats, job.warnings = "succeeded", "Done", 100, stats, warnings
        except Exception as e:  # noqa: BLE001 - every failure must be visible on the dashboard
            db.rollback()
            job = db.get(IngestionJob, job_id)
            permanent = isinstance(e, IngestionError)
            retry = not permanent and job.attempts < job.max_attempts
            job.status = "queued" if retry else "failed"
            job.stage = "Waiting to retry" if retry else "Failed"
            job.error = str(e) if permanent else f"{type(e).__name__}: {e}"[:2000]
            log.exception("ingestion job %s failed (attempt %s)", job_id, job.attempts)
        job.finished_at = utcnow()


def _claim() -> uuid.UUID | None:
    with session_scope() as db:
        return db.scalar(
            select(IngestionJob.id).where(IngestionJob.status == "queued").order_by(IngestionJob.created_at).limit(1)
            .with_for_update(skip_locked=True)
        )  # fmt: skip


def _loop() -> None:
    while not _stop.is_set():
        try:
            job_id = _claim()
        except Exception:  # noqa: BLE001 - keep the worker alive through a database restart
            log.exception("could not read the job queue")
            _stop.wait(5)
            continue
        if job_id is None:
            _wake.wait(5)
            _wake.clear()
            continue
        run_job(job_id)


def start_worker() -> None:
    global _thread
    with session_scope() as db:  # jobs interrupted by a restart go back to the queue
        db.execute(update(IngestionJob).where(IngestionJob.status == "running").values(status="queued", stage="Interrupted, queued again"))
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="ingestion-worker", daemon=True)
    _thread.start()


def stop_worker() -> None:
    _stop.set()
    _wake.set()
    if _thread:
        _thread.join(timeout=5)
