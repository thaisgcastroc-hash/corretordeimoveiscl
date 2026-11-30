from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """UTC 'naive' — armazenado assim em todos os bancos para portabilidade SQLite/Postgres."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


_engine = None
SessionLocal: sessionmaker | None = None


def init_engine(url: str):
    global _engine, SessionLocal
    if url.startswith("sqlite:///") and not url.startswith("sqlite:///:memory:"):
        path = url.replace("sqlite:///", "", 1)
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url:
            from sqlalchemy.pool import StaticPool
            kwargs["poolclass"] = StaticPool
    if url.startswith("postgresql+psycopg"):
        # Compatível com PgBouncer em modo transação (Fly Managed Postgres, Supabase, Neon):
        # desliga prepared statements automáticos do psycopg 3; pool_pre_ping recupera conexões caídas.
        kwargs["connect_args"] = {"prepare_threshold": None}
        kwargs["pool_pre_ping"] = True
    _engine = create_engine(url, future=True, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _fk(dbapi_conn, _):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    from . import models  # noqa: F401  (registra tabelas)
    Base.metadata.create_all(_engine)
    return _engine


def get_engine():
    return _engine


@contextmanager
def session_scope() -> Session:
    assert SessionLocal is not None, "init_engine() não foi chamado"
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_session():
    assert SessionLocal is not None
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
