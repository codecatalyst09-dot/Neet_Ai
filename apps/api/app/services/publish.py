"""Copies this computer's question bank to the hosted database and search index: python -m app.cli publish

The hosted copy cannot read PDFs or run an embedding model, so pictures and vectors are made here.
"""

import io
import os
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import Base, _normalise, engine
from app.models import Question, StoredPicture, User

from .media import draw, picture_key

API = Path(__file__).resolve().parents[2]


class PublishError(Exception):
    pass


def run() -> None:
    s = get_settings()
    if not (s.cloud_database_url and s.cloud_qdrant_url):
        raise PublishError("Set CLOUD_DATABASE_URL and CLOUD_QDRANT_URL in .env first. See docs/DEPLOYMENT.md.")
    hosted = {
        "DATABASE_URL": s.cloud_database_url, "QDRANT_URL": s.cloud_qdrant_url, "QDRANT_API_KEY": s.cloud_qdrant_api_key,
        "EMBEDDING_PROVIDER": s.embedding_provider,
    }  # fmt: skip
    _cli("migrate", hosted)
    target = create_engine(_normalise(s.cloud_database_url), pool_pre_ping=True, connect_args={"prepare_threshold": None})
    try:
        if copy_tables(engine(), target):
            print("Copied the question bank, accounts and results.", flush=True)
        else:
            print("The hosted database already has content, so its accounts and results were left alone.", flush=True)
        print("New pictures stored:", store_pictures(target), flush=True)
    finally:
        target.dispose()
    print("Building the hosted search index...", flush=True)
    _cli("reindex", hosted)


def _cli(command: str, env: dict[str, str]) -> None:
    subprocess.run([sys.executable, "-m", "app.cli", command], cwd=API, env=os.environ | env, check=True)


def copy_tables(source: Engine, target: Engine) -> bool:
    """Copy every table in one transaction. False, with nothing changed, when the target already has content."""
    tables = [t for t in Base.metadata.sorted_tables if t.name != StoredPicture.__tablename__]
    with source.connect() as a, target.begin() as b:
        if b.scalar(select(func.count()).select_from(User)) or b.scalar(select(func.count()).select_from(Question)):
            return False
        a.execute(text("set transaction isolation level repeatable read"))  # one consistent moment, even while the site is in use
        read, write = a.connection.driver_connection, b.connection.driver_connection
        for t in tables:
            columns = ", ".join(f'"{c.name}"' for c in t.columns)
            with read.cursor().copy(f'COPY "{t.name}" ({columns}) TO STDOUT') as out, write.cursor().copy(f'COPY "{t.name}" ({columns}) FROM STDIN') as into:
                for block in out:
                    into.write(block)
            key = t.autoincrement_column
            if key is not None:  # new rows must not reuse a copied number
                b.execute(text(f"select setval(pg_get_serial_sequence('{t.name}', '{key.name}'), greatest((select max(\"{key.name}\") from \"{t.name}\"), 1))"))
    return True


def store_pictures(target: Engine) -> int:
    """Render every crop and figure that the target does not have yet."""
    todo: dict[str, dict[str, list]] = defaultdict(dict)
    with Session(target) as db:
        have = set(db.scalars(select(StoredPicture.key)))
        for q in db.scalars(select(Question).where(Question.deleted_at.is_(None))).unique():
            src = next((s for s in q.sources if s.relation == "extracted_from" and s.document), None)
            if src is None:
                continue
            for boxes in [q.crops, *([f] for f in q.figures)]:
                if boxes and (key := picture_key(src.document.sha256, boxes)) not in have:
                    todo[src.document.storage_path][key] = boxes
    if gone := [Path(p).name for p in todo if not Path(p).exists()]:
        raise PublishError(f"These PDFs are missing on this computer: {', '.join(gone)}")
    done = 0
    with ProcessPoolExecutor(3) as pool:
        jobs = [pool.submit(_pictures, path, part) for path, all_ in todo.items() for part in _split(all_, 120)]
        for job in as_completed(jobs):
            rows = job.result()
            with Session(target) as db:
                db.add_all(StoredPicture(key=k, data=d) for k, d in rows)
                db.commit()
            done += len(rows)
            print(f"  pictures: {done} of {sum(map(len, todo.values()))}", flush=True)
    return done


def _split(items: dict, size: int) -> list[dict]:
    pairs = list(items.items())
    return [dict(pairs[i : i + size]) for i in range(0, len(pairs), size)]


def _pictures(path: str, wanted: dict[str, list]) -> list[tuple[str, bytes]]:
    from PIL import Image

    out = []
    for key, boxes in wanted.items():
        webp = io.BytesIO()
        Image.open(io.BytesIO(draw(Path(path), boxes))).convert("RGB").save(webp, "WEBP", lossless=True, method=4)
        out.append((key, webp.getvalue()))
    return out
