from __future__ import annotations

import hmac
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import analyst, command, executor, hunter, market, negotiation, orchestrator, property_agent, sdr
from ..agents.base import propose
from ..config import settings
from ..core import auth, permissions, queue, state
from ..core.audit import audit
from ..core.security import mask_email, mask_phone
from ..db import get_session, utcnow
from ..integrations.channels import get_integrations, verify_meta_signature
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
    return {"id": p.id, "code": p.code, "title": p.title, "neighborhood": p.neighborhood, "type": p.property_type,
            "bedrooms": p.bedrooms, "suites": p.suites, "parking": p.parking, "area_m2": p.area_m2, "price": p.price,
            "price_per_m2": p.price_per_m2, "condo_fee": p.condo_fee, "iptu_year": p.iptu_year,
            "condition": p.condition, "features": p.features, "status": p.status,
            "availability_confirmed_at": p.availability_confirmed_at.isoformat() if p.availability_confirmed_at else None,
            "price_history": p.price_history, "listed_at": p.listed_at.isoformat(), "is_fictitious": p.is_fictitious}


def action_out(a: Action, session: Session | None = None) -> dict:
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
def get_lead(lead_id: str, session: Session = DB):
    lead = session.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    d = lead_out(lead, full=True)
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
    code: str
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
    commission_pct: float = 5.0
    availability_confirmed: bool = True


@api.post("/properties")
def create_property(body: PropertyIn, session: Session = DB, actor=Depends(operator)):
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


@api.post("/properties/{pid}/price-change")
def request_price_change(pid: str, body: PriceIn, session: Session = DB, actor=Depends(operator)):
    p = session.get(Property, pid)
    if not p:
        raise HTTPException(404)
    a = propose(session, agent="imobiliario", action_type="price_change", property_id=p.id,
                objective=f"Alterar preço de {p.code} para R$ {body.new_price:,.0f}".replace(",", "."),
                idem=("price", body.new_price), payload={"new_price": body.new_price, "reason": body.reason})
    return {"action": action_out(a) if a else None}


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
def list_actions(session: Session = DB, status: str | None = None, limit: int = Query(100, le=500)):
    stmt = select(Action)
    if status:
        stmt = stmt.where(Action.status == status)
    rows = session.scalars(stmt.order_by(Action.priority.desc(), Action.created_at.desc()).limit(limit)).all()
    return [action_out(a, session) for a in rows]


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
    q = queue.process_due(session, {k: v for k, v in orchestrator.task_handlers().items() if k != "agent_cycle"})
    run = orchestrator.run_cycle(session, trigger="agendador_externo")
    return {"run_id": run.id, "status": run.status, "queue": q,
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
