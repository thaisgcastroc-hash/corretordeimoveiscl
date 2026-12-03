"""Agente Supervisor: valida informações, verifica permissões, identifica riscos e impede ações indevidas.

Toda ação passa por `review()` antes de qualquer execução e por `pre_execution_check()` no momento
da execução (porque condições como descadastramento podem mudar entre a aprovação e o envio).
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..core import permissions, state
from ..core.audit import audit
from ..core.security import detect_injection
from ..db import utcnow
from ..models import Action, Interaction, Lead, OutboundMessage

MESSAGE_TYPES = {"reply_inbound", "send_followup", "notify_new_match", "reactivation_message",
                 "prospecting_first_contact", "captacao_contact"}
# Mensagens proativas (não são resposta a uma mensagem do cliente) — sujeitas a limites de frequência
PROACTIVE_TYPES = MESSAGE_TYPES - {"reply_inbound"}


def content_hash(text: str) -> str:
    return hashlib.sha256(" ".join((text or "").lower().split()).encode()).hexdigest()


def next_window_start(now_utc: datetime, window: dict) -> datetime | None:
    """Retorna None se agora estiver dentro da janela; senão, o próximo início (UTC naive)."""
    tz = ZoneInfo(settings.timezone)
    local = now_utc.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
    days, start, end = set(window["weekdays"]), window["start_hour"], window["end_hour"]
    if local.weekday() in days and start <= local.hour < end:
        return None
    cand = local.replace(hour=start, minute=0, second=0, microsecond=0)
    if local.hour >= start:
        cand += timedelta(days=1)
    for _ in range(8):
        if cand.weekday() in days:
            break
        cand += timedelta(days=1)
    return cand.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def _has_inbound(session: Session, lead_id: str) -> bool:
    return bool(session.scalar(select(func.count()).select_from(Interaction)
                               .where(Interaction.lead_id == lead_id, Interaction.direction == "in")))


def message_guardrails(session: Session, action: Action, lead: Lead | None) -> tuple[str | None, list[str]]:
    """Retorna (bloqueio, notas_de_risco). bloqueio != None => ação não pode ser executada."""
    notes: list[str] = []
    if action.action_type not in MESSAGE_TYPES:
        return None, notes
    text = (action.payload or {}).get("message", "")
    if action.action_type == "captacao_contact":
        if not (action.payload or {}).get("phone"):
            return "Sem contato do proprietário obtido legitimamente", notes
        notes.append("Contato de proprietário a partir de anúncio — confirmar que a fonte autoriza contato")
        return None, notes
    if lead is None:
        return "Ação de mensagem sem lead associado", notes
    if lead.opted_out:
        return "Lead solicitou interrupção de contato (opt-out)", notes
    if message_channel(action, lead) == "instagram":
        if not lead.instagram_id:
            return "Lead sem conta do Instagram vinculada", notes
        if not lead.last_inbound_at or lead.last_inbound_at < utcnow() - timedelta(hours=24):
            return "Fora da janela de 24 h do Instagram (o cliente precisa mandar mensagem antes)", notes
    elif not lead.phone:
        return "Lead sem telefone autorizado", notes
    if lead.stage == "venda_concluida" and action.action_type in PROACTIVE_TYPES:
        return "Venda concluída — sem follow-up comercial automático", notes
    if not lead.consent and not _has_inbound(session, lead.id):
        notes.append("Sem registro de consentimento e o lead nunca iniciou conversa: exige base legal (LGPD)")
    now = utcnow()
    # Mensagem idêntica nos últimos 7 dias
    h = content_hash(text)
    dup = session.scalar(select(func.count()).select_from(OutboundMessage).where(
        OutboundMessage.lead_id == lead.id, OutboundMessage.content_hash == h,
        OutboundMessage.created_at >= now - timedelta(days=7)))
    if dup:
        return "Mensagem idêntica já enviada a este lead nos últimos 7 dias", notes
    if action.action_type in PROACTIVE_TYPES:
        freq = state.get(session, "frequency")
        sent_7d = session.scalar(select(func.count()).select_from(OutboundMessage).where(
            OutboundMessage.lead_id == lead.id, OutboundMessage.created_at >= now - timedelta(days=7))) or 0
        if sent_7d >= freq["max_outbound_per_7d"]:
            return f"Limite de frequência: {sent_7d} mensagens nos últimos 7 dias", notes
        if lead.last_outbound_at and lead.last_outbound_at > now - timedelta(hours=freq["min_hours_between"]):
            return f"Intervalo mínimo de {freq['min_hours_between']}h entre mensagens não respeitado", notes
        since = lead.last_inbound_at or datetime(1970, 1, 1)
        unanswered = session.scalar(select(func.count()).select_from(OutboundMessage).where(
            OutboundMessage.lead_id == lead.id, OutboundMessage.created_at > since)) or 0
        if unanswered >= freq["max_unanswered_followups"]:
            return f"Interrupção automática: {unanswered} mensagens sem resposta", notes
    return None, notes


def review(session: Session, action: Action, lead: Lead | None) -> Action:
    mode = state.mode(session)
    auto_allowed = state.get(session, "auto_allowed")["types"]
    risk: list[str] = list(action.risk_notes or [])

    block, notes = message_guardrails(session, action, lead)
    risk += notes
    if block:
        action.status = "blocked"
        action.error = block
        action.risk_notes = risk
        audit(session, "supervisor", "action_blocked", "action", action.id, reason=block, type=action.action_type)
        return action

    decision = permissions.evaluate(action.action_type, mode, auto_allowed)
    action.permission_required = decision.permission
    final = decision.decision

    # Indícios de manipulação: nunca executar automaticamente
    payload_text = " ".join(str(v) for v in (action.payload or {}).values() if isinstance(v, str))
    if (action.payload or {}).get("source_flagged") or detect_injection(payload_text):
        risk.append("Origem contém possível instrução maliciosa (prompt injection) — revisão humana obrigatória")
        if final == "execute":
            final = "needs_approval"
    if any("LGPD" in n for n in notes) and final == "execute":
        final = "needs_approval"
    if state.kill_switch_active(session) and final == "execute":
        risk.append("Interrupção emergencial ativa — nenhuma execução automática")
        final = "needs_approval"
    if final == "execute" and action.action_type in MESSAGE_TYPES and manual_sending() \
            and message_channel(action, lead) == "whatsapp":
        # sem API do WhatsApp quem envia é a corretora: nada pode ser marcado como enviado automaticamente
        final = "needs_approval"

    if final == "execute":
        action.status = "approved"
        action.decided_by = f"auto:{decision.permission}"
        action.decided_at = utcnow()
    elif final == "needs_approval":
        action.status = "pending_approval"
    elif final == "record_only":
        action.status = "recorded"
    else:
        action.status = "blocked"
        action.error = decision.reason
    action.risk_notes = risk
    action.decision_note = decision.reason
    audit(session, "supervisor", "action_reviewed", "action", action.id, type=action.action_type,
          status=action.status, permission=decision.permission, mode=mode)
    return action


def manual_sending() -> bool:
    from ..integrations.channels import get_integrations
    return get_integrations().whatsapp.provider == "manual"


def message_channel(action: Action, lead: Lead | None) -> str:
    """Canal da mensagem: Instagram quando a conversa veio de lá (ou o cliente só tem Instagram)."""
    if (action.payload or {}).get("channel") == "instagram":
        return "instagram"
    if lead is not None and not lead.phone and lead.instagram_id:
        return "instagram"
    return "whatsapp"


def human_sent(action: Action) -> bool:
    """A corretora aprovou e enviou pelo próprio WhatsApp: o envio já aconteceu, só falta registrar."""
    if (action.payload or {}).get("channel") == "instagram":
        return False
    return (action.action_type in MESSAGE_TYPES and manual_sending()
            and not (action.decided_by or "auto").startswith("auto"))


def pre_execution_check(session: Session, action: Action, lead: Lead | None) -> str | None:
    """Revalida no momento da execução. Retorna motivo de bloqueio ou None."""
    if human_sent(action):
        return None if action.status == "approved" else f"Ação não aprovada (status={action.status})"
    if state.kill_switch_active(session):
        return "Interrupção emergencial ativa"
    if action.status != "approved":
        return f"Ação não aprovada (status={action.status})"
    block, _ = message_guardrails(session, action, lead)
    return block
