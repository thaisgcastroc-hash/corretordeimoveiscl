"""Criação de ações com prevenção de duplicidade (idempotency key)."""
from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.audit import audit
from ..models import Action, Lead
from . import supervisor


def idem_key(*parts) -> str:
    raw = "|".join(str(p) for p in parts if p is not None)
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


def propose(session: Session, *, agent: str, action_type: str, objective: str, idem: tuple,
            lead: Lead | None = None, property_id: str | None = None, payload: dict | None = None,
            data_used: dict | None = None, priority: int = 50, run_id: str | None = None,
            review: bool = True) -> Action | None:
    """Cria a ação e a submete ao Supervisor. Retorna None se for duplicada."""
    key = idem_key(action_type, lead.id if lead else None, property_id, *idem)
    if session.scalar(select(Action.id).where(Action.idempotency_key == key)):
        return None
    a = Action(agent=agent, action_type=action_type, objective=objective, lead_id=lead.id if lead else None,
               property_id=property_id, payload=payload or {}, data_used=data_used or {}, priority=priority,
               idempotency_key=key, run_id=run_id)
    try:
        with session.begin_nested():
            session.add(a)
            session.flush()
    except IntegrityError:
        return None
    audit(session, agent, "action_proposed", "action", a.id, type=action_type, objective=objective)
    if review:
        supervisor.review(session, a, lead)
    return a
