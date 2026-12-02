"""Agente Orquestrador — ciclo OBSERVAR → ANALISAR → PLANEJAR → VALIDAR → EXECUTAR → REGISTRAR → AVALIAR.

Cada fase é registrada em AgentRun.phases com objetivo, dados usados, resultado e erros.
Os demais agentes são módulos lógicos chamados aqui (mesmo processo; ver ARCHITECTURE.md).
"""
from __future__ import annotations

import logging
import traceback

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import queue, state
from ..core.audit import audit
from ..db import utcnow
from ..models import Action, AgentRun, Lead, Task
from . import analyst, executor, followup, market, property_agent, sdr

log = logging.getLogger("imob.orchestrator")


def _phase(run: AgentRun, name: str, objective: str, **data):
    phases = dict(run.phases or {})
    phases[name] = {"objective": objective, "at": utcnow().isoformat(timespec="seconds"), **data}
    run.phases = phases


def task_handlers() -> dict:
    """Handlers da fila persistente (tarefas agendadas/assíncronas)."""
    def _cycle(session, payload):
        r = run_cycle(session, trigger=payload.get("trigger", "fila"))
        return {"run_id": r.id, "status": r.status}

    def _rescore(session, payload):
        return sdr.rescore_all(session)

    def _scan(session, payload):
        return property_agent.scan_new_properties(session)

    def _followups(session, payload):
        return followup.run(session)

    def _crm_sync(session, payload):
        lead = session.get(Lead, payload["lead_id"])
        from .base import propose
        a = propose(session, agent="orquestrador", action_type="crm_sync", lead=lead,
                    objective="Sincronizar lead com CRM", idem=("crm", lead.stage, lead.score))
        return {"action_id": a.id if a else None}

    def _c2s(session, payload):
        from .hunter import sync_c2s
        return sync_c2s(session)

    return {"c2s_sync": _c2s, "agent_cycle": _cycle, "rescore_all": _rescore, "scan_properties": _scan, "followups": _followups,
            "crm_sync": _crm_sync}


def run_cycle(session: Session, trigger: str = "manual") -> AgentRun:
    run = AgentRun(trigger=trigger, mode=state.mode(session))
    session.add(run)
    session.flush()
    limits = state.get(session, "limits")

    # OBSERVAR
    if state.kill_switch_active(session):
        run.status = "aborted"
        run.finished_at = utcnow()
        _phase(run, "observar", "Verificar estado operacional", result="Interrupção emergencial ativa — ciclo abortado")
        audit(session, "orquestrador", "cycle_aborted", "run", run.id, reason="kill_switch")
        return run
    obs = {
        "mode": run.mode,
        "leads_ativos": session.scalar(select(func.count()).select_from(Lead).where(
            Lead.stage.notin_(["venda_concluida", "oportunidade_perdida"]), Lead.opted_out.is_(False))),
        "acoes_pendentes_aprovacao": session.scalar(select(func.count()).select_from(Action)
                                                    .where(Action.status == "pending_approval")),
        "acoes_aprovadas_a_executar": session.scalar(select(func.count()).select_from(Action)
                                                     .where(Action.status == "approved")),
        "tarefas_na_fila": session.scalar(select(func.count()).select_from(Task).where(Task.status == "pending")),
    }
    _phase(run, "observar", "Consultar estado operacional e pendências", data_used=obs)

    errors: list[str] = []

    def guarded(name, fn):
        try:
            with session.begin_nested():
                return fn()
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}: {e}")
            log.error("Erro em %s: %s\n%s", name, e, traceback.format_exc())
            return {"error": str(e)}

    # ANALISAR
    rescore = guarded("rescore", lambda: sdr.rescore_all(session))
    mk = guarded("mercado", lambda: market.health(session))
    bn = guarded("analista", lambda: analyst.bottlenecks(session))
    _phase(run, "analisar", "Atualizar scores, saúde dos dados de mercado e gargalos",
           result={"rescore": {k: v for k, v in (rescore or {}).items() if k != "changes"},
                   "mercado": mk, "gargalos": (bn or {}).get("findings")})

    # PLANEJAR (agentes propõem ações; cada proposta já passa pelo Supervisor = VALIDAR)
    before = session.scalar(select(func.count()).select_from(Action)) or 0
    scan = guarded("imobiliario", lambda: property_agent.scan_new_properties(session, run_id=run.id))
    fu = guarded("followup", lambda: followup.run(session, run_id=run.id))
    created = (session.scalar(select(func.count()).select_from(Action)) or 0) - before
    _phase(run, "planejar", "Gerar ações a partir de gatilhos e novos imóveis",
           result={"imobiliario": scan, "followup": fu, "acoes_criadas": created})

    # VALIDAR
    new_actions = session.scalars(select(Action).where(Action.run_id == run.id)).all()
    by_status: dict[str, int] = {}
    for a in new_actions:
        by_status[a.status] = by_status.get(a.status, 0) + 1
    if len(new_actions) > limits["max_actions_per_cycle"]:
        # excedente vai para aprovação humana em vez de execução automática
        for a in sorted(new_actions, key=lambda x: x.priority)[: len(new_actions) - limits["max_actions_per_cycle"]]:
            if a.status == "approved":
                a.status = "pending_approval"
                a.risk_notes = list(a.risk_notes or []) + ["Limite de ações por ciclo excedido"]
    _phase(run, "validar", "Supervisor: permissões, consentimento, frequência, riscos", result=by_status)

    # EXECUTAR (somente ações aprovadas — por regra pré-autorizada ou pela corretora)
    ex = guarded("executor", lambda: executor.run_approved(session, limit=limits["max_executions_per_cycle"]))
    q = guarded("fila", lambda: queue.process_due(session, {k: v for k, v in task_handlers().items()
                                                             if k != "agent_cycle"}))
    _phase(run, "executar", "Executar ações aprovadas e tarefas vencidas", result={"acoes": ex, "fila": q})

    # REGISTRAR + AVALIAR
    pending = session.scalar(select(func.count()).select_from(Action).where(Action.status == "pending_approval"))
    run.summary = {"acoes_criadas": created, "por_status": by_status, "execucao": ex,
                   "pendentes_aprovacao": pending, "recomendacoes": (bn or {}).get("recommendations", [])[:5],
                   "proxima_acao": "Corretora revisar ações pendentes no painel" if pending else "Nenhuma pendência"}
    _phase(run, "avaliar", "Avaliar resultado do ciclo e definir próxima ação", result=run.summary)
    run.errors = errors
    run.status = "done" if not errors else "done_with_errors"
    run.finished_at = utcnow()
    audit(session, "orquestrador", "cycle_finished", "run", run.id, created=created, errors=len(errors))
    return run
