"""Agente de Follow-up: acompanhamento adaptativo, reativação e lembretes.

Cada follow-up tem gatilho e objetivo comercial explícitos. Limites de frequência, janela de horário
e interrupção automática são aplicados pelo Supervisor/Executor.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import CLOSED_STAGES, Lead, Property, Visit
from ..services import messaging
from .base import propose

AGENT = "followup"

OBJECTIVES = {
    "no_response": "Retomar conversa com lead que não respondeu",
    "price_drop": "Informar redução de preço de imóvel de interesse",
    "visit_done": "Coletar feedback pós-visita e avançar para negociação",
    "proposal_pending": "Destravar proposta pendente",
    "future_purchase": "Retomar contato no prazo indicado pelo cliente",
    "reactivation": "Reativar lead antigo com consentimento",
}


def detect_triggers(session: Session, lead: Lead) -> list[tuple[str, Property | None, dict]]:
    now = utcnow()
    out: list[tuple[str, Property | None, dict]] = []
    if lead.opted_out or lead.stage == "venda_concluida" or lead.lead_type == "vendedor":
        return out
    active = lead.stage not in CLOSED_STAGES | {"nutricao"}

    # Redução de preço em imóvel de interesse (últimos 7 dias)
    for pid in lead.interested_property_ids or []:
        p = session.get(Property, pid)
        if not p or p.status != "disponivel" or not p.price_history:
            continue
        last = p.price_history[-1]
        prev = last.get("previous")
        try:
            from datetime import datetime
            d = datetime.fromisoformat(last["date"])
        except Exception:
            continue
        if prev and last["price"] < prev and d >= now - timedelta(days=7):
            out.append(("price_drop", p, {"old_price": prev}))

    if lead.stage == "visita_realizada":
        v = session.scalar(select(Visit).where(Visit.lead_id == lead.id, Visit.status == "realizada")
                           .order_by(Visit.scheduled_at.desc()))
        if v and (not lead.last_outbound_at or lead.last_outbound_at < v.scheduled_at):
            out.append(("visit_done", session.get(Property, v.property_id), {"visit_id": v.id}))

    if lead.stage == "proposta_enviada" and lead.last_contact_at and lead.last_contact_at < now - timedelta(days=2):
        pid = (lead.interested_property_ids or [None])[-1]
        out.append(("proposal_pending", session.get(Property, pid) if pid else None, {}))

    if lead.stage == "nutricao" and lead.next_action_due and lead.next_action_due <= now:
        out.append(("future_purchase", None, {}))

    if active and lead.last_outbound_at and lead.last_outbound_at < now - timedelta(days=3) and \
            (not lead.last_inbound_at or lead.last_inbound_at < lead.last_outbound_at):
        out.append(("no_response", None, {}))

    if lead.stage in {"nutricao", "oportunidade_perdida"} and lead.consent and \
            lead.lost_reason != "Solicitou interrupção de contato" and \
            lead.last_contact_at and lead.last_contact_at < now - timedelta(days=60):
        out.append(("reactivation", None, {}))
    return out


def run(session: Session, run_id: str | None = None) -> dict:
    leads = session.scalars(select(Lead).where(Lead.opted_out.is_(False))).all()
    week = utcnow().isocalendar()
    proposed, triggers = 0, {}
    for lead in leads:
        for trig, prop, extra in detect_triggers(session, lead):
            triggers[trig] = triggers.get(trig, 0) + 1
            msg, gen = messaging.followup_message(session, lead, trig, prop, extra)
            atype = "reactivation_message" if trig == "reactivation" else "send_followup"
            a = propose(session, agent=AGENT, action_type=atype, lead=lead, property_id=prop.id if prop else None,
                        run_id=run_id, objective=OBJECTIVES[trig],
                        idem=(trig, week[0], week[1]), priority=40 + lead.score // 3,
                        payload={"message": msg, "generated_by": gen, "trigger": trig, **{k: v for k, v in extra.items()}},
                        data_used={"stage": lead.stage, "last_outbound_at": str(lead.last_outbound_at),
                                   "last_inbound_at": str(lead.last_inbound_at), "objections": lead.objections})
            if a:
                proposed += 1
    return {"triggers": triggers, "actions_proposed": proposed}


def due_today(session: Session) -> list[dict]:
    """Leads que precisam de acompanhamento hoje (gatilho ativo ou próxima ação vencida)."""
    now = utcnow()
    out = []
    for lead in session.scalars(select(Lead).where(Lead.opted_out.is_(False))).all():
        trig = [t for t, _, _ in detect_triggers(session, lead)]
        overdue = lead.next_action_due and lead.next_action_due <= now + timedelta(hours=12)
        if trig or (overdue and lead.stage not in CLOSED_STAGES):
            out.append({"lead_id": lead.id, "name": lead.name, "stage": lead.stage, "score": lead.score,
                        "triggers": trig, "next_action": lead.next_action})
    out.sort(key=lambda r: -r["score"])
    return out
