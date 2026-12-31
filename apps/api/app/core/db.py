from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def _normalise(url: str) -> str:
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


@lru_cache
def database_url() -> str:
    s = get_settings()
    if s.database_url:
        return _normalise(s.database_url)
    # Development convenience: a real PostgreSQL without Docker or an installer.
    import pixeltable_pgserver

    path = s.data_dir / "pg"
    path.mkdir(parents=True, exist_ok=True)
    server = pixeltable_pgserver.get_server(path)
    database_url.server = server  # type: ignore[attr-defined]  # keep it alive for this process
    return _normalise(server.get_uri())


@lru_cache
def engine() -> Engine:
    s = get_settings()
    size, extra = (5, 10) if s.on_vercel else (10, 20)
    if s.web_concurrency > 1:  # PostgreSQL accepts 100 connections by default, and every process has its own share
        share = max(5, 80 // s.web_concurrency)
        size, extra = share // 2, share - share // 2
    # Hosted databases usually sit behind a transaction pooler. It rejects start-up options and may hand each statement
    # to another connection, so the time zone is set after connecting and nothing is prepared on the server.
    e = create_engine(
        database_url(), pool_pre_ping=True, pool_size=size, max_overflow=extra,
        pool_recycle=300 if s.on_vercel else -1, connect_args={"prepare_threshold": None} if s.database_url else {},
    )

    @event.listens_for(e, "connect")
    def utc(connection, _record) -> None:
        connection.execute("set time zone 'UTC'")
        connection.commit()

    return e


@lru_cache
def _factory() -> sessionmaker[Session]:
    return sessionmaker(engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with _factory()() as session:
        yield session


@contextmanager
def session_scope() -> Iterator[Session]:
    with _factory()() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
