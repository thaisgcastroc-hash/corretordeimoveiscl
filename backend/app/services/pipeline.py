"""Atualização do pipeline baseada em evidências reais das interações."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..core.audit import audit
from ..db import utcnow
from ..models import STAGE_KEYS, Lead

ORDER = {s: i for i, s in enumerate(STAGE_KEYS[:11])}


def set_stage(session: Session, lead: Lead, new_stage: str, *, evidence: str, actor: str,
              allow_regress: bool = False, lost_reason: str | None = None) -> bool:
    if new_stage not in STAGE_KEYS:
        raise ValueError(f"Etapa inválida: {new_stage}")
    old = lead.stage
    if old == new_stage:
        return False
    # Não regride automaticamente (ex.: lead em negociação que manda nova mensagem não volta a 'em qualificação')
    if (not allow_regress and old in ORDER and new_stage in ORDER and ORDER[new_stage] < ORDER[old]):
        return False
    if old in {"venda_concluida"} and not allow_regress:
        return False
    lead.stage = new_stage
    lead.stage_changed_at = utcnow()
    if new_stage in ORDER:
        lead.max_stage_index = max(lead.max_stage_index or 0, ORDER[new_stage])
    if new_stage == "oportunidade_perdida":
        lead.lost_reason = lost_reason or lead.lost_reason or "não informado"
    audit(session, actor, "stage_changed", "lead", lead.id, old=old, new=new_stage, evidence=evidence)
    return True


def advance_from_extraction(session: Session, lead: Lead, extracted: dict, qualified: bool, actor: str = "sdr") -> str | None:
    """Regras de avanço automático a partir de uma mensagem recebida."""
    changed = None
    if lead.stage in {"novo_lead", "primeiro_contato"}:
        if set_stage(session, lead, "em_qualificacao", evidence="Lead respondeu e informou preferências", actor=actor):
            changed = "em_qualificacao"
    if qualified and lead.stage in {"novo_lead", "primeiro_contato", "em_qualificacao"}:
        if set_stage(session, lead, "qualificado", evidence="Informou orçamento, região, quartos, prazo/forma de pagamento", actor=actor):
            changed = "qualificado"
    if extracted.get("proposal_signal") and lead.stage in {"visita_realizada"}:
        if set_stage(session, lead, "negociacao", evidence="Lead mencionou proposta após visita", actor=actor):
            changed = "negociacao"
    if lead.stage in {"nutricao", "oportunidade_perdida"} and (extracted.get("buy_intent") or extracted.get("wants_visit")) \
            and not lead.opted_out:
        if set_stage(session, lead, "em_qualificacao", evidence="Lead reativado demonstrou novo interesse",
                     actor=actor, allow_regress=True):
            changed = "em_qualificacao"
    return changed
