"""The single SQLite engine, its PRAGMAs, and read/write transactions.

Writes use BEGIN IMMEDIATE so they take the write lock up front (dev-docs/01).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, event
from sqlalchemy.orm import Session

from wah_server.config import get_settings

PRAGMAS = (
    "PRAGMA journal_mode = WAL",
    "PRAGMA synchronous = NORMAL",
    "PRAGMA foreign_keys = ON",
    "PRAGMA busy_timeout = 5000",
)

_engine: Engine | None = None


def _on_connect(dbapi_conn: Any, _record: Any) -> None:
    dbapi_conn.isolation_level = None  # we issue BEGIN ourselves in _on_begin
    cursor = dbapi_conn.cursor()
    for pragma in PRAGMAS:
        cursor.execute(pragma)
    cursor.close()


def _on_begin(conn: Connection) -> None:
    mode = "IMMEDIATE" if conn.get_execution_options().get("write") else "DEFERRED"
    conn.exec_driver_sql(f"BEGIN {mode}")


def make_engine(db_path: str) -> Engine:
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    event.listen(engine, "connect", _on_connect)
    event.listen(engine, "begin", _on_begin)
    return engine


def get_engine() -> Engine:
    global _engine  # noqa: PLW0603 — one engine per process
    if _engine is None:
        db_path = get_settings().db_path
        db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _engine = make_engine(str(db_path))
        with _engine.connect():
            db_path.chmod(0o600)  # SQLite gives -wal/-shm the same mode as the DB file
    return _engine


def dispose_engine() -> None:
    global _engine  # noqa: PLW0603
    if _engine is not None:
        _engine.dispose()
        _engine = None


@contextmanager
def transaction(*, write: bool) -> Iterator[Session]:
    """One transaction: committed on success, rolled back on any exception."""
    engine = get_engine()
    bind = engine.execution_options(write=True) if write else engine
    with Session(bind, expire_on_commit=False) as session, session.begin():
        yield session
