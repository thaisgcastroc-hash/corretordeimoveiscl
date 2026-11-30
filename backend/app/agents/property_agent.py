"""Agente Imobiliário: analisa a carteira e recomenda imóveis compatíveis (nos dois sentidos)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Lead, Property
from ..services import messaging
from ..services.matching import best_matches, buyers_for_property
from .base import propose

AGENT = "imobiliario"


def recommend_for_lead(session: Session, lead: Lead, limit: int = 5) -> list[dict]:
    props = session.scalars(select(Property).where(Property.status == "disponivel")).all()
    return best_matches(lead, props, limit=limit, min_pct=40)


def buyers_for(session: Session, prop: Property, min_pct: int = 70) -> list[dict]:
    leads = session.scalars(select(Lead).where(Lead.opted_out.is_(False))).all()
    return buyers_for_property(prop, leads, min_pct=min_pct)


def scan_new_properties(session: Session, run_id: str | None = None, per_property: int = 10) -> dict:
    """Quando um imóvel entra (ou muda) na carteira, procura compradores compatíveis e propõe avisos."""
    props = [p for p in session.scalars(select(Property).where(Property.status == "disponivel")).all()
             if p.matched_signature != p.match_signature]
    proposed = 0
    notified: set[str] = set()  # no máximo um aviso de novo imóvel por lead por varredura
    for prop in sorted(props, key=lambda p: p.created_at):
        buyers = buyers_for(session, prop)[:per_property]
        for b in buyers:
            lead = session.get(Lead, b["lead_id"])
            if lead.id in notified or prop.id in (lead.interested_property_ids or []):
                continue
            if lead.stage in {"negociacao", "proposta_enviada", "documentacao"}:
                continue
            if lead.stage in {"nutricao"} and not lead.consent:
                continue
            msg, gen = messaging.followup_message(session, lead, "new_match", prop)
            a = propose(session, agent=AGENT, action_type="notify_new_match", lead=lead, property_id=prop.id,
                        run_id=run_id, objective=f"Apresentar {prop.code} ({b['compatibility']}% compatível)",
                        idem=("match", prop.price), priority=50 + b["compatibility"] // 4 + lead.score // 10,
                        payload={"message": msg, "generated_by": gen, "compatibility": b["compatibility"]},
                        data_used={"reasons": b["reasons"], "attention": b["attention"], "differences": b["differences"]})
            if a:
                proposed += 1
                notified.add(lead.id)
        prop.matched_at = utcnow()
        prop.matched_signature = prop.match_signature
    return {"properties_scanned": len(props), "actions_proposed": proposed}


def compare(session: Session, codes: list[str], lead: Lead | None = None) -> list[dict]:
    out = []
    for code in codes:
        p = session.scalar(select(Property).where(Property.code == code.upper()))
        if not p:
            out.append({"code": code, "error": "não encontrado"})
            continue
        row = {"code": p.code, "title": p.title, "neighborhood": p.neighborhood, "price": p.price,
               "area_m2": p.area_m2, "price_per_m2": p.price_per_m2, "bedrooms": p.bedrooms, "parking": p.parking,
               "condo_fee": p.condo_fee, "condition": p.condition, "features": p.features, "status": p.status,
               "days_listed": (utcnow() - p.listed_at).days, "is_fictitious": p.is_fictitious}
        if lead:
            from ..services.matching import match
            m = match(lead.preferences, p)
            row["compatibility"] = m["compatibility"]
            row["attention"] = m["attention"]
        out.append(row)
    return out
