"""Background ingestion worker. Jobs live in PostgreSQL, so they survive restarts and can be retried."""

import logging
import threading
import uuid

from sqlalchemy import Connection, select, text, update

from app.core.db import engine, session_scope
from app.models import Document, IngestionJob
from app.models.base import utcnow

from .pipeline import IngestionError, ingest

log = logging.getLogger("ingestion.jobs")
_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None
LOCK = 720_190_001  # any fixed number: whoever holds this PostgreSQL lock is the one process that imports documents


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
        job = db.scalar(
            select(IngestionJob).where(IngestionJob.status == "queued").order_by(IngestionJob.created_at).limit(1)
            .with_for_update(skip_locked=True, of=IngestionJob)
        )  # fmt: skip
        if job is None:
            return None
        job.status = "running"  # in the same transaction, so no other process can take it too
        return job.id


def _lead() -> Connection | None:
    """The lock, if no other process holds it. It is tied to the connection, so it is free again as soon as its process ends."""
    c = engine().connect().execution_options(isolation_level="AUTOCOMMIT")
    c.detach()  # never back to the pool, where the lock would live on
    if c.scalar(text("select pg_try_advisory_lock(:k)"), {"k": LOCK}):
        with session_scope() as db:  # jobs interrupted by a restart go back to the queue
            db.execute(update(IngestionJob).where(IngestionJob.status == "running").values(status="queued", stage="Interrupted, queued again"))
        return c
    c.close()
    return None


def _loop(lock: Connection | None) -> None:
    try:
        while not _stop.is_set():
            if lock is None:  # another process imports; take over if it stops
                _stop.wait(15)
                try:
                    lock = None if _stop.is_set() else _lead()
                except Exception:  # noqa: BLE001 - keep trying through a database restart
                    log.exception("could not ask for the import lock")
                continue
            _next()
    finally:
        if lock is not None:
            lock.close()


def _next() -> None:
    try:
        job_id = _claim()
    except Exception:  # noqa: BLE001 - keep the worker alive through a database restart
        log.exception("could not read the job queue")
        _stop.wait(5)
        return
    if job_id is None:
        _wake.wait(5)
        _wake.clear()
        return
    run_job(job_id)


def start_worker() -> None:
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(_lead(),), name="ingestion-worker", daemon=True)
    _thread.start()


def stop_worker() -> None:
    _stop.set()
    _wake.set()
    if _thread:
        _thread.join(timeout=5)
