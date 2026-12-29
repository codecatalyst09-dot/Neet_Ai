from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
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
    return create_engine(
        database_url(), pool_pre_ping=True, pool_size=10, max_overflow=20, connect_args={"options": "-c timezone=utc"}
    )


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
