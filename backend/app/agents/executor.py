"""Execução de ações aprovadas (pela corretora ou por regra pré-autorizada).

Garantias:
- Idempotência: uma ação gera no máximo um envio (OutboundMessage.action_id único).
- Revalidação pré-execução pelo Supervisor (opt-out, kill switch, limites).
- Janela de horário permitida: fora dela, a ação é reagendada (run_after).
- Retry com backoff para falhas de integração; após 3 tentativas => failed.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..core import state
from ..core.audit import audit
from ..db import utcnow
from ..integrations.channels import get_integrations
from ..models import Action, Interaction, Lead, OutboundMessage, Property, Visit
from ..services import pipeline
from . import supervisor

log = logging.getLogger("imob.executor")
MAX_ATTEMPTS = 3


def _send_message(session: Session, action: Action, lead: Lead, text: str) -> dict:
    if session.scalar(select(OutboundMessage.id).where(OutboundMessage.action_id == action.id)):
        return {"skipped": "já enviada (idempotência)"}
    integ = get_integrations()
    if supervisor.message_channel(action, lead) == "instagram":
        from ..integrations import instagram
        client = instagram.get_client(session)
        if client is None:
            raise RuntimeError("Instagram não configurado (IG_ACCESS_TOKEN / IG_ACCOUNT_ID)")
        channel, provider, to = "instagram", "instagram", lead.instagram_id
        mid = client.send_dm(lead.instagram_id, text)
    else:
        channel, provider, to = "whatsapp", integ.whatsapp.provider, lead.phone
        mid = integ.whatsapp.send_text(lead.phone, text)
    now = utcnow()
    session.add(OutboundMessage(lead_id=lead.id, channel=channel, to=to, content=text,
                                content_hash=supervisor.content_hash(text), provider=provider,
                                provider_message_id=mid, action_id=action.id))
    session.add(Interaction(lead_id=lead.id, direction="out", channel=channel, content=text, author="agente",
                            extracted={"action_id": action.id, "provider": provider}))
    integ_provider = provider
    if lead.first_response_seconds is None and lead.last_inbound_at:
        lead.first_response_seconds = int((now - lead.last_inbound_at).total_seconds())
    lead.last_outbound_at = now
    lead.last_contact_at = now
    if lead.stage == "novo_lead":
        pipeline.set_stage(session, lead, "primeiro_contato", evidence=f"Mensagem enviada (ação {action.id})",
                           actor="executor")
    return {"provider": integ_provider, "message_id": mid}


def _execute(session: Session, action: Action, lead: Lead | None) -> dict:
    t, p = action.action_type, action.payload or {}
    integ = get_integrations()

    if t in {"reply_inbound", "send_followup", "reactivation_message", "prospecting_first_contact"}:
        return _send_message(session, action, lead, p["message"])

    if t == "instagram_private_reply":
        from ..integrations import instagram
        if session.scalar(select(OutboundMessage.id).where(OutboundMessage.action_id == action.id)):
            return {"skipped": "já enviada (idempotência)"}
        client = instagram.get_client(session)
        if client is None:
            raise RuntimeError("Instagram não configurado")
        mid = client.private_reply(p["comment_id"], p["message"])
        now = utcnow()
        session.add(OutboundMessage(lead_id=lead.id, channel="instagram", to=lead.instagram_id, content=p["message"],
                                    content_hash=supervisor.content_hash(p["message"]), provider="instagram",
                                    provider_message_id=mid, action_id=action.id))
        session.add(Interaction(lead_id=lead.id, direction="out", channel="instagram", content=p["message"],
                                author="agente", extracted={"action_id": action.id, "private_reply": True}))
        lead.last_outbound_at = lead.last_contact_at = now
        if lead.stage == "novo_lead":
            pipeline.set_stage(session, lead, "primeiro_contato", evidence="Direct enviado ao comentário", actor="executor")
        return {"provider": "instagram", "message_id": mid}

    if t == "notify_new_match":
        res = _send_message(session, action, lead, p["message"])
        if action.property_id and action.property_id not in (lead.interested_property_ids or []):
            lead.interested_property_ids = list(lead.interested_property_ids or []) + [action.property_id]
        if lead.stage in {"qualificado", "em_qualificacao"}:
            pipeline.set_stage(session, lead, "imoveis_apresentados", evidence=f"Imóvel apresentado (ação {action.id})",
                               actor="executor")
        return res

    if t == "captacao_contact":
        from .hunter import materialize_owner_lead
        owner = materialize_owner_lead(session, action)
        return _send_message(session, action, owner, p["message"])

    if t == "campaign":
        sent, skipped = [], []
        for item in p.get("items", []):
            ld = session.get(Lead, item["lead_id"])
            sub = Action(id=f"{action.id}{len(sent) + len(skipped):03d}"[:32], action_type="reactivation_message",
                         payload={"message": item["message"]}, agent=action.agent, objective=action.objective,
                         idempotency_key="sub")
            block, _ = supervisor.message_guardrails(session, sub, ld)
            if block:
                skipped.append({"lead_id": item["lead_id"], "reason": block})
                continue
            if session.scalar(select(OutboundMessage.id).where(OutboundMessage.action_id == sub.id)):
                continue
            mid = integ.whatsapp.send_text(ld.phone, item["message"])
            now = utcnow()
            session.add(OutboundMessage(lead_id=ld.id, to=ld.phone, content=item["message"],
                                        content_hash=supervisor.content_hash(item["message"]),
                                        provider=integ.whatsapp.provider, provider_message_id=mid, action_id=sub.id))
            session.add(Interaction(lead_id=ld.id, direction="out", content=item["message"], author="agente",
                                    extracted={"campaign_action_id": action.id}))
            ld.last_outbound_at = ld.last_contact_at = now
            session.flush()
            sent.append(ld.id)
        return {"sent": len(sent), "skipped": skipped}

    if t == "schedule_visit":
        prop = session.get(Property, action.property_id)
        from datetime import datetime
        when = datetime.fromisoformat(p["when"])
        existing = session.scalar(select(Visit).where(Visit.lead_id == lead.id, Visit.property_id == prop.id,
                                                      Visit.scheduled_at == when))
        if existing:
            return {"visit_id": existing.id, "skipped": "visita já existente"}
        eid = integ.calendar.create_event(f"Visita {prop.code} — {lead.name}", when, 60,
                                          f"Lead {lead.id} / imóvel {prop.code}")
        v = Visit(lead_id=lead.id, property_id=prop.id, scheduled_at=when, calendar_event_id=eid)
        session.add(v)
        session.flush()
        pipeline.set_stage(session, lead, "visita_agendada", evidence=f"Visita {v.id} agendada", actor="executor")
        return {"visit_id": v.id, "calendar": integ.calendar.provider, "event_id": eid}

    if t == "crm_sync":
        ext = integ.crm.upsert_lead({"id": lead.id, "name": lead.name, "stage": lead.stage, "score": lead.score,
                                     "budget_max": (lead.preferences or {}).get("budget_max")})
        return {"crm": integ.crm.provider, "external_id": ext}

    if t == "handoff_to_broker":
        session.add(Interaction(lead_id=lead.id, direction="note", content=p.get("reason", "Transferido para a corretora"),
                                author="sistema"))
        lead.next_action = "Atendimento humano: " + p.get("reason", "")
        lead.next_action_due = utcnow()
        return {"handoff": True}

    if t == "price_change":
        prop = session.get(Property, action.property_id)
        old = prop.price
        prop.price = float(p["new_price"])
        prop.price_history = list(prop.price_history or []) + [{"date": utcnow().isoformat(timespec="seconds"),
                                                                "price": prop.price, "previous": old}]
        # a assinatura (preço/status) muda => o Agente Imobiliário refaz a busca de compradores
        return {"old_price": old, "new_price": prop.price}

    if t == "binding_proposal":
        pipeline.set_stage(session, lead, "proposta_enviada", evidence=f"Proposta aprovada pela corretora (ação {action.id})",
                           actor="corretora")
        return {"registered": True, "note": "Envio formal da proposta é feito pela corretora"}

    if t in {"discount", "financial_commitment", "sign_contract", "publish_listing"}:
        return {"registered": True, "note": "Decisão aprovada e registrada; execução manual pela corretora"}

    if t == "delete_data":
        # anonimização (LGPD) — mantém métricas agregadas sem dados pessoais
        lead.name = "Titular anonimizado"
        lead.phone = lead.email = None
        lead.preferences = {}
        lead.opted_out = True
        for it in lead.interactions:
            it.content = "[removido a pedido do titular]"
        return {"anonymized": True}

    if t == "update_stage":
        changed = pipeline.set_stage(session, lead, p["stage"], evidence=p.get("evidence", ""), actor=action.agent,
                                     allow_regress=p.get("allow_regress", False), lost_reason=p.get("lost_reason"))
        return {"changed": changed}

    if t in {"create_reminder", "record_recommendation", "update_score"}:
        if lead and p.get("next_action"):
            lead.next_action = p["next_action"]
        return {"recorded": True}

    raise ValueError(f"Executor sem implementação para {t}")


def execute(session: Session, action: Action) -> Action:
    lead = session.get(Lead, action.lead_id) if action.lead_id else None
    block = supervisor.pre_execution_check(session, action, lead)
    if block:
        if block.startswith("Interrupção emergencial"):
            return action  # mantém aprovada; executa quando o kill switch for desativado
        action.status = "blocked"
        action.error = block
        audit(session, "supervisor", "execution_blocked", "action", action.id, reason=block)
        return action
    if action.action_type in supervisor.PROACTIVE_TYPES | {"campaign"} and not supervisor.human_sent(action):
        nxt = supervisor.next_window_start(utcnow(), state.get(session, "contact_window"))
        if nxt:
            action.run_after = nxt
            audit(session, "executor", "action_deferred", "action", action.id, until=nxt.isoformat())
            return action
    action.attempts += 1
    try:
        with session.begin_nested():
            res = _execute(session, action, lead)
        action.result = res
        action.status = "executed"
        action.executed_at = utcnow()
        action.error = None
        audit(session, "executor", "action_executed", "action", action.id, type=action.action_type)
    except Exception as exc:
        action.error = f"{type(exc).__name__}: {exc}"
        if action.attempts >= MAX_ATTEMPTS:
            action.status = "failed"
        else:
            action.run_after = utcnow() + timedelta(minutes=5 * 2 ** action.attempts)
        audit(session, "executor", "action_failed", "action", action.id, error=action.error, attempts=action.attempts)
        log.warning("Falha ao executar ação %s: %s", action.id, exc)
    session.flush()
    return action


def run_approved(session: Session, limit: int = 20) -> dict:
    now = utcnow()
    rows = session.scalars(select(Action).where(
        Action.status == "approved", or_(Action.run_after.is_(None), Action.run_after <= now))
        .order_by(Action.priority.desc(), Action.created_at).limit(limit)).all()
    stats = {"executed": 0, "failed": 0, "blocked": 0, "deferred": 0}
    for a in rows:
        execute(session, a)
        if a.status == "executed":
            stats["executed"] += 1
        elif a.status == "failed":
            stats["failed"] += 1
        elif a.status == "blocked":
            stats["blocked"] += 1
        else:
            stats["deferred"] += 1
    return stats
