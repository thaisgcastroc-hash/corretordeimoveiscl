"""Modelo de dados relacional (memória persistente estruturada)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, utcnow


def _id() -> str:
    return uuid.uuid4().hex[:12]


# Etapas do pipeline (ordem importa para o funil)
STAGES = [
    ("novo_lead", "Novo lead"),
    ("primeiro_contato", "Primeiro contato"),
    ("em_qualificacao", "Em qualificação"),
    ("qualificado", "Qualificado"),
    ("imoveis_apresentados", "Imóveis apresentados"),
    ("visita_agendada", "Visita agendada"),
    ("visita_realizada", "Visita realizada"),
    ("negociacao", "Negociação"),
    ("proposta_enviada", "Proposta enviada"),
    ("documentacao", "Documentação"),
    ("venda_concluida", "Venda concluída"),
    ("nutricao", "Nutrição"),
    ("oportunidade_perdida", "Oportunidade perdida"),
]
STAGE_KEYS = [s for s, _ in STAGES]
FUNNEL_STAGES = STAGE_KEYS[:11]
CLOSED_STAGES = {"venda_concluida", "oportunidade_perdida"}


class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(32), index=True)
    email: Mapped[str | None] = mapped_column(String(200), index=True)
    source: Mapped[str] = mapped_column(String(64), default="desconhecida")
    lead_type: Mapped[str] = mapped_column(String(32), default="comprador")  # comprador|vendedor|investidor
    stage: Mapped[str] = mapped_column(String(32), default="novo_lead", index=True)
    score: Mapped[int] = mapped_column(Integer, default=0)
    temperature: Mapped[str] = mapped_column(String(32), default="frio")
    score_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    preferences: Mapped[dict] = mapped_column(JSON, default=dict)
    objections: Mapped[list] = mapped_column(JSON, default=list)
    interested_property_ids: Mapped[list] = mapped_column(JSON, default=list)
    owner: Mapped[str] = mapped_column(String(100), default="corretora")
    next_action: Mapped[str | None] = mapped_column(String(300))
    next_action_due: Mapped[datetime | None] = mapped_column(DateTime)
    consent: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_source: Mapped[str | None] = mapped_column(String(200))
    consent_at: Mapped[datetime | None] = mapped_column(DateTime)
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime)
    lost_reason: Mapped[str | None] = mapped_column(String(200))
    external_ref: Mapped[str | None] = mapped_column(String(120), index=True)  # ex.: "c2s:<id>"
    instagram_id: Mapped[str | None] = mapped_column(String(64), index=True)  # IGSID (escopo da conta)
    instagram_username: Mapped[str | None] = mapped_column(String(100))
    deal_value: Mapped[float | None] = mapped_column(Float)
    commission_pct: Mapped[float | None] = mapped_column(Float)
    acquisition_cost: Mapped[float | None] = mapped_column(Float)
    is_fictitious: Mapped[bool] = mapped_column(Boolean, default=False)
    first_response_seconds: Mapped[int | None] = mapped_column(Integer)
    last_contact_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_outbound_at: Mapped[datetime | None] = mapped_column(DateTime)
    stage_changed_at: Mapped[datetime | None] = mapped_column(DateTime)
    max_stage_index: Mapped[int] = mapped_column(Integer, default=0)  # etapa mais avançada do funil já alcançada
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    interactions: Mapped[list["Interaction"]] = relationship(back_populates="lead", cascade="all, delete-orphan",
                                                             order_by="Interaction.created_at")


class Property(Base):
    __tablename__ = "properties"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    neighborhood: Mapped[str] = mapped_column(String(64), index=True)
    property_type: Mapped[str] = mapped_column(String(32), default="apartamento")
    bedrooms: Mapped[int] = mapped_column(Integer, default=0)
    suites: Mapped[int] = mapped_column(Integer, default=0)
    parking: Mapped[int] = mapped_column(Integer, default=0)
    area_m2: Mapped[float] = mapped_column(Float, default=0)
    price: Mapped[float] = mapped_column(Float)
    condo_fee: Mapped[float | None] = mapped_column(Float)
    iptu_year: Mapped[float | None] = mapped_column(Float)
    condition: Mapped[str] = mapped_column(String(32), default="bom")  # novo|reformado|bom|precisa_reforma
    features: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(32), default="disponivel")  # disponivel|reservado|vendido|suspenso
    availability_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)
    commission_pct: Mapped[float] = mapped_column(Float, default=5.0)
    commercial_conditions: Mapped[str | None] = mapped_column(Text)
    price_history: Mapped[list] = mapped_column(JSON, default=list)  # [{date, price}]
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(64), default="carteira_propria")
    is_fictitious: Mapped[bool] = mapped_column(Boolean, default=False)
    matched_at: Mapped[datetime | None] = mapped_column(DateTime)  # última busca reversa por compradores
    matched_signature: Mapped[str | None] = mapped_column(String(64))  # preço/status na última busca
    published: Mapped[bool] = mapped_column(Boolean, default=False)  # visível na vitrine pública (decisão humana)
    listed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    photos: Mapped[list["PropertyPhoto"]] = relationship(order_by="PropertyPhoto.position", lazy="selectin",
                                                         cascade="all, delete-orphan", passive_deletes=True)

    @property
    def match_signature(self) -> str:
        return f"{self.price:.0f}|{self.status}"

    @property
    def price_per_m2(self) -> float | None:
        return round(self.price / self.area_m2, 2) if self.area_m2 else None


class Interaction(Base):
    __tablename__ = "interactions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    direction: Mapped[str] = mapped_column(String(8))  # in|out|note
    channel: Mapped[str] = mapped_column(String(32), default="whatsapp")
    content: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(64), default="lead")  # lead|agente|corretora|sistema
    flagged_injection: Mapped[bool] = mapped_column(Boolean, default=False)
    extracted: Mapped[dict] = mapped_column(JSON, default=dict)
    external_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    lead: Mapped[Lead] = relationship(back_populates="interactions")


class Action(Base):
    """Unidade de decisão do agente: proposta -> validação -> (aprovação) -> execução -> resultado."""
    __tablename__ = "actions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    agent: Mapped[str] = mapped_column(String(32))
    action_type: Mapped[str] = mapped_column(String(48), index=True)
    lead_id: Mapped[str | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"), index=True)
    property_id: Mapped[str | None] = mapped_column(ForeignKey("properties.id", ondelete="SET NULL"))
    objective: Mapped[str] = mapped_column(String(300))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    data_used: Mapped[dict] = mapped_column(JSON, default=dict)
    priority: Mapped[int] = mapped_column(Integer, default=50)
    permission_required: Mapped[str] = mapped_column(String(64), default="nenhuma")
    status: Mapped[str] = mapped_column(String(24), default="proposed", index=True)
    # proposed|pending_approval|approved|rejected|scheduled|executed|failed|blocked
    risk_notes: Mapped[list] = mapped_column(JSON, default=list)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime | None] = mapped_column(DateTime)
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_note: Mapped[str | None] = mapped_column(Text)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime)
    run_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Task(Base):
    """Fila persistente de tarefas (sobrevive a reinicializações)."""
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|running|done|dead|cancelled
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=4)
    run_after: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    dedupe_key: Mapped[str | None] = mapped_column(String(160), unique=True)
    last_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    trigger: Mapped[str] = mapped_column(String(32), default="manual")
    status: Mapped[str] = mapped_column(String(16), default="running")  # running|done|aborted|failed
    mode: Mapped[int] = mapped_column(Integer, default=2)
    phases: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    errors: Mapped[list] = mapped_column(JSON, default=list)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(64))
    event: Mapped[str] = mapped_column(String(64), index=True)
    entity: Mapped[str | None] = mapped_column(String(32))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class MarketInfo(Base):
    """Conhecimento de mercado — sempre com fonte, data e confiabilidade."""
    __tablename__ = "market_info"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    neighborhood: Mapped[str] = mapped_column(String(64), index=True)
    topic: Mapped[str] = mapped_column(String(48))  # preco_m2|perfil|infraestrutura|mobilidade|...
    value_num: Mapped[float | None] = mapped_column(Float)
    value_text: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(500))
    reference_date: Mapped[datetime | None] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    confidence: Mapped[str] = mapped_column(String(16), default="baixa")  # alta|media|baixa|pendente
    notes: Mapped[str | None] = mapped_column(Text)


class Opportunity(Base):
    """Oportunidades de prospecção (compradores/vendedores) e captação (imóveis)."""
    __tablename__ = "opportunities"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    kind: Mapped[str] = mapped_column(String(24))  # captacao|prospeccao|parceria|reativacao
    source: Mapped[str] = mapped_column(String(64))
    source_ref: Mapped[str | None] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(300))
    neighborhood: Mapped[str | None] = mapped_column(String(64))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[int] = mapped_column(Integer, default=0)
    score_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(24), default="nova")  # nova|em_analise|abordagem_proposta|convertida|descartada
    dedupe_key: Mapped[str] = mapped_column(String(160), unique=True)
    lead_id: Mapped[str | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"))
    is_fictitious: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Visit(Base):
    __tablename__ = "visits"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(16), default="agendada")  # proposta|agendada|realizada|cancelada|no_show
    calendar_event_id: Mapped[str | None] = mapped_column(String(128))
    feedback: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("lead_id", "property_id", "scheduled_at", name="uq_visit"),)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class OutboundMessage(Base):
    """Registro de envio (real ou mock) — base para deduplicação de mensagens."""
    __tablename__ = "outbound_messages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(String(32), default="whatsapp")
    to: Mapped[str | None] = mapped_column(String(64))
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(32))  # mock|meta
    provider_message_id: Mapped[str | None] = mapped_column(String(128))
    action_id: Mapped[str | None] = mapped_column(String(32), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LLMUsage(Base):
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    purpose: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(16), default="corretora")  # admin|corretora|assistente
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)  # incrementar = encerra todas as sessões
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PropertyPhoto(Base):
    """Foto do imóvel guardada no próprio banco (comprimida no celular antes do envio)."""
    __tablename__ = "property_photos"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"), index=True)
    content_type: Mapped[str] = mapped_column(String(32), default="image/jpeg")
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)  # não carrega a imagem em listagens
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
