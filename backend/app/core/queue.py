"""Fila de tarefas persistente com retry exponencial, deduplicação e recuperação pós-reinício."""
from __future__ import annotations

import logging
import traceback
from datetime import timedelta
from typing import Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Task

log = logging.getLogger("imob.queue")

Handler = Callable[[Session, dict], dict | None]


def enqueue(session: Session, kind: str, payload: dict | None = None, *, dedupe_key: str | None = None,
            run_after=None, max_attempts: int = 4) -> Task | None:
    """Enfileira tarefa. Se `dedupe_key` já existir, não duplica e retorna a tarefa existente."""
    if dedupe_key:
        existing = session.scalar(select(Task).where(Task.dedupe_key == dedupe_key))
        if existing:
            return existing
    t = Task(kind=kind, payload=payload or {}, dedupe_key=dedupe_key, run_after=run_after or utcnow(),
             max_attempts=max_attempts)
    try:
        with session.begin_nested():
            session.add(t)
            session.flush()
    except IntegrityError:
        return session.scalar(select(Task).where(Task.dedupe_key == dedupe_key))
    return t


def recover_stale(session: Session, older_than_minutes: int = 10) -> int:
    """Após reinício, tarefas que ficaram 'running' voltam para 'pending'."""
    limit = utcnow() - timedelta(minutes=older_than_minutes)
    rows = session.scalars(select(Task).where(Task.status == "running")).all()
    n = 0
    for t in rows:
        if t.started_at is None or t.started_at <= limit or older_than_minutes == 0:
            t.status = "pending"
            t.last_error = (t.last_error or "") + " | recuperada após reinício"
            n += 1
    session.flush()
    return n


def process_due(session: Session, handlers: dict[str, Handler], limit: int = 50) -> dict:
    now = utcnow()
    due = session.scalars(
        select(Task).where(Task.status == "pending", Task.run_after <= now).order_by(Task.run_after).limit(limit)
    ).all()
    stats = {"processed": 0, "done": 0, "retry": 0, "dead": 0}
    for t in due:
        stats["processed"] += 1
        t.status = "running"
        t.started_at = utcnow()
        t.attempts += 1
        session.flush()
        handler = handlers.get(t.kind)
        try:
            if handler is None:
                raise RuntimeError(f"Sem handler para tarefa '{t.kind}'")
            with session.begin_nested():
                res = handler(session, t.payload or {})
            t.result = res or {}
            t.status = "done"
            stats["done"] += 1
        except Exception as exc:  # falha controlada -> retry
            t.last_error = f"{type(exc).__name__}: {exc}"
            log.warning("tarefa %s falhou (%s/%s): %s", t.id, t.attempts, t.max_attempts, exc)
            log.debug(traceback.format_exc())
            if t.attempts >= t.max_attempts:
                t.status = "dead"
                stats["dead"] += 1
            else:
                t.status = "pending"
                t.run_after = utcnow() + timedelta(minutes=2 ** t.attempts)
                stats["retry"] += 1
        session.flush()
    return stats
