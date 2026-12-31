"""What keeps the site quick and correct when many students use it at the same moment."""

import threading
import uuid

import pytest
from sqlalchemy import select, text

from app.agents import bank
from app.agents.graph import run_workflow
from app.core import limits
from app.core.config import get_settings
from app.core.db import engine, session_scope
from app.ingestion import jobs
from app.models import MockTest, Question, SyllabusVersion, User
from app.models.base import utcnow
from app.services import exam

FULL = {"kind": "full", "source": "pyq", "collection": "past"}


@pytest.fixture
def copy_kept(database, monkeypatch):
    monkeypatch.setattr(get_settings(), "bank_cache_seconds", 600)
    bank.forget()
    yield
    bank.forget()


def version_id() -> uuid.UUID:
    with session_scope() as db:
        return db.scalar(select(SyllabusVersion.id).where(SyllabusVersion.is_active))


def built(seed: int) -> list[uuid.UUID]:
    return [q for q, _ in run_workflow(FULL, version_id(), None, seed=seed)[0]]


def test_the_kept_copy_gives_the_same_test_as_reading_the_bank(database, monkeypatch):
    fresh = built(5)
    monkeypatch.setattr(get_settings(), "bank_cache_seconds", 600)
    bank.forget()
    assert built(5) == fresh and built(5) == fresh  # the first fills the copy, the second uses it
    bank.forget()


def test_a_question_removed_elsewhere_never_reaches_a_new_test(copy_kept):
    gone = built(7)[0]
    with session_scope() as db:  # as another server process would do it: this one's copy still has the question
        db.get(Question, gone).deleted_at = utcnow()
    try:
        after = built(7)
        assert gone not in after and len(set(after)) == 180
    finally:
        with session_scope() as db:
            db.get(Question, gone).deleted_at = None


def test_students_who_start_together_read_the_bank_once(copy_kept):
    reads = []

    def load():
        reads.append(1)
        return "rows"

    threads = [threading.Thread(target=bank.kept, args=(("x",), load)) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(reads) == 1


def test_only_one_process_imports_and_another_takes_over(database, monkeypatch):
    monkeypatch.setattr(jobs, "LOCK", 42)  # the application under test holds the real one
    first = jobs._lead()
    assert first is not None and jobs._lead() is None
    first.close()  # what happens when its process ends
    second = jobs._lead()
    assert second is not None
    second.close()


def test_a_starting_process_leaves_the_others_tests_alone(database, monkeypatch):
    with session_scope() as db:
        user = User(email=f"{uuid.uuid4().hex[:8]}@example.com", role="student")
        db.add(user)
        db.flush()
        v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
        t = MockTest(user_id=user.id, version_id=v.id, title="t", kind="full", source="mixed", config={}, duration_minutes=180)
        db.add(t)
        db.flush()
        tid = t.id

    def status() -> str:
        with session_scope() as db:
            return db.get(MockTest, tid).status

    monkeypatch.setattr(get_settings(), "web_concurrency", 4)
    exam.recover_interrupted()
    assert status() == "generating"
    with session_scope() as db:
        db.execute(text("update mock_tests set updated_at = now() - interval '20 minutes' where id = :i"), {"i": tid})
    exam.recover_interrupted()
    assert status() == "failed"


def test_processes_share_the_connections_postgres_allows(database, monkeypatch):
    engine.cache_clear()
    monkeypatch.setattr(get_settings(), "web_concurrency", 4)
    try:
        pool = engine().pool
        assert 4 * (pool.size() + pool._max_overflow) <= 80
    finally:
        engine().dispose()
        engine.cache_clear()


def test_a_thousand_students_on_one_network_can_sign_in(anon):
    # 1,000 in a row through the real limit, without the slow password check
    s = get_settings()
    allowed = [limits._allowed("login:school", s.signins_per_address, 300)[0] for _ in range(1000)]
    allowed += [limits._allowed("signup:school", s.signups_per_address, 3600)[0] for _ in range(1000)]
    assert all(allowed)


def test_one_password_tried_on_many_accounts_is_stopped(monkeypatch):
    from types import SimpleNamespace as NS

    from fastapi import HTTPException

    monkeypatch.setattr(limits, "_active", lambda r: True)
    attacker, school = NS(client=NS(host="10.9.0.1")), NS(client=NS(host="10.9.0.2"))
    for i in range(limits.FailedLogins.ADDRESS_LIMIT):
        limits.FailedLogins.check(attacker, f"a{i}@b.c")
        limits.FailedLogins.record(attacker, f"a{i}@b.c")
    with pytest.raises(HTTPException) as e:
        limits.FailedLogins.check(attacker, "never-tried@b.c")
    assert e.value.status_code == 429
    limits.FailedLogins.check(school, "never-tried@b.c")


def test_a_crowd_does_not_run_out_of_database_connections(app, monkeypatch):
    """200 requests at once on 2 connections. When waiting requests held theirs, all of them ended in an error after the pool's time limit."""
    import asyncio

    import httpx
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core import db as database_module
    from app.core.security import create_token

    with session_scope() as db:
        user = User(email=f"{uuid.uuid4().hex[:8]}@example.com", role="student")
        db.add(user)
        db.flush()
        cookie = f"neet_session={create_token(user)}"
    small = create_engine(database_module.database_url(), pool_size=2, max_overflow=0, pool_timeout=8)
    factory = sessionmaker(small, expire_on_commit=False)
    monkeypatch.setattr(database_module, "_factory", lambda: factory)

    async def crowd() -> list[int]:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test", headers={"cookie": cookie}, timeout=60) as c:
            return [r.status_code for r in await asyncio.gather(*(c.get("/api/mock-tests") for _ in range(200)))]

    try:
        assert set(asyncio.run(crowd())) == {200}
    finally:
        small.dispose()


def test_there_is_always_a_thread_left_to_finish_with():
    import anyio.to_thread

    from app.core import places

    async def threads() -> float:
        return anyio.to_thread.current_default_thread_limiter().total_tokens

    assert anyio.run(threads) == places.THREADS > places.PLACES + places.AI_PLACES


def test_a_long_queue_for_the_ai_is_refused_instead_of_blocking_the_site(monkeypatch):
    from app.agents import llm

    monkeypatch.setattr(llm, "_gate", threading.BoundedSemaphore(1))
    monkeypatch.setattr(llm, "AI_PLACES", 2 + 2 + get_settings().llm_max_concurrency)  # two may wait
    done = []

    def ask():
        with llm._turn():
            done.append(1)

    with llm._turn():
        waiting = [threading.Thread(target=ask) for _ in range(2)]
        for t in waiting:
            t.start()
        while llm._waiting < 2:
            threading.Event().wait(0.01)
        with pytest.raises(llm.LLMUnavailable, match="Many students"), llm._turn():
            pass
    for t in waiting:
        t.join(5)
    assert len(done) == 2 and llm._waiting == 0
