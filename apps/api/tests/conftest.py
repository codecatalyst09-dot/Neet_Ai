"""Tests run against a real PostgreSQL filled from real papers.

A template database is built once (and rebuilt when ingestion code changes); every pytest-xdist worker clones it.
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
REPO = API.parents[1]
STATE = REPO / ".local"
PAPERS = 10  # most recent papers in the template: enough for full 180-question tests
os.environ["APP_ENV"] = "test"  # before the app is imported, so that .env is never read
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def _server():
    import pixeltable_pgserver

    (STATE / "pg-test").mkdir(parents=True, exist_ok=True)
    return pixeltable_pgserver.get_server(STATE / "pg-test")


def _fingerprint() -> str:
    h = hashlib.sha1(str(PAPERS).encode())
    files = [*(API / "app/ingestion").glob("*.py"), *(API / "app/models").glob("*.py"), *(API / "alembic/versions").glob("*.py"),
             *(REPO / "data/syllabus").glob("*")]  # fmt: skip
    for f in sorted(files):
        h.update(f.read_bytes())
    return h.hexdigest()[:12]


def _admin(uri: str, *statements: str) -> list:
    import psycopg

    with psycopg.connect(uri, autocommit=True) as c:
        out = []
        for s in statements:
            cur = c.execute(s)
            out.append(cur.fetchall() if cur.description else None)
        return out


def _db_uri(base: str, name: str) -> str:
    head, _, query = base.partition("?")
    return head.rsplit("/", 1)[0] + f"/{name}" + (f"?{query}" if query else "")


def pytest_configure(config):
    if hasattr(config, "workerinput"):
        return
    base = _server().get_uri()
    template = f"neet_tpl_{_fingerprint()}"
    names = [r[0] for r in _admin(base, "select datname from pg_database where datname like 'neet_t%'")[0]]
    for n in names:  # databases made by earlier test runs
        if n != template:
            _admin(base, f'drop database if exists "{n}" with (force)')
    if template not in names:
        print(f"\nBuilding the test database from {PAPERS} papers (only when ingestion code changes)...", flush=True)
        _admin(base, f'create database "{template}_building"')  # a half-built one was dropped above
        env = os.environ | {"DATABASE_URL": _db_uri(base, f"{template}_building"), "APP_ENV": "test", "PYTHONUTF8": "1",
                            "MODEL_CACHE_DIR": str(STATE / "models")}  # fmt: skip
        subprocess.run([sys.executable, "-m", "app.cli", "seed", "--limit", str(PAPERS)], cwd=API, env=env, check=True)
        _admin(base, f'alter database "{template}_building" rename to "{template}"')


@pytest.fixture(scope="session", autouse=True)
def database(worker_id):
    base = _server().get_uri()
    name = f"neet_test_{worker_id}"
    _admin(base, f'drop database if exists "{name}" with (force)', f'create database "{name}" template "neet_tpl_{_fingerprint()}"')
    os.environ |= {
        "DATABASE_URL": _db_uri(base, name), "APP_ENV": "test", "DATA_DIR": tempfile.mkdtemp(prefix="neet-test-"),
        "MODEL_CACHE_DIR": str(STATE / "models"), "LLM_MODEL": "", "LLM_API_KEY": "", "REDIS_URL": "", "QDRANT_URL": "",
        "LLM_BASE_URL": "https://api.openai.com/v1",
    }  # fmt: skip
    from app.core.config import get_settings

    get_settings.cache_clear()
    yield
    from app.core.db import engine

    engine().dispose()
    _admin(base, f'drop database if exists "{name}" with (force)')


@pytest.fixture(scope="session")
def index(database):
    """The in-memory vector index, filled from the cloned database."""
    from app.cli import reindex

    reindex()


@pytest.fixture(scope="session")
def app(index):
    from fastapi.testclient import TestClient

    from app.main import app as application

    with TestClient(application):
        yield application


@pytest.fixture
def anon(app):
    from fastapi.testclient import TestClient

    return TestClient(app)


def _client(app, user):
    from fastapi.testclient import TestClient

    from app.core.security import create_token

    c = TestClient(app, headers={"authorization": f"Bearer {create_token(user)}"})
    c.user_id = user.id
    return c


@pytest.fixture
def new_student(app):
    """Each call signs in a brand-new student, so tests cannot affect each other's analytics."""
    from app.core.db import session_scope
    from app.models import User, UserProfile

    def make():
        with session_scope() as db:
            u = User(email=f"{uuid.uuid4().hex}@test.local", role="student", password_hash="x", profile=UserProfile(full_name="Test"))
            db.add(u)
            db.flush()
        return _client(app, u)

    return make


@pytest.fixture
def student(new_student):
    return new_student()


@pytest.fixture
def admin(app):
    from sqlalchemy import select

    from app.core.db import session_scope
    from app.models import User

    with session_scope() as db:
        return _client(app, db.scalar(select(User).where(User.role == "admin")))


@pytest.fixture
def db(database):
    from app.core.db import session_scope

    with session_scope() as s:
        yield s


@pytest.fixture
def llm():
    """Installs a scripted model for one test."""
    from app.agents.llm import set_llm
    from tests.scripted import ScriptedLLM

    m = ScriptedLLM()
    set_llm(m)
    yield m
    set_llm(None)


@pytest.fixture
def ai_writes(monkeypatch):
    """AI question writing and free chat are off unless a deployment asks for them."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "ai_scope", "full")


@pytest.fixture
def trusted(llm):
    """The scripted model has passed its accuracy check."""
    from app.agents import qualify

    qualify._save({"identity": qualify._identity(llm), "model": llm.solver_model, "status": "done", "correct": 9, "total": 10})
    yield
    qualify._save({"identity": "none", "status": "failed"})


def full_mock(client, **extra) -> dict:
    r = client.post("/api/mock-tests/generate", json={"kind": "full", "source": "pyq"} | extra)
    assert r.status_code == 201, r.text
    return r.json()


def pytest_collection_modifyitems(items):
    """The bank tests describe freshly imported data, so they run before anything that edits it, however files are shared out."""
    items.sort(key=lambda i: "test_bank" not in i.nodeid)
