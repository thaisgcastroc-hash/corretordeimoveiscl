from __future__ import annotations

import hmac
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents import analyst, command, executor, hunter, market, negotiation, orchestrator, property_agent, sdr
from ..agents.base import propose
from ..config import settings
from ..core import auth, permissions, queue, state
from ..core.audit import audit
from ..core.security import mask_email, mask_phone
from ..db import get_session, utcnow
from ..integrations.channels import get_integrations, verify_meta_signature, wa_link
from ..integrations.llm import get_llm
from ..models import STAGES, Action, AgentRun, AuditLog, Interaction, Lead, Opportunity, Property, Task, User, Visit
from ..services import pipeline, scoring
from ..services.matching import match


def operator(user: User = Depends(auth.can_operate)) -> str:
    return user.email


def admin_actor(user: User = Depends(auth.admin_only)) -> str:
    return user.email


def require_webhook_secret(x_webhook_secret: str | None = Header(default=None)):
    """Formulários, n8n e parceiros enviam o segredo compartilhado WEBHOOK_SECRET."""
    if not settings.webhook_secret:
        raise HTTPException(503, "WEBHOOK_SECRET não configurado no servidor")
    if not hmac.compare_digest(x_webhook_secret or "", settings.webhook_secret):
        raise HTTPException(401, "Segredo do webhook inválido")
    return "webhook"


def require_cron_secret(x_cron_secret: str | None = Header(default=None)):
    if not settings.cron_secret:
        raise HTTPException(503, "CRON_SECRET não configurado no servidor")
    if not hmac.compare_digest(x_cron_secret or "", settings.cron_secret):
        raise HTTPException(401, "Segredo do agendador inválido")
    return "agendador"


# Rotas públicas: saúde mínima, login e webhooks (cada um com sua própria autenticação)
public = APIRouter(prefix="/api")
# Todas as demais exigem usuário autenticado
api = APIRouter(prefix="/api", dependencies=[Depends(auth.current_user)])
DB = Depends(get_session)


# ------------------------------------------------------------------ serialização
def lead_out(lead: Lead, full: bool = False) -> dict:
    d = {"id": lead.id, "name": lead.name, "phone": mask_phone(lead.phone), "email": mask_email(lead.email),
         "source": lead.source, "lead_type": lead.lead_type, "stage": lead.stage, "score": lead.score,
         "temperature": lead.temperature, "owner": lead.owner, "next_action": lead.next_action,
         "next_action_due": lead.next_action_due.isoformat() if lead.next_action_due else None,
         "consent": lead.consent, "opted_out": lead.opted_out, "lost_reason": lead.lost_reason,
         "preferences": lead.preferences, "objections": lead.objections, "is_fictitious": lead.is_fictitious,
         "instagram_username": lead.instagram_username,
         "last_contact_at": lead.last_contact_at.isoformat() if lead.last_contact_at else None,
         "created_at": lead.created_at.isoformat()}
    if full:
        d["score_breakdown"] = lead.score_breakdown
        d["consent_source"] = lead.consent_source
        d["interested_property_ids"] = lead.interested_property_ids
        d["interactions"] = [{"id": i.id, "direction": i.direction, "channel": i.channel, "content": i.content,
                              "author": i.author, "flagged_injection": i.flagged_injection,
                              "created_at": i.created_at.isoformat()} for i in lead.interactions]
    return d


def prop_out(p: Property) -> dict:
    return {"photos": [ph.id for ph in p.photos], "id": p.id, "code": p.code, "published": bool(p.published), "description": p.description, "title": p.title, "neighborhood": p.neighborhood, "type": p.property_type,
            "bedrooms": p.bedrooms, "suites": p.suites, "parking": p.parking, "area_m2": p.area_m2, "price": p.price,
            "price_per_m2": p.price_per_m2, "condo_fee": p.condo_fee, "iptu_year": p.iptu_year,
            "condition": p.condition, "features": p.features, "status": p.status,
            "availability_confirmed_at": p.availability_confirmed_at.isoformat() if p.availability_confirmed_at else None,
            "price_history": p.price_history, "listed_at": p.listed_at.isoformat(), "is_fictitious": p.is_fictitious}


MESSAGE_ACTIONS = {"reply_inbound", "send_followup", "notify_new_match", "reactivation_message",
                   "prospecting_first_contact", "captacao_contact"}


def action_out(a: Action, session: Session | None = None, with_contact: bool = False) -> dict:
    d = {"id": a.id, "agent": a.agent, "type": a.action_type,
         "type_label": permissions.ALL_ACTIONS.get(a.action_type, a.action_type), "objective": a.objective,
         "lead_id": a.lead_id, "property_id": a.property_id, "payload": a.payload, "data_used": a.data_used,
         "priority": a.priority, "permission_required": a.permission_required, "status": a.status,
         "risk_notes": a.risk_notes, "result": a.result, "error": a.error, "decision_note": a.decision_note,
         "decided_by": a.decided_by, "created_at": a.created_at.isoformat(),
         "run_after": a.run_after.isoformat() if a.run_after else None,
         "executed_at": a.executed_at.isoformat() if a.executed_at else None}
    if session is not None and a.lead_id:
        lead = session.get(Lead, a.lead_id)
        d["lead_name"] = lead.name if lead else None
        if with_contact and lead and not lead.opted_out and a.action_type in MESSAGE_ACTIONS:
            d["wa_phone"] = wa_link(lead.phone) and "".join(c for c in lead.phone if c.isdigit())
    if with_contact and a.action_type == "captacao_contact" and (a.payload or {}).get("phone"):
        d["wa_phone"] = wa_link(a.payload["phone"]) and "".join(c for c in a.payload["phone"] if c.isdigit())
    return d


# ------------------------------------------------------------------ sistema
@public.get("/health")
def health():
    return {"ok": True}


@api.get("/status")
def status(session: Session = DB):
    return {"ok": True, "mode": state.mode(session), "kill_switch": state.get(session, "kill_switch"),
            "integrations": get_integrations().status(), "llm": get_llm().name, "time": utcnow().isoformat()}


class ModeIn(BaseModel):
    mode: int = Field(ge=1, le=4)


@api.post("/settings/mode")
def set_mode(body: ModeIn, session: Session = DB, actor=Depends(admin_actor)):
    state.put(session, "mode", {"value": body.mode})
    audit(session, actor, "mode_changed", details_mode=body.mode)
    return {"mode": body.mode}


class KillIn(BaseModel):
    active: bool
    reason: str | None = None


@api.post("/settings/kill-switch")
def kill_switch(body: KillIn, session: Session = DB, actor=Depends(admin_actor)):
    state.put(session, "kill_switch", {"active": body.active, "reason": body.reason})
    audit(session, actor, "kill_switch", active=body.active, reason=body.reason)
    return state.get(session, "kill_switch")


@api.get("/settings")
def get_settings(session: Session = DB):
    return {k: state.get(session, k) for k in state.DEFAULTS}


class SettingIn(BaseModel):
    value: dict


@api.put("/settings/{key}")
def put_setting(key: str, body: SettingIn, session: Session = DB, actor=Depends(admin_actor)):
    if key not in state.DEFAULTS or key in {"mode", "kill_switch"}:
        raise HTTPException(400, "Configuração inválida")
    if key == "auto_allowed":
        bad = [t for t in body.value.get("types", []) if t in permissions.ALWAYS_APPROVAL]
        if bad:
            raise HTTPException(400, f"Ações críticas não podem ser pré-autorizadas: {bad}")
    state.put(session, key, body.value)
    audit(session, actor, "setting_changed", key=key)
    return state.get(session, key)


# ------------------------------------------------------------------ dashboard / análise
@api.get("/dashboard")
def dashboard(session: Session = DB, days: int | None = None):
    return analyst.dashboard(session, days)


@api.get("/analysis/bottlenecks")
def bottlenecks(session: Session = DB):
    return analyst.bottlenecks(session)


@api.get("/analysis/prioritize-listings")
def prioritize(session: Session = DB):
    return analyst.prioritize_listings(session)


# ------------------------------------------------------------------ leads
@api.get("/stages")
def stages():
    return [{"key": k, "label": v} for k, v in STAGES]


@api.get("/leads")
def list_leads(session: Session = DB, stage: str | None = None, temperature: str | None = None,
               q: str | None = None, limit: int = Query(200, le=500)):
    stmt = select(Lead)
    if stage:
        stmt = stmt.where(Lead.stage == stage)
    if temperature:
        stmt = stmt.where(Lead.temperature == temperature)
    if q:
        stmt = stmt.where(Lead.name.ilike(f"%{q}%"))
    return [lead_out(lead) for lead in session.scalars(stmt.order_by(Lead.score.desc()).limit(limit)).all()]


@api.get("/leads/{lead_id}")
def get_lead(lead_id: str, session: Session = DB, user: User = Depends(auth.current_user)):
    lead = session.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    d = lead_out(lead, full=True)
    if user.role != "assistente" and not lead.opted_out and wa_link(lead.phone):
        d["wa_phone"] = "".join(c for c in lead.phone if c.isdigit())
    d["matches"] = property_agent.recommend_for_lead(session, lead)
    d["actions"] = [action_out(a) for a in session.scalars(select(Action).where(Action.lead_id == lead.id)
                                                           .order_by(Action.created_at.desc()).limit(30)).all()]
    return d


class LeadIn(BaseModel):
    name: str
    phone: str | None = None
    email: str | None = None
    source: str = "importacao_manual"
    lead_type: str = "comprador"
    consent: bool = False
    consent_text: str | None = None
    message: str | None = None
    preferences: dict = Field(default_factory=dict)
    cost: float | None = None


@api.post("/leads")
def create_lead(body: LeadIn, session: Session = DB, actor=Depends(operator)):
    return hunter.ingest_lead(session, body.model_dump())


class StageIn(BaseModel):
    stage: str
    evidence: str
    lost_reason: str | None = None
    deal_value: float | None = None


@api.post("/leads/{lead_id}/stage")
def change_stage(lead_id: str, body: StageIn, session: Session = DB, actor=Depends(operator)):
    lead = session.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    if not body.evidence.strip():
        raise HTTPException(400, "Informe a evidência da mudança de etapa")
    changed = pipeline.set_stage(session, lead, body.stage, evidence=body.evidence, actor=actor, allow_regress=True,
                                 lost_reason=body.lost_reason)
    if body.deal_value:
        lead.deal_value = body.deal_value
        lead.commission_pct = lead.commission_pct or 5.0
    scoring.rescore(lead, session.scalars(select(Property)).all())
    return {"changed": changed, "lead": lead_out(lead)}


class InboundIn(BaseModel):
    text: str
    channel: str = "whatsapp"
    external_id: str | None = None


@api.post("/leads/{lead_id}/inbound")
def simulate_inbound(lead_id: str, body: InboundIn, session: Session = DB, actor=Depends(operator)):
    """Registra mensagem recebida (simulação/integração) e dispara o SDR."""
    lead = session.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    return sdr.handle_inbound(session, lead, body.text, channel=body.channel, external_id=body.external_id)


@api.get("/leads/{lead_id}/score")
def lead_score(lead_id: str, session: Session = DB):
    lead = session.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    return scoring.compute(lead, session.scalars(select(Property)).all(), scoring.lead_signals(lead))


@api.post("/leads/{lead_id}/delete-request")
def delete_request(lead_id: str, session: Session = DB, actor=Depends(operator)):
    """Solicitação de exclusão (LGPD) — gera ação 'delete_data' que exige aprovação."""
    lead = session.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    a = propose(session, agent="supervisor", action_type="delete_data", lead=lead,
                objective="Anonimizar dados pessoais a pedido do titular", idem=("delete",))
    return {"action": action_out(a) if a else None}


# ------------------------------------------------------------------ imóveis
@api.get("/properties")
def list_properties(session: Session = DB, neighborhood: str | None = None, status: str | None = None):
    stmt = select(Property)
    if neighborhood:
        stmt = stmt.where(Property.neighborhood == neighborhood)
    if status:
        stmt = stmt.where(Property.status == status)
    return [prop_out(p) for p in session.scalars(stmt.order_by(Property.code)).all()]


class PropertyIn(BaseModel):
    code: str | None = None
    title: str
    neighborhood: str
    property_type: str = "apartamento"
    bedrooms: int
    suites: int = 0
    parking: int = 0
    area_m2: float
    price: float
    condo_fee: float | None = None
    iptu_year: float | None = None
    condition: str = "bom"
    features: list[str] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=3000)
    commission_pct: float = 5.0
    availability_confirmed: bool = True


@api.post("/properties")
def create_property(body: PropertyIn, session: Session = DB, actor=Depends(operator)):
    if not body.code:
        n = (session.scalar(select(func.count()).select_from(Property)) or 0) + 1
        while session.scalar(select(Property.id).where(Property.code == f"IMV-{n:03d}")):
            n += 1
        body.code = f"IMV-{n:03d}"
    body.code = body.code.strip().upper()
    if session.scalar(select(Property).where(Property.code == body.code)):
        raise HTTPException(409, "Código já cadastrado")
    data = body.model_dump()
    confirmed = data.pop("availability_confirmed")
    p = Property(**data, availability_confirmed_at=utcnow() if confirmed else None,
                 price_history=[{"date": utcnow().isoformat(timespec="seconds"), "price": body.price}])
    session.add(p)
    session.flush()
    audit(session, actor, "property_created", "property", p.id, code=p.code)
    scan = property_agent.scan_new_properties(session)  # busca reversa imediata de compradores
    return {"property": prop_out(p), "buyer_scan": scan}


@api.get("/properties/{pid}/buyers")
def property_buyers(pid: str, session: Session = DB, min_pct: int = 60):
    p = session.get(Property, pid) or session.scalar(select(Property).where(Property.code == pid))
    if not p:
        raise HTTPException(404)
    return property_agent.buyers_for(session, p, min_pct=min_pct)


class PriceIn(BaseModel):
    new_price: float = Field(gt=0)
    reason: str = ""
    apply_now: bool = True


@api.post("/properties/{pid}/price-change")
def request_price_change(pid: str, body: PriceIn, session: Session = DB, actor=Depends(operator)):
    p = session.get(Property, pid)
    if not p:
        raise HTTPException(404)
    a = propose(session, agent="imobiliario", action_type="price_change", property_id=p.id,
                objective=f"Alterar preço de {p.code} para R$ {body.new_price:,.0f}".replace(",", "."),
                idem=("price", body.new_price, utcnow().isoformat()), payload={"new_price": body.new_price, "reason": body.reason})
    if a and body.apply_now and a.status == "pending_approval":
        a.status, a.decided_by, a.decided_at = "approved", actor, utcnow()
        a.decision_note = "Alterado pela própria corretora no app"
        executor.execute(session, a)
    return {"action": action_out(a) if a else None, "property": prop_out(p)}


@api.post("/properties/{pid}/confirm-availability")
def confirm_availability(pid: str, session: Session = DB, actor=Depends(operator)):
    p = session.get(Property, pid)
    if not p:
        raise HTTPException(404)
    p.availability_confirmed_at = utcnow()
    audit(session, actor, "availability_confirmed", "property", p.id)
    return prop_out(p)


@api.get("/match/{lead_id}/{pid}")
def match_one(lead_id: str, pid: str, session: Session = DB):
    lead, p = session.get(Lead, lead_id), session.get(Property, pid)
    if not lead or not p:
        raise HTTPException(404)
    return match(lead.preferences, p)


# ------------------------------------------------------------------ ações / aprovação
@api.get("/actions")
def list_actions(session: Session = DB, status: str | None = None, limit: int = Query(100, le=500),
                 user: User = Depends(auth.current_user)):
    stmt = select(Action)
    if status:
        stmt = stmt.where(Action.status == status)
    rows = session.scalars(stmt.order_by(Action.priority.desc(), Action.created_at.desc()).limit(limit)).all()
    # telefone completo só para quem pode enviar (corretora/admin), e só para montar o link do WhatsApp
    return [action_out(a, session, with_contact=user.role != "assistente") for a in rows]


class DecisionIn(BaseModel):
    decision: str  # approve | reject
    note: str | None = None
    edited_message: str | None = None
    execute_now: bool = True


@api.post("/actions/{action_id}/decision")
def decide(action_id: str, body: DecisionIn, session: Session = DB, actor=Depends(operator)):
    a = session.get(Action, action_id)
    if not a:
        raise HTTPException(404)
    if a.status not in {"pending_approval", "recorded"}:
        raise HTTPException(409, f"Ação não está aguardando decisão (status={a.status})")
    a.decided_by, a.decided_at, a.decision_note = actor, utcnow(), body.note
    if body.decision == "reject":
        a.status = "rejected"
        audit(session, actor, "action_rejected", "action", a.id, note=body.note)
        return action_out(a)
    if body.decision != "approve":
        raise HTTPException(400, "decision deve ser approve ou reject")
    if body.edited_message:
        payload = dict(a.payload or {})
        payload["original_message"] = payload.get("message")
        payload["message"] = body.edited_message
        payload["edited_by_human"] = True
        a.payload = payload
    a.status = "approved"
    audit(session, actor, "action_approved", "action", a.id, edited=bool(body.edited_message))
    if body.execute_now:
        executor.execute(session, a)
    return action_out(a)


# ------------------------------------------------------------------ agentes
@api.post("/agent/cycle")
def agent_cycle(session: Session = DB, actor=Depends(operator)):
    run = orchestrator.run_cycle(session, trigger="manual")
    return {"id": run.id, "status": run.status, "phases": run.phases, "summary": run.summary, "errors": run.errors}


@api.get("/agent/runs")
def agent_runs(session: Session = DB, limit: int = 20):
    rows = session.scalars(select(AgentRun).order_by(AgentRun.started_at.desc()).limit(limit)).all()
    return [{"id": r.id, "trigger": r.trigger, "status": r.status, "mode": r.mode, "phases": r.phases,
             "summary": r.summary, "errors": r.errors, "started_at": r.started_at.isoformat(),
             "finished_at": r.finished_at.isoformat() if r.finished_at else None} for r in rows]


class CommandIn(BaseModel):
    text: str


@api.post("/command")
def run_command(body: CommandIn, session: Session = DB, actor=Depends(operator)):
    audit(session, actor, "command", text=body.text[:200])
    return command.execute(session, body.text)


class NegotiationIn(BaseModel):
    lead_id: str
    property_id: str
    offer: float | None = None
    conditions: str | None = None
    draft_proposal: bool = False


@api.post("/negotiation/analyze")
def negotiation_analyze(body: NegotiationIn, session: Session = DB, actor=Depends(operator)):
    lead, p = session.get(Lead, body.lead_id), session.get(Property, body.property_id)
    if not lead or not p:
        raise HTTPException(404)
    res = negotiation.analyze(session, lead, p, body.offer)
    if body.draft_proposal and body.offer:
        a = negotiation.draft_proposal(session, lead, p, body.offer, body.conditions or "A definir")
        res["proposal_action"] = action_out(a) if a else None
    return res


# ------------------------------------------------------------------ mercado / captação
@api.get("/market")
def market_info(session: Session = DB, neighborhood: str | None = None):
    return {"knowledge": market.knowledge(session, neighborhood), "internal": market.internal_stats(session),
            "health": market.health(session)}


class MarketImportIn(BaseModel):
    rows: list[dict]


@api.post("/market/import")
def market_import(body: MarketImportIn, session: Session = DB, actor=Depends(operator)):
    return market.import_data(session, body.rows, actor)


@api.get("/opportunities")
def opportunities(session: Session = DB):
    rows = session.scalars(select(Opportunity).order_by(Opportunity.score.desc())).all()
    return [{"id": o.id, "kind": o.kind, "source": o.source, "title": o.title, "neighborhood": o.neighborhood,
             "score": o.score, "breakdown": o.score_breakdown.get("parts"), "status": o.status,
             "injection_flags": (o.data or {}).get("injection_flags", 0), "is_fictitious": o.is_fictitious}
            for o in rows]


# ------------------------------------------------------------------ visitas
@api.get("/visits")
def visits(session: Session = DB):
    rows = session.scalars(select(Visit).order_by(Visit.scheduled_at)).all()
    out = []
    for v in rows:
        lead, p = session.get(Lead, v.lead_id), session.get(Property, v.property_id)
        out.append({"id": v.id, "when": v.scheduled_at.isoformat(), "status": v.status, "lead": lead.name,
                    "lead_id": lead.id, "property": p.code, "neighborhood": p.neighborhood})
    return out


class VisitDoneIn(BaseModel):
    feedback: str | None = None
    status: str = "realizada"


@api.post("/visits/{vid}/status")
def visit_status(vid: str, body: VisitDoneIn, session: Session = DB, actor=Depends(operator)):
    v = session.get(Visit, vid)
    if not v:
        raise HTTPException(404)
    v.status, v.feedback = body.status, body.feedback
    if body.status == "realizada":
        pipeline.set_stage(session, session.get(Lead, v.lead_id), "visita_realizada",
                           evidence=f"Visita {v.id} marcada como realizada", actor=actor)
    return {"ok": True}


# ------------------------------------------------------------------ auditoria / fila
@api.get("/audit")
def audit_log(session: Session = DB, limit: int = Query(100, le=500)):
    rows = session.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
    return [{"ts": r.ts.isoformat(), "actor": r.actor, "event": r.event, "entity": r.entity,
             "entity_id": r.entity_id, "details": r.details} for r in rows]


@api.get("/tasks")
def tasks(session: Session = DB):
    rows = session.scalars(select(Task).order_by(Task.created_at.desc()).limit(100)).all()
    return [{"id": t.id, "kind": t.kind, "status": t.status, "attempts": t.attempts, "last_error": t.last_error,
             "run_after": t.run_after.isoformat()} for t in rows]


class TaskIn(BaseModel):
    kind: str
    payload: dict = Field(default_factory=dict)
    run_after: datetime | None = None
    dedupe_key: str | None = None


@api.post("/tasks")
def create_task(body: TaskIn, session: Session = DB, actor=Depends(operator)):
    if body.kind not in orchestrator.task_handlers():
        raise HTTPException(400, "Tipo de tarefa desconhecido")
    t = queue.enqueue(session, body.kind, body.payload, dedupe_key=body.dedupe_key, run_after=body.run_after)
    return {"id": t.id, "status": t.status}


# ------------------------------------------------------------------ webhooks (fontes autorizadas)
@public.post("/webhooks/lead")
def webhook_lead(body: LeadIn, session: Session = DB, actor=Depends(require_webhook_secret)):
    """Formulários, landing pages, Meta/Google Lead Ads (via n8n ou integração oficial)."""
    return hunter.ingest_lead(session, body.model_dump())


class ListingIn(BaseModel):
    source: str
    source_ref: str | None = None
    title: str | None = None
    neighborhood: str | None = None
    price: float | None = None
    area_m2: float | None = None
    bedrooms: int | None = None
    parking: int | None = None
    days_listed: int | None = None
    direct_owner: bool = False
    owner_name: str | None = None
    owner_phone: str | None = None
    description: str | None = None
    features: list[str] = Field(default_factory=list)


@public.post("/webhooks/listing")
def webhook_listing(body: ListingIn, session: Session = DB, actor=Depends(require_webhook_secret)):
    return hunter.ingest_listing(session, body.model_dump())


@public.post("/cron/cycle")
def cron_cycle(session: Session = DB, actor=Depends(require_cron_secret)):
    """Chamado por um agendador externo (ex.: GitHub Actions) em hospedagens gratuitas que dormem.
    Processa a fila e roda um ciclo completo do agente. Respeita o modo e a interrupção emergencial."""
    c2s_stats = None
    from ..integrations import instagram as _ig
    _ig.refresh_token_if_needed(session)  # token do Instagram vale 60 dias; renova sozinho
    if settings.c2s_token and not state.kill_switch_active(session):
        with session.begin_nested():
            c2s_stats = hunter.sync_c2s(session)  # leads novos da imobiliária antes do ciclo
    q = queue.process_due(session, {k: v for k, v in orchestrator.task_handlers().items() if k != "agent_cycle"})
    run = orchestrator.run_cycle(session, trigger="agendador_externo")
    return {"c2s": c2s_stats, "run_id": run.id, "status": run.status, "queue": q,
            "created": (run.summary or {}).get("acoes_criadas", 0),
            "pending_approval": (run.summary or {}).get("pendentes_aprovacao", 0)}


@public.get("/webhooks/whatsapp")
def whatsapp_verify(request: Request):
    p = request.query_params
    if settings.whatsapp_verify_token and p.get("hub.mode") == "subscribe" and \
            hmac.compare_digest(p.get("hub.verify_token", ""), settings.whatsapp_verify_token):
        return int(p.get("hub.challenge", "0"))
    raise HTTPException(403)


@public.post("/webhooks/whatsapp")
async def whatsapp_inbound(request: Request, session: Session = DB):
    body = await request.body()
    if not verify_meta_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "Assinatura inválida")
    data = await request.json()
    processed = 0
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            val = change.get("value", {})
            names = {c.get("wa_id"): c.get("profile", {}).get("name") for c in val.get("contacts", [])}
            for m in val.get("messages", []):
                if m.get("type") != "text":
                    continue
                res = hunter.ingest_lead(session, {"name": names.get(m["from"]) or "Contato WhatsApp",
                                                   "phone": m["from"], "source": "whatsapp", "consent": True,
                                                   "consent_text": "Cliente iniciou conversa no WhatsApp"})
                lead = session.get(Lead, res["lead_id"])
                sdr.handle_inbound(session, lead, m["text"]["body"], external_id=m.get("id"))
                processed += 1
    return {"processed": processed}


@api.get("/interactions/flagged")
def flagged(session: Session = DB):
    rows = session.scalars(select(Interaction).where(Interaction.flagged_injection.is_(True))
                           .order_by(Interaction.created_at.desc()).limit(50)).all()
    return [{"id": i.id, "lead_id": i.lead_id, "content": i.content, "created_at": i.created_at.isoformat()}
            for i in rows]


# ------------------------------------------------------------------ autenticação e usuários
class LoginIn(BaseModel):
    email: str
    password: str


def _set_cookie(resp: Response, token: str):
    resp.set_cookie(auth.COOKIE, token, httponly=True, secure=settings.cookie_secure, samesite="lax",
                    max_age=settings.session_hours * 3600, path="/")


@public.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response, session: Session = DB):
    email = body.email.strip().lower()
    key = f"{request.client.host if request.client else '?'}|{email}"
    if not auth.login_allowed(key):
        raise HTTPException(429, "Muitas tentativas. Aguarde alguns minutos.")
    user = session.scalar(select(User).where(User.email == email))
    if not user or not user.active or not auth.verify_password(body.password, user.password_hash):
        auth.register_failure(key)
        audit(session, email, "login_failed")
        raise HTTPException(401, "E-mail ou senha inválidos")
    auth.reset_failures(key)
    auth.touch_login(user)
    audit(session, user.email, "login")
    _set_cookie(response, auth.make_token(user))
    return {"user": user_out(user)}


@public.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "active": u.active,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None}


@api.get("/auth/me")
def me(user: User = Depends(auth.current_user)):
    return user_out(user)


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@api.post("/auth/password")
def change_password(body: PasswordIn, response: Response, session: Session = DB,
                    user: User = Depends(auth.current_user)):
    if not auth.verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Senha atual incorreta")
    err = auth.validate_password_strength(body.new_password)
    if err:
        raise HTTPException(400, err)
    user.password_hash = auth.hash_password(body.new_password)
    user.token_version += 1  # encerra as outras sessões
    audit(session, user.email, "password_changed")
    _set_cookie(response, auth.make_token(user))
    return {"ok": True}


class UserIn(BaseModel):
    email: str
    name: str
    password: str
    role: str = "corretora"


@api.get("/users")
def list_users(session: Session = DB, actor=Depends(admin_actor)):
    return [user_out(u) for u in session.scalars(select(User).order_by(User.created_at)).all()]


@api.post("/users")
def create_user(body: UserIn, session: Session = DB, actor=Depends(admin_actor)):
    if body.role not in {"admin", "corretora", "assistente"}:
        raise HTTPException(400, "Perfil inválido")
    err = auth.validate_password_strength(body.password)
    if err:
        raise HTTPException(400, err)
    email = body.email.strip().lower()
    if session.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "E-mail já cadastrado")
    u = User(email=email, name=body.name, role=body.role, password_hash=auth.hash_password(body.password))
    session.add(u)
    session.flush()
    audit(session, actor, "user_created", "user", u.id, role=body.role)
    return user_out(u)


class ResetIn(BaseModel):
    new_password: str


@api.post("/users/{uid}/password")
def admin_reset_password(uid: str, body: ResetIn, session: Session = DB, actor=Depends(admin_actor)):
    """Administrador define uma senha provisória (ex.: usuário esqueceu a senha). Encerra as sessões dele."""
    u = session.get(User, uid)
    if not u:
        raise HTTPException(404)
    err = auth.validate_password_strength(body.new_password)
    if err:
        raise HTTPException(400, err)
    u.password_hash = auth.hash_password(body.new_password)
    u.token_version += 1
    audit(session, actor, "password_reset", "user", u.id)
    return user_out(u)


@api.post("/users/{uid}/deactivate")
def deactivate_user(uid: str, session: Session = DB, actor=Depends(admin_actor)):
    u = session.get(User, uid)
    if not u:
        raise HTTPException(404)
    if u.email == actor:
        raise HTTPException(400, "Você não pode desativar a si mesmo")
    u.active = False
    u.token_version += 1
    audit(session, actor, "user_deactivated", "user", u.id)
    return user_out(u)


class PurgeIn(BaseModel):
    confirm: str


@api.post("/admin/purge-fictitious")
def purge_fictitious(body: PurgeIn, session: Session = DB, actor=Depends(admin_actor)):
    """Remove a base FICTÍCIA de demonstração antes de começar a operar com dados reais."""
    if body.confirm != "APAGAR DADOS FICTICIOS":
        raise HTTPException(400, "Confirmação inválida")
    from ..models import Opportunity as Opp
    leads = session.scalars(select(Lead).where(Lead.is_fictitious.is_(True))).all()
    props = session.scalars(select(Property).where(Property.is_fictitious.is_(True))).all()
    opps = session.scalars(select(Opp).where(Opp.is_fictitious.is_(True))).all()
    lead_ids, prop_ids = {x.id for x in leads}, {x.id for x in props}
    for a in session.scalars(select(Action)).all():
        if a.lead_id in lead_ids or a.property_id in prop_ids or \
                (a.payload or {}).get("opportunity_id") in {o.id for o in opps}:
            session.delete(a)
    for v in session.scalars(select(Visit)).all():
        if v.lead_id in lead_ids or v.property_id in prop_ids:
            session.delete(v)
    from ..models import OutboundMessage
    for m in session.scalars(select(OutboundMessage).where(OutboundMessage.lead_id.in_(lead_ids))).all():
        session.delete(m)
    session.flush()
    for x in [*opps, *leads, *props]:
        session.delete(x)
    audit(session, actor, "fictitious_purged", leads=len(leads), properties=len(props), opportunities=len(opps))
    return {"leads": len(leads), "properties": len(props), "opportunities": len(opps)}


# ------------------------------------------------------------------ captação: formulário público e importação
class PublicLeadIn(BaseModel):
    property_code: str | None = Field(default=None, max_length=20)  # "tenho interesse" vindo da vitrine
    referrer: str | None = Field(default=None, max_length=120)  # "quem indicou?"
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=30)
    email: str | None = Field(default=None, max_length=200)
    interest: str = Field(default="", max_length=1500)
    consent: bool
    website: str | None = None  # campo-armadilha: pessoas não veem, robôs preenchem
    origin: str | None = Field(default=None, max_length=40)  # ex.: instagram, status, anuncio (via ?origem=)


_public_hits: dict[str, list[float]] = {}


def _public_rate_ok(ip: str, limit: int = 5, window: int = 600) -> bool:
    import time
    now = time.time()
    hits = [t for t in _public_hits.get(ip, []) if t > now - window]
    if len(hits) >= limit:
        _public_hits[ip] = hits
        return False
    hits.append(now)
    _public_hits[ip] = hits
    return True


@public.get("/public/info")
def public_info():
    return {"brokerage": settings.brokerage_name, "creci": settings.creci}


@public.post("/public/lead")
def public_lead(body: PublicLeadIn, request: Request, session: Session = DB):
    """Formulário público de captação (link para Instagram, status do WhatsApp, anúncios)."""
    ok = {"ok": True, "message": "Recebemos seu contato! Em breve falaremos com você pelo WhatsApp."}
    if body.website:  # robô
        return ok
    if not body.consent:
        raise HTTPException(400, "É preciso autorizar o contato para continuar.")
    ip = request.client.host if request.client else "?"
    if not _public_rate_ok(ip):
        raise HTTPException(429, "Muitos envios seguidos. Tente novamente em alguns minutos.")
    origin = "".join(ch for ch in (body.origin or "") if ch.isalnum() or ch in "-_")[:40]
    consent_text = (f"Formulário público ({utcnow().date().isoformat()}): autorizou contato por WhatsApp/telefone/"
                    f"e-mail sobre imóveis{' — origem ' + origin if origin else ''}")
    prop = None
    if body.property_code:
        prop = session.scalar(select(Property).where(Property.code == body.property_code.strip().upper(),
                                                     Property.published.is_(True)))
    message = body.interest.strip()
    if prop:
        message = (f"Tenho interesse no imóvel {prop.code} ({prop.neighborhood}, {prop.bedrooms} quartos). "
                   + message).strip()
    source = "indicacao" if (body.referrer or origin == "indicacao") else "formulario_site"
    res = hunter.ingest_lead(session, {"name": body.name, "phone": body.phone, "email": body.email,
                                       "source": source, "consent": True, "consent_text": consent_text,
                                       "note": f"Indicado por: {body.referrer}" if body.referrer else None,
                                       "message": message or "Tenho interesse em imóveis em Niterói."})
    if not res.get("accepted"):
        raise HTTPException(400, "Confira o telefone informado.")
    lead = session.get(Lead, res["lead_id"])
    if lead and origin and not res.get("duplicate"):
        lead.source = f"{source}:{origin}"[:64]  # mede qual canal traz mais leads (Instagram, status, anúncio…)
    if lead and prop and prop.id not in (lead.interested_property_ids or []):
        lead.interested_property_ids = list(lead.interested_property_ids or []) + [prop.id]
    if res.get("duplicate"):
        lead = session.get(Lead, res["lead_id"])
        if lead and not lead.consent:  # cliente já cadastrado agora deu consentimento explícito
            lead.consent, lead.consent_source, lead.consent_at = True, consent_text, utcnow()
    return ok


class ImportIn(BaseModel):
    csv: str = Field(max_length=2_000_000)
    source: str = "base_propria"
    consent_all: bool = False


HEADERS = {
    "name": {"nome", "name", "cliente", "nome completo"},
    "phone": {"telefone", "celular", "whatsapp", "fone", "phone", "tel", "contato"},
    "email": {"email", "e-mail", "mail"},
    "consent": {"consentimento", "autorizou", "consent", "aceita contato", "opt-in", "optin"},
    "note": {"observacao", "observacoes", "observação", "observações", "obs", "interesse", "notas", "nota"},
}


@api.post("/leads/import")
def import_leads(body: ImportIn, session: Session = DB, actor=Depends(operator)):
    """Importa planilha (CSV do Excel/Google Sheets). Não dispara mensagens: só cadastra."""
    import csv
    import io
    if body.source not in hunter.AUTHORIZED_SOURCES:
        raise HTTPException(400, "Origem inválida")
    text = body.csv.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=";,\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if len(rows) < 2:
        raise HTTPException(400, "A planilha precisa de uma linha de cabeçalho e pelo menos um cliente")
    if len(rows) > 3001:
        raise HTTPException(400, "Máximo de 3.000 clientes por importação")
    head = [h.strip().lower() for h in rows[0]]
    col = {}
    for key, names in HEADERS.items():
        for i, h in enumerate(head):
            if h in names and key not in col:
                col[key] = i
    if "name" not in col or ("phone" not in col and "email" not in col):
        raise HTTPException(400, "Não encontrei as colunas. Use cabeçalhos como: nome; telefone; email; "
                                 "consentimento; observacoes")
    get = lambda r, k: (r[col[k]].strip() if k in col and col[k] < len(r) else "")  # noqa: E731
    created = duplicates = rejected = 0
    for r in rows[1:]:
        if not any(c.strip() for c in r):
            continue
        consent = body.consent_all or get(r, "consent").lower() in {"sim", "s", "yes", "y", "x", "1", "true"}
        res = hunter.ingest_lead(session, {"name": get(r, "name") or "Sem nome", "phone": get(r, "phone"),
                                           "email": get(r, "email"), "source": body.source, "consent": consent,
                                           "consent_text": "Declarado na importação pela corretora" if consent else None,
                                           "note": get(r, "note"), "skip_welcome": True})
        if not res.get("accepted"):
            rejected += 1
        elif res.get("duplicate"):
            duplicates += 1
        else:
            created += 1
    audit(session, actor, "leads_imported", created=created, duplicates=duplicates, rejected=rejected)
    return {"created": created, "duplicates": duplicates, "rejected": rejected}



class SellerIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=30)
    email: str | None = Field(default=None, max_length=200)
    neighborhood: str | None = Field(default=None, max_length=64)
    property_type: str | None = Field(default="apartamento", max_length=32)
    bedrooms: int | None = Field(default=None, ge=0, le=20)
    parking: int | None = Field(default=None, ge=0, le=20)
    area_m2: float | None = Field(default=None, ge=0, le=100000)
    price: float | None = Field(default=None, ge=0)
    details: str = Field(default="", max_length=1500)
    consent: bool
    website: str | None = None


@public.post("/public/seller")
def public_seller(body: SellerIn, request: Request, session: Session = DB):
    """Página pública "Quer vender seu imóvel?" — captação de imóveis."""
    ok = {"ok": True, "message": "Recebemos! A corretora vai entrar em contato para conversar sobre a venda."}
    if body.website:
        return ok
    if not body.consent:
        raise HTTPException(400, "É preciso autorizar o contato para continuar.")
    if not _public_rate_ok(request.client.host if request.client else "?"):
        raise HTTPException(429, "Muitos envios seguidos. Tente novamente em alguns minutos.")
    data = body.model_dump()
    data["consent_text"] = f"Formulário 'quero vender' ({utcnow().date().isoformat()}): autorizou contato"
    res = hunter.ingest_seller(session, data)
    if not res.get("accepted"):
        raise HTTPException(400, "Confira o telefone informado.")
    return ok


def public_prop(p: Property) -> dict:
    """Somente dados de anúncio — nada de proprietário, endereço exato ou comissão."""
    return {"code": p.code, "title": p.title, "neighborhood": p.neighborhood, "type": p.property_type,
            "bedrooms": p.bedrooms, "suites": p.suites, "parking": p.parking, "area_m2": p.area_m2,
            "price": p.price, "condo_fee": p.condo_fee, "iptu_year": p.iptu_year, "features": p.features,
            "condition": p.condition, "description": p.description, "is_demo": p.is_fictitious,
            "photos": [ph.id for ph in p.photos]}


@public.get("/public/properties")
def public_properties(session: Session = DB, neighborhood: str | None = None):
    q = select(Property).where(Property.published.is_(True), Property.status == "disponivel")
    if neighborhood:
        q = q.where(Property.neighborhood == neighborhood)
    return [public_prop(p) for p in session.scalars(q.order_by(Property.created_at.desc())).all()]


@public.get("/public/properties/{code}")
def public_property(code: str, session: Session = DB):
    p = session.scalar(select(Property).where(Property.code == code.upper(), Property.published.is_(True)))
    if not p or p.status != "disponivel":
        raise HTTPException(404, "Imóvel não disponível")
    return public_prop(p)


class PublishIn(BaseModel):
    published: bool


@api.post("/properties/{pid}/publish")
def publish_property(pid: str, body: PublishIn, session: Session = DB, actor=Depends(operator)):
    """Publicar na vitrine é decisão da corretora (o toque no botão é a aprovação; fica auditado)."""
    p = session.get(Property, pid)
    if not p:
        raise HTTPException(404)
    p.published = body.published
    audit(session, actor, "property_published" if body.published else "property_unpublished", "property", p.id)
    return prop_out(p)


@api.post("/properties/{pid}/notify-buyers")
def notify_buyers(pid: str, session: Session = DB, actor=Depends(operator)):
    """Gera (para aprovação, com WhatsApp de um toque) uma mensagem para cada comprador compatível."""
    from ..services import messaging
    p = session.get(Property, pid)
    if not p:
        raise HTTPException(404)
    created, skipped = 0, 0
    for b in property_agent.buyers_for(session, p, min_pct=70)[:30]:
        lead = session.get(Lead, b["lead_id"])
        msg, gen = messaging.followup_message(session, lead, "new_match", p)
        a = propose(session, agent="imobiliario", action_type="notify_new_match", lead=lead, property_id=p.id,
                    objective=f"Apresentar {p.code} ({b['compatibility']}% compatível)", idem=("match", p.price),
                    payload={"message": msg, "generated_by": gen, "compatibility": b["compatibility"]},
                    data_used={"reasons": b["reasons"], "differences": b["differences"]},
                    priority=60 + b["compatibility"] // 4)
        if a and a.status in {"pending_approval", "approved"}:
            created += 1
        else:
            skipped += 1
    return {"created": created, "skipped": skipped}


@api.get("/today")
def today(session: Session = DB):
    """Lista do dia: o que a corretora deve fazer agora para gerar negócio."""
    from datetime import timedelta

    from ..agents import followup
    from ..models import Opportunity as Opp
    now = utcnow()
    new_leads = session.scalars(select(Lead).where(Lead.created_at >= now - timedelta(hours=48),
                                                   Lead.is_fictitious.is_(False), Lead.lead_type != "vendedor")
                                .order_by(Lead.created_at.desc()).limit(20)).all()
    sellers = session.scalars(select(Opp).where(Opp.kind == "captacao", Opp.status.in_(["nova", "em_analise"]))
                              .order_by(Opp.score.desc()).limit(10)).all()
    hot = session.scalars(select(Lead).where(Lead.temperature.in_(["prioritario", "quente"]), Lead.opted_out.is_(False),
                                             Lead.stage.notin_(["venda_concluida", "oportunidade_perdida"]))
                          .order_by(Lead.score.desc()).limit(30)).all()
    cold_hot = [lead for lead in hot if not lead.last_contact_at or lead.last_contact_at < now - timedelta(days=3)]
    return {
        "pending_messages": session.scalar(select(func.count()).select_from(Action).where(
            Action.status == "pending_approval", Action.action_type.in_(list(MESSAGE_ACTIONS)))),
        "new_leads": [lead_out(x) for x in new_leads],
        "hot_without_contact": [lead_out(x) for x in cold_hot[:10]],
        "due": followup.due_today(session)[:10],
        "sellers": [{"id": o.id, "title": o.title, "neighborhood": o.neighborhood, "score": o.score,
                     "lead_id": o.lead_id, "status": o.status, "source": o.source,
                     "compatible_buyers": len((o.score_breakdown or {}).get("compatible_buyers", []))} for o in sellers],
        "published_count": session.scalar(select(func.count()).select_from(Property).where(Property.published.is_(True))),
    }



# ------------------------------------------------------------------ CRM: edição de lead, anotações, visitas, imóvel
class LeadPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=200)
    next_action: str | None = Field(default=None, max_length=300)
    next_action_due: datetime | None = None
    owner: str | None = Field(default=None, max_length=100)
    consent: bool | None = None


@api.patch("/leads/{lead_id}")
def patch_lead(lead_id: str, body: LeadPatch, session: Session = DB, actor=Depends(operator)):
    from ..core.security import normalize_email, normalize_phone
    lead = session.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    data = body.model_dump(exclude_unset=True)
    if "phone" in data:
        data["phone"] = normalize_phone(data["phone"])
    if "email" in data:
        data["email"] = normalize_email(data["email"])
    if data.get("next_action_due") and data["next_action_due"].tzinfo:
        from datetime import timezone
        data["next_action_due"] = data["next_action_due"].astimezone(timezone.utc).replace(tzinfo=None)
    if data.get("consent") and not lead.consent:
        lead.consent_at, lead.consent_source = utcnow(), f"Registrado por {actor}"
    for k, v in data.items():
        setattr(lead, k, v)
    audit(session, actor, "lead_updated", "lead", lead.id, fields=sorted(data))
    return lead_out(lead, full=True)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=3000)


@api.post("/leads/{lead_id}/note")
def add_note(lead_id: str, body: NoteIn, session: Session = DB, actor=Depends(operator)):
    lead = session.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    session.add(Interaction(lead_id=lead.id, direction="note", channel="interno", content=body.text, author=actor))
    return {"ok": True}


class VisitIn(BaseModel):
    lead_id: str
    property_id: str
    when_local: datetime  # horário de Brasília informado pela corretora
    note: str | None = None


@api.post("/visits")
def create_visit(body: VisitIn, session: Session = DB, actor=Depends(operator)):
    """Visita marcada pela própria corretora (decisão humana): registra, agenda e move a etapa."""
    from zoneinfo import ZoneInfo
    lead, p = session.get(Lead, body.lead_id), session.get(Property, body.property_id)
    if not lead or not p:
        raise HTTPException(404)
    local = body.when_local if body.when_local.tzinfo else body.when_local.replace(tzinfo=ZoneInfo(settings.timezone))
    when = local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    if session.scalar(select(Visit).where(Visit.lead_id == lead.id, Visit.property_id == p.id, Visit.scheduled_at == when)):
        raise HTTPException(409, "Visita já agendada nesse horário")
    integ = get_integrations()
    eid = integ.calendar.create_event(f"Visita {p.code} — {lead.name}", when, 60, body.note or "")
    v = Visit(lead_id=lead.id, property_id=p.id, scheduled_at=when, calendar_event_id=eid, feedback=body.note)
    session.add(v)
    session.flush()
    if p.id not in (lead.interested_property_ids or []):
        lead.interested_property_ids = list(lead.interested_property_ids or []) + [p.id]
    pipeline.set_stage(session, lead, "visita_agendada", evidence=f"Visita {v.id} agendada por {actor}", actor=actor)
    lead.next_action, lead.next_action_due = f"Visita ao {p.code}", when
    audit(session, actor, "visit_created", "visit", v.id)
    return {"id": v.id, "when": v.scheduled_at.isoformat(), "calendar": integ.calendar.provider}


class PropertyPatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    status: str | None = None
    bedrooms: int | None = None
    parking: int | None = None
    area_m2: float | None = None
    condo_fee: float | None = None
    iptu_year: float | None = None
    condition: str | None = None
    features: list[str] | None = None
    description: str | None = Field(default=None, max_length=3000)
    commission_pct: float | None = None


@api.patch("/properties/{pid}")
def patch_property(pid: str, body: PropertyPatch, session: Session = DB, actor=Depends(operator)):
    """Edita dados do imóvel. Preço muda por /price-change (fica no histórico e avisa interessados)."""
    p = session.get(Property, pid)
    if not p:
        raise HTTPException(404)
    data = body.model_dump(exclude_unset=True)
    if "status" in data and data["status"] not in {"disponivel", "reservado", "vendido", "suspenso"}:
        raise HTTPException(400, "Status inválido")
    for k, v in data.items():
        setattr(p, k, v)
    if data.get("status") and data["status"] != "disponivel":
        p.published = False  # sai da vitrine quando deixa de estar disponível
    audit(session, actor, "property_updated", "property", p.id, fields=sorted(data))
    return prop_out(p)


class UserPatch(BaseModel):
    name: str = Field(min_length=2, max_length=200)


@api.patch("/users/{uid}")
def rename_user(uid: str, body: UserPatch, session: Session = DB, user: User = Depends(auth.current_user)):
    """Cada um corrige o próprio nome; o admin corrige o de qualquer usuário."""
    if user.id != uid and user.role != "admin":
        raise HTTPException(403)
    u = session.get(User, uid)
    if not u:
        raise HTTPException(404)
    u.name = body.name.strip()
    audit(session, user.email, "user_renamed", "user", u.id)
    return user_out(u)



# ------------------------------------------------------------------ fotos dos imóveis
MAX_PHOTOS, MAX_PHOTO_BYTES = 15, 700_000
_MAGIC = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png", b"RIFF": "image/webp"}


class PhotoIn(BaseModel):
    data_url: str = Field(max_length=1_000_000)


def _decode_image(data_url: str) -> tuple[bytes, str]:
    import base64
    import binascii
    if not data_url.startswith("data:image/") or ";base64," not in data_url:
        raise HTTPException(400, "Envie uma imagem (JPG, PNG ou WebP)")
    try:
        raw = base64.b64decode(data_url.split(";base64,", 1)[1], validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "Imagem inválida")
    if len(raw) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "Imagem muito grande (máx. 700 KB depois de comprimida)")
    for magic, ctype in _MAGIC.items():
        if raw.startswith(magic) and (ctype != "image/webp" or raw[8:12] == b"WEBP"):
            return raw, ctype
    raise HTTPException(400, "Formato não suportado (use JPG, PNG ou WebP)")


@api.post("/properties/{pid}/photos")
def add_photo(pid: str, body: PhotoIn, session: Session = DB, actor=Depends(operator)):
    from ..models import PropertyPhoto
    p = session.get(Property, pid)
    if not p:
        raise HTTPException(404)
    if len(p.photos) >= MAX_PHOTOS:
        raise HTTPException(400, f"Máximo de {MAX_PHOTOS} fotos por imóvel")
    raw, ctype = _decode_image(body.data_url)
    ph = PropertyPhoto(property_id=p.id, data=raw, content_type=ctype, size_bytes=len(raw),
                       position=(max([x.position for x in p.photos], default=-1) + 1))
    session.add(ph)
    session.flush()
    session.refresh(p)
    audit(session, actor, "photo_added", "property", p.id)
    return prop_out(p)


@api.delete("/properties/{pid}/photos/{photo_id}")
def delete_photo(pid: str, photo_id: str, session: Session = DB, actor=Depends(operator)):
    from ..models import PropertyPhoto
    ph = session.get(PropertyPhoto, photo_id)
    if not ph or ph.property_id != pid:
        raise HTTPException(404)
    session.delete(ph)
    session.flush()
    p = session.get(Property, pid)
    session.refresh(p)
    return prop_out(p)


@api.post("/properties/{pid}/photos/{photo_id}/cover")
def cover_photo(pid: str, photo_id: str, session: Session = DB, actor=Depends(operator)):
    p = session.get(Property, pid)
    if not p or photo_id not in [x.id for x in p.photos]:
        raise HTTPException(404)
    ordered = sorted(p.photos, key=lambda x: (x.id != photo_id, x.position))
    for i, ph in enumerate(ordered):
        ph.position = i
    session.flush()
    session.refresh(p)
    return prop_out(p)


@public.get("/public/photos/{photo_id}")
def get_photo(photo_id: str, request: Request, session: Session = DB):
    """Foto de imóvel publicado: pública (com cache). Foto de imóvel não publicado: só para usuário logado."""
    from ..models import PropertyPhoto
    ph = session.get(PropertyPhoto, photo_id)
    if not ph:
        raise HTTPException(404)
    p = session.get(Property, ph.property_id)
    public_ok = bool(p and p.published and p.status == "disponivel")
    if not public_ok:
        try:
            auth.current_user(request, session)
        except HTTPException:
            raise HTTPException(404)
    cache = "public, max-age=86400" if public_ok else "private, no-store"
    return Response(content=ph.data, media_type=ph.content_type,
                    headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff"})


@api.get("/onboarding")
def onboarding(session: Session = DB):
    """Primeiros passos da corretora (some quando tudo estiver feito)."""
    from ..models import PropertyPhoto
    real_props = select(func.count()).select_from(Property).where(Property.is_fictitious.is_(False))
    steps = [
        {"key": "demo", "label": "Apagar os dados de demonstração", "go": "settings",
         "done": not session.scalar(select(func.count()).select_from(Lead).where(Lead.is_fictitious.is_(True)))
         and not session.scalar(select(func.count()).select_from(Property).where(Property.is_fictitious.is_(True)))},
        {"key": "property", "label": "Cadastrar seus imóveis", "go": "properties",
         "done": (session.scalar(real_props) or 0) > 0},
        {"key": "photo", "label": "Colocar fotos nos imóveis", "go": "properties",
         "done": bool(session.scalar(select(func.count()).select_from(PropertyPhoto).join(Property).where(
             Property.is_fictitious.is_(False))))},
        {"key": "publish", "label": "Publicar imóveis na vitrine", "go": "properties",
         "done": bool(session.scalar(real_props.where(Property.published.is_(True))))},
        {"key": "clients", "label": "Trazer seus clientes (cadastrar ou importar planilha)", "go": "leads",
         "done": bool(session.scalar(select(func.count()).select_from(Lead).where(Lead.is_fictitious.is_(False))))},
        {"key": "links", "label": "Divulgar os links de captação", "go": "links", "done": None},  # marcado no aparelho
    ]
    return {"steps": steps}



# ------------------------------------------------------------------ CRM C2S (leads da imobiliária)
@api.get("/integrations/c2s")
def c2s_status(session: Session = DB):
    st = state.get(session, "c2s_sync")
    return {"configured": bool(settings.c2s_token), "seller_filter": settings.c2s_seller_email or None,
            "last_run": st.get("last_run"), "last_updated": st.get("last_updated"), "last_result": st.get("last_result")}


@api.post("/integrations/c2s/sync")
def c2s_sync_now(session: Session = DB, actor=Depends(operator)):
    if not settings.c2s_token:
        raise HTTPException(400, "C2S não configurado: adicione C2S_TOKEN no Render (Environment)")
    return hunter.sync_c2s(session)



# ------------------------------------------------------------------ Instagram (API oficial)
@public.get("/webhooks/instagram")
def instagram_verify(request: Request):
    p = request.query_params
    if settings.ig_verify_token and p.get("hub.mode") == "subscribe" and \
            hmac.compare_digest(p.get("hub.verify_token", ""), settings.ig_verify_token):
        return Response(content=p.get("hub.challenge", ""), media_type="text/plain")
    raise HTTPException(403)


@public.post("/webhooks/instagram")
async def instagram_webhook(request: Request, session: Session = DB):
    from ..integrations import instagram
    body = await request.body()
    if not instagram.verify_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "Assinatura inválida")
    data = await request.json()
    base = settings.public_url or str(request.base_url).rstrip("/")
    results = []
    for entry in data.get("entry", []):
        acc = str(entry.get("id") or settings.ig_account_id)
        for ch in entry.get("changes", []):
            if ch.get("field") in {"comments", "live_comments"}:
                with session.begin_nested():
                    results.append(hunter.ingest_instagram_comment(session, acc, ch.get("value") or {}, base))
        for m in entry.get("messaging", []):
            with session.begin_nested():
                results.append(hunter.ingest_instagram_message(session, acc, m))
    return {"processed": len(results)}


@api.get("/integrations/instagram")
def instagram_status(session: Session = DB):
    from ..integrations import instagram
    st = state.get(session, "instagram")
    return {"configured": instagram.configured(), "signature_ready": bool(settings.ig_app_secret),
            "verify_ready": bool(settings.ig_verify_token), "refreshed_at": st.get("refreshed_at"),
            "refresh_error": st.get("refresh_error"), "rules": state.get(session, "ig_rules"),
            "webhook_url": (settings.public_url or "") + "/api/webhooks/instagram"}


class IGRule(BaseModel):
    keyword: str = Field(min_length=2, max_length=30)
    property_code: str | None = Field(default=None, max_length=20)
    message: str = Field(min_length=5, max_length=900)


class IGRulesIn(BaseModel):
    enabled: bool = True
    auto_reply_dm: bool = False
    rules: list[IGRule] = Field(max_length=20)


@api.put("/integrations/instagram/rules")
def instagram_rules(body: IGRulesIn, session: Session = DB, actor=Depends(operator)):
    """Salvar a regra é aprovar o texto do direct automático (fica auditado)."""
    for r in body.rules:
        if "{link}" not in r.message:
            raise HTTPException(400, f"A mensagem da palavra {r.keyword} precisa ter {{link}}")
    value = {"enabled": body.enabled, "auto_reply_dm": body.auto_reply_dm,
             "rules": [r.model_dump() for r in body.rules]}
    state.put(session, "ig_rules", value)
    audit(session, actor, "ig_rules_changed", count=len(body.rules), enabled=body.enabled)
    return value


@api.post("/integrations/instagram/test")
def instagram_test(session: Session = DB, actor=Depends(operator)):
    from ..integrations import instagram
    c = instagram.get_client(session)
    if c is None:
        raise HTTPException(400, "Instagram não configurado: adicione IG_ACCESS_TOKEN e IG_ACCOUNT_ID no Render")
    try:
        return {"ok": True, "account": c.me()}
    except instagram.InstagramError as e:
        raise HTTPException(502, str(e))



# ------------------------------------------------------------------ importação de imóveis por planilha
class PropImportIn(BaseModel):
    csv: str = Field(max_length=3_000_000)
    publish_all: bool = False


PROP_HEADERS = {
    "code": {"codigo", "código", "cod", "ref", "referencia", "referência"},
    "title": {"titulo", "título", "nome", "imovel", "imóvel", "anuncio", "anúncio"},
    "neighborhood": {"bairro", "regiao", "região", "localizacao", "localização"},
    "property_type": {"tipo"},
    "bedrooms": {"quartos", "dormitorios", "dormitórios", "qts"},
    "suites": {"suites", "suítes"},
    "parking": {"vagas", "garagem", "vaga"},
    "area_m2": {"area", "área", "area m2", "área m²", "area (m2)", "área (m²)", "m2", "m²", "metragem"},
    "price": {"preco", "preço", "valor", "valor de venda"},
    "condo_fee": {"condominio", "condomínio", "cond"},
    "iptu_year": {"iptu", "iptu anual", "iptu/ano"},
    "condition": {"estado", "conservacao", "conservação"},
    "features": {"caracteristicas", "características", "diferenciais", "destaques"},
    "description": {"descricao", "descrição", "observacoes", "observações", "obs"},
}
_TYPES = {"apartamento": "apartamento", "apto": "apartamento", "ap": "apartamento", "casa": "casa",
          "cobertura": "cobertura", "terreno": "terreno", "lote": "terreno", "sala": "sala", "loja": "sala",
          "sala comercial": "sala", "kitnet": "apartamento", "studio": "apartamento", "flat": "apartamento"}
_CONDITIONS = {"novo": "novo", "reformado": "reformado", "bom": "bom", "precisa de reforma": "precisa_reforma",
               "precisa reforma": "precisa_reforma", "para reformar": "precisa_reforma", "otimo": "bom", "ótimo": "bom"}


def _plain(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").strip().lower()) if unicodedata.category(c) != "Mn")


def parse_money(v: str) -> float | None:
    """'R$ 850.000,00' | '850000' | '850 mil' | '1,2 milhão' | '1.250.000' → float."""
    import re
    t = _plain(v).replace("r$", "").strip()
    if not t:
        return None
    mult = 1
    if re.search(r"\bmi(lh(ao|oes))?\b|\bmm\b", t):
        mult = 1_000_000
    elif re.search(r"\bmil\b|\bk\b", t):
        mult = 1_000
    num = re.sub(r"[^0-9,.]", "", t)
    if not num:
        return None
    if "," in num and "." in num:
        num = num.replace(".", "").replace(",", ".")
    elif "," in num:
        num = num.replace(",", ".") if len(num.split(",")[-1]) != 3 else num.replace(",", "")
    elif num.count(".") > 1 or (num.count(".") == 1 and len(num.split(".")[-1]) == 3 and mult == 1):
        num = num.replace(".", "")
    try:
        return round(float(num) * mult, 2)
    except ValueError:
        return None


def parse_int(v: str) -> int | None:
    import re
    m = re.search(r"\d+", v or "")
    return int(m.group()) if m else None


def _neighborhood(v: str) -> str | None:
    from ..data.neighborhoods import NEIGHBORHOODS
    t = _plain(v)
    if not t:
        return None
    for name, info in NEIGHBORHOODS.items():
        if t in {_plain(name)} | {_plain(a) for a in info.get("aliases", []) if a != "ro"}:
            return name
    return v.strip()[:64]


@api.post("/properties/import")
def import_properties(body: PropImportIn, session: Session = DB, actor=Depends(operator)):
    """Importa imóveis de planilha (CSV do Excel/Google Sheets). Imóvel com código já cadastrado é ignorado."""
    import csv
    import io
    text = body.csv.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=";,\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if len(rows) < 2:
        raise HTTPException(400, "A planilha precisa do cabeçalho e de pelo menos um imóvel")
    if len(rows) > 2001:
        raise HTTPException(400, "Máximo de 2.000 imóveis por importação")
    head = [_plain(h) for h in rows[0]]
    col = {}
    for key, names in PROP_HEADERS.items():
        plain_names = {_plain(n) for n in names}
        for i, h in enumerate(head):
            if h in plain_names and key not in col:
                col[key] = i
    missing = [k for k in ("neighborhood", "price") if k not in col]
    if missing:
        raise HTTPException(400, "Não encontrei as colunas obrigatórias: bairro e preço. Baixe o modelo no app.")
    get = lambda r, k: (r[col[k]].strip() if k in col and col[k] < len(r) else "")  # noqa: E731
    created, duplicates, errors = [], 0, []
    n = (session.scalar(select(func.count()).select_from(Property)) or 0)
    for line, r in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in r):
            continue
        price, nb = parse_money(get(r, "price")), _neighborhood(get(r, "neighborhood"))
        if not price or price < 10_000 or not nb:
            errors.append({"linha": line, "erro": "preço ou bairro inválido"})
            continue
        code = get(r, "code").upper()[:20]
        if code and session.scalar(select(Property.id).where(Property.code == code)):
            duplicates += 1
            continue
        if not code:
            n += 1
            while session.scalar(select(Property.id).where(Property.code == f"IMV-{n:03d}")):
                n += 1
            code = f"IMV-{n:03d}"
        ptype = _TYPES.get(_plain(get(r, "property_type")), "apartamento")
        beds = parse_int(get(r, "bedrooms")) or 0
        area = parse_money(get(r, "area_m2").replace("m²", "").replace("m2", "")) or 0
        feats = [f.strip() for f in __import__("re").split(r"[,;/|]", get(r, "features")) if f.strip()][:15]
        title = get(r, "title") or f"{ptype.capitalize()} {beds} quarto(s) em {nb}"
        p = Property(code=code, title=title[:300], neighborhood=nb, property_type=ptype, bedrooms=beds,
                     suites=parse_int(get(r, "suites")) or 0, parking=parse_int(get(r, "parking")) or 0,
                     area_m2=float(area), price=price, condo_fee=parse_money(get(r, "condo_fee")),
                     iptu_year=parse_money(get(r, "iptu_year")),
                     condition=_CONDITIONS.get(_plain(get(r, "condition")), "bom"), features=feats,
                     description=get(r, "description")[:3000] or None, published=body.publish_all,
                     availability_confirmed_at=utcnow(), source="importacao_planilha",
                     price_history=[{"date": utcnow().isoformat(timespec="seconds"), "price": price}])
        session.add(p)
        session.flush()
        created.append(code)
    scan = property_agent.scan_new_properties(session) if created else {"actions_proposed": 0}
    audit(session, actor, "properties_imported", created=len(created), duplicates=duplicates, errors=len(errors),
          published=body.publish_all)
    return {"created": len(created), "codes": created[:50], "duplicates": duplicates, "errors": errors[:20],
            "buyers_messages": scan.get("actions_proposed", 0)}
