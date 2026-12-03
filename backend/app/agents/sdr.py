"""Agente SDR: atendimento inicial, qualificação progressiva e classificação de leads."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.audit import audit
from ..core.security import detect_injection, sanitize_external
from ..db import utcnow
from ..models import Action, Interaction, Lead, Property
from ..services import messaging, pipeline, qualification, scoring
from ..services.matching import best_matches
from .base import propose

AGENT = "sdr"


def _asked_recently(lead: Lead) -> set[str]:
    since = utcnow() - timedelta(days=3)
    asked = set()
    for it in lead.interactions:
        if it.direction == "out" and it.created_at >= since:
            for slot, q in qualification.QUESTIONS.items():
                if q[:40] in it.content:
                    asked.add(slot)
    return asked


def handle_inbound(session: Session, lead: Lead, text: str, *, channel: str = "whatsapp",
                   external_id: str | None = None, run_id: str | None = None) -> dict:
    """Processa mensagem recebida: registra, extrai, atualiza memória/score/pipeline e propõe resposta."""
    if external_id and session.scalar(select(Interaction.id).where(Interaction.external_id == external_id)):
        return {"duplicate": True}
    clean = sanitize_external(text)
    flags = detect_injection(clean)
    extracted = qualification.extract(clean)
    it = Interaction(lead_id=lead.id, direction="in", channel=channel, content=clean, author="lead",
                     flagged_injection=bool(flags), extracted=extracted, external_id=external_id)
    session.add(it)
    now = utcnow()
    first_contact = lead.last_outbound_at is None
    lead.last_inbound_at = lead.last_contact_at = now
    session.flush()
    session.refresh(lead)
    result: dict = {"interaction_id": it.id, "extracted": extracted, "injection_flags": flags, "actions": []}

    if flags:
        audit(session, AGENT, "injection_detected", "lead", lead.id, patterns=len(flags))

    # Opt-out: respeitado imediatamente, sem depender de aprovação
    if extracted.get("opt_out"):
        lead.opted_out = True
        lead.opted_out_at = now
        lead.consent = False
        pipeline.set_stage(session, lead, "oportunidade_perdida", evidence="Lead pediu para não receber mensagens",
                           actor=AGENT, allow_regress=True, lost_reason="Solicitou interrupção de contato")
        pending = session.scalars(select(Action).where(Action.lead_id == lead.id,
                                                       Action.status.in_(["proposed", "pending_approval", "approved"]))).all()
        for a in pending:
            a.status = "blocked"
            a.error = "Cancelada: lead solicitou interrupção de contato"
        audit(session, AGENT, "opt_out", "lead", lead.id, cancelled_actions=len(pending))
        result["opt_out"] = True
        return result

    # Memória: preferências e objeções
    lead.preferences = qualification.merge_preferences(lead.preferences, extracted)
    if extracted.get("objections"):
        lead.objections = sorted(set(lead.objections or []) | set(extracted["objections"]))
    qualified = qualification.is_qualified(lead.preferences)
    changed = pipeline.advance_from_extraction(session, lead, extracted, qualified)
    props = session.scalars(select(Property)).all()
    old, new = scoring.rescore(lead, props)
    result.update({"stage_changed_to": changed, "score": {"old": old, "new": new, "class": lead.temperature}})

    # Decide a resposta
    data_used = {"preferences": lead.preferences, "stage": lead.stage, "score": lead.score}
    if flags:
        a = propose(session, agent=AGENT, action_type="handoff_to_broker", lead=lead, run_id=run_id,
                    objective="Mensagem com possível tentativa de manipulação — atendimento humano",
                    idem=("inj", it.id), payload={"reason": "Mensagem sinalizada como possível instrução maliciosa",
                                                  "source_flagged": True}, data_used={"interaction": it.id}, priority=80)
        if a:
            result["actions"].append(a.id)
        return result

    if extracted.get("proposal_signal") and lead.stage in {"visita_realizada", "negociacao", "proposta_enviada"}:
        a = propose(session, agent=AGENT, action_type="handoff_to_broker", lead=lead, run_id=run_id,
                    objective="Cliente falou em proposta — corretora deve conduzir a negociação",
                    idem=("proposal", it.id), payload={"reason": "Cliente mencionou proposta"}, priority=90)
        if a:
            result["actions"].append(a.id)
        return result

    matches = []
    if qualified:
        ms = best_matches(lead, props, limit=3, min_pct=70)
        ids = [m["property_id"] for m in ms]
        matches = [session.get(Property, i) for i in ids]
        data_used["matches"] = [{"code": m["code"], "compatibility": m["compatibility"]} for m in ms]
    slot, question = qualification.next_question(lead.preferences, _asked_recently(lead))
    text_out, gen = messaging.reply_qualification(session, lead, question, matches, first_contact)
    payload = {"channel": "instagram" if channel == "instagram" else "whatsapp",
               "message": text_out, "generated_by": gen, "question_slot": slot,
               "property_ids": [m.id for m in matches]}
    a = propose(session, agent=AGENT, action_type="reply_inbound", lead=lead, run_id=run_id,
                objective=("Apresentar imóveis compatíveis" if matches else f"Qualificar: {slot or 'confirmar interesse'}"),
                idem=("reply", it.id), payload=payload, data_used=data_used, priority=60 + lead.score // 5)
    if a:
        result["actions"].append(a.id)

    if extracted.get("wants_visit") and matches:
        target = matches[0]
        when = _suggest_slot(now)
        a2 = propose(session, agent=AGENT, action_type="schedule_visit", lead=lead, property_id=target.id,
                     run_id=run_id, objective=f"Agendar visita ao {target.code}", idem=("visit", it.id),
                     payload={"when": when.isoformat(), "note": "Horário sugerido; confirmar com cliente e proprietário"},
                     data_used={"property": target.code}, priority=85)
        if a2:
            result["actions"].append(a2.id)
    if lead.temperature == "prioritario":
        a3 = propose(session, agent=AGENT, action_type="handoff_to_broker", lead=lead, run_id=run_id,
                     objective="Oportunidade prioritária — atenção da corretora", idem=("prio", lead.id, now.date()),
                     payload={"reason": f"Lead atingiu {lead.score} pontos"}, priority=95)
        if a3:
            result["actions"].append(a3.id)
    return result


def _suggest_slot(now):
    """Próximo dia útil às 10h (horário local ~ 13h UTC). Sempre sujeito à confirmação humana."""
    d = now + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.replace(hour=13, minute=0, second=0, microsecond=0)


def rescore_all(session: Session) -> dict:
    props = session.scalars(select(Property)).all()
    leads = session.scalars(select(Lead).where(Lead.lead_type != "vendedor")).all()
    changes = []
    for lead in leads:
        old, new = scoring.rescore(lead, props)
        if old != new:
            changes.append({"lead_id": lead.id, "old": old, "new": new})
    return {"rescored": len(leads), "changed": len(changes), "changes": changes[:20]}
