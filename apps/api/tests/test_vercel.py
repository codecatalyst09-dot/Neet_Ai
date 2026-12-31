"""The hosted copy: no background work, no PDFs, no embedding model, and a database filled by `publish`."""

import os
import shutil
import subprocess
import sys
import uuid
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.core import limits
from app.core.config import Settings, get_settings

HOSTED = {
    "VERCEL": "1", "VERCEL_ENV": "production", "APP_ENV": "", "DATABASE_URL": "postgresql://x/y",
    "STUDENT_PASSWORD": "a-long-one", "ADMIN_PASSWORD": "another-long-one", "JWT_SECRET": "x" * 32,
}  # fmt: skip


@pytest.fixture
def hosted(monkeypatch):
    for k, v in HOSTED.items():
        monkeypatch.setenv(k, v)
    return monkeypatch


def test_settings_on_vercel(hosted):
    s = Settings()
    assert s.is_production and s.embedding_provider == "stored" and not s.rerank_enabled
    assert "neet" in s.data_dir.name and ".local" not in str(s.data_dir)


def test_vercel_address(hosted):
    hosted.setenv("VERCEL_PROJECT_PRODUCTION_URL", "neet.example.com")
    assert Settings().web_origin == "https://neet.example.com"
    hosted.setenv("WEB_ORIGIN", "https://own.example.com")
    assert Settings().web_origin == "https://own.example.com"


@pytest.mark.parametrize("change", [{"DATABASE_URL": ""}, {"AI_SCOPE": "full"}, {"STUDENT_PASSWORD": "student123"}, {"JWT_SECRET": "short"}])
def test_vercel_refuses_unsafe_settings(hosted, change):
    for k, v in change.items():
        hosted.setenv(k, v)
    with pytest.raises(ValueError):
        Settings()


def test_starts_without_the_local_packages():
    """Vercel does not install these, so importing the app must not need them."""
    code = (
        "import sys\n"
        "for m in ('pymupdf', 'fitz', 'pdfplumber', 'pytesseract', 'PIL', 'fastembed', 'onnxruntime'): sys.modules[m] = None\n"
        "import app.main, app.services.tutor, app.agents.graph; print(len(app.main.app.routes))"
    )
    r = subprocess.run([sys.executable, "-c", code], env=os.environ | HOSTED, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]


def test_sources_are_named_from_the_api_folder_alone(tmp_path):
    """Vercel gets apps/api and nothing beside it."""
    from tests.conftest import API

    shutil.copytree(API / "app", tmp_path / "app", ignore=shutil.ignore_patterns("__pycache__"))
    code = (
        "from types import SimpleNamespace as NS\n"
        "import app; from app.ingestion import allen, rankup; from app.core.config import get_settings\n"
        "assert not get_settings().syllabus_dir.exists()\n"
        "print(app.__path__[0], allen.source_name('PHY-05'), rankup.label('BIO_02 NEET 2017', 28), sep='|')"
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=os.environ | HOSTED | {"PYTHONPATH": str(tmp_path)}, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    where, allen_name, rankup_name = r.stdout.strip().split("|")
    assert str(tmp_path) in where and allen_name.endswith("Rotational Motion") and "Animal Kingdom, Q28" in rankup_name


def test_visitor_address(monkeypatch):
    r = NS(headers={"x-real-ip": "203.0.113.9", "x-forwarded-for": "203.0.113.9"}, client=NS(host="10.0.0.1"))
    assert limits.address(r) == "10.0.0.1"  # elsewhere anyone can send this header
    monkeypatch.setattr(limits, "get_settings", lambda: NS(on_vercel=True))
    assert limits.address(r) == "203.0.113.9"


def test_long_jobs_are_refused_on_vercel(admin, monkeypatch):
    assert admin.get("/api/admin/features").json() == {"long_jobs": True}
    from app.api import admin as api

    real = get_settings()
    monkeypatch.setattr(api, "get_settings", lambda: NS(on_vercel=True, max_upload_mb=real.max_upload_mb))
    assert admin.get("/api/admin/features").json() == {"long_jobs": False}
    pdf = {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}
    for r in (
        admin.post("/api/admin/documents/upload", files=pdf, data={"kind": "question_paper"}),
        admin.post("/api/admin/documents/from-url", json={"url": "https://nta.ac.in/a.pdf", "kind": "question_paper", "permission_confirmed": True}),
        admin.post(f"/api/admin/ingestion/jobs/{uuid.uuid4()}/retry"),
        admin.post("/api/admin/settings/model/check"),
    ):
        assert r.status_code == 409 and "computer" in r.json()["detail"]


def test_search_by_a_stored_vector(database, monkeypatch):
    from app.core.db import session_scope
    from app.models import Question
    from app.rag import index as rag_index
    from app.rag import retriever
    from app.rag.store import Filters, get_store

    stored = NS(**{**get_settings().model_dump(), "embedding_provider": "stored"})
    monkeypatch.setattr(retriever, "get_settings", lambda: stored)
    monkeypatch.setattr(rag_index, "get_settings", lambda: stored)
    monkeypatch.setattr(retriever, "get_reranker", lambda: None)
    for m in (retriever, rag_index):
        monkeypatch.setattr(m, "get_embedder", lambda: pytest.fail("there is no model on this server"))
    with session_scope() as db:
        live = (Question.status == "approved", Question.duplicate_of.is_(None))
        crowded = select(Question.chapter_id).where(*live).group_by(Question.chapter_id).order_by(func.count().desc()).limit(1).scalar_subquery()
        q = db.scalars(select(Question).where(*live, Question.chapter_id == crowded).order_by(Question.public_id).limit(1)).unique().one()
        f = Filters(kind="question", chapter_ids=[q.chapter_id], exclude_ids=[q.id])
        hits = retriever.retrieve(db, q.stem, f, limit=5, mode="dense", about=q.id)
        assert hits and all(h.entity.chapter_id == q.chapter_id and h.id != q.id for h in hits)
        assert retriever.retrieve(db, q.stem, f, limit=5, mode="dense") == []  # nothing to search by, and no crash
        before = get_store(db).vectors([q.id])[q.id]
        assert rag_index.index_questions(db, [q]) == 1  # an administrator edits a question on the hosted site
        assert get_store(db).vectors([q.id])[q.id] == pytest.approx(before, abs=1e-5)


@pytest.fixture
def empty_database(database):
    from alembic.config import Config

    from alembic import command
    from app.core.db import _normalise, database_url, engine
    from tests.conftest import API, _admin, _db_uri

    base, name = database_url().replace("postgresql+psycopg://", "postgresql://"), f"neet_test_pub_{uuid.uuid4().hex[:8]}"
    _admin(base, f'create database "{name}"')
    target = create_engine(_normalise(_db_uri(base, name)), connect_args={"prepare_threshold": None})
    cfg = Config()
    cfg.set_main_option("script_location", str(API / "alembic"))
    with target.connect() as c:
        cfg.attributes["connection"] = c
        command.upgrade(cfg, "head")
        c.commit()
    yield target
    target.dispose()
    engine()  # the main database stays in use
    _admin(base, f'drop database "{name}" with (force)')


def test_publish_copies_everything_once(empty_database, monkeypatch, tmp_path):
    from app.core.db import Base, engine
    from app.models import Chapter, Question, StoredPicture, Subject
    from app.services import media, publish

    assert publish.copy_tables(engine(), empty_database) is True
    with engine().connect() as a, empty_database.connect() as b:
        for t in Base.metadata.sorted_tables:
            n = select(func.count()).select_from(t)
            assert a.scalar(n) == b.scalar(n), t.name
    assert publish.copy_tables(engine(), empty_database) is False  # never overwrites students' results

    with Session(empty_database) as db:  # new rows get fresh numbers
        subject = db.scalar(select(Subject.id).limit(1))
        db.add(Chapter(subject_id=subject, slug="brand-new", name="New", section="physics", class_level=11, position=99))
        db.flush()
        db.rollback()

    monkeypatch.setattr(publish, "_split", lambda items, size: [dict(list(items.items())[:2])])  # two pictures from each paper are enough here
    n = publish.store_pictures(empty_database)
    with Session(empty_database) as db:
        assert n == db.scalar(select(func.count()).select_from(StoredPicture)) > 0
        keys = set(db.scalars(select(StoredPicture.key)))
        q = next(
            q for q in db.scalars(select(Question)).unique()
            for s in q.sources if s.relation == "extracted_from" and q.crops and media.picture_key(s.document.sha256, q.crops) in keys
        )
        db.execute(text("update documents set storage_path = 'C:/not/on/this/server.pdf'"))
        db.expire_all()
        monkeypatch.setattr(media, "get_settings", lambda: NS(data_dir=tmp_path, on_vercel=False))
        data, kind = media.render(db, q)
        assert kind == "image/webp" and data[:4] == b"RIFF"
        db.rollback()

