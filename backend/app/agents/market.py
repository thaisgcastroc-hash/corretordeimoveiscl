"""Agente de Mercado: base de conhecimento por bairro — sempre com fonte, data e confiabilidade.

Regra: nenhum número de mercado é inventado. Valores vêm de (a) importação com fonte declarada ou
(b) cálculo sobre a carteira cadastrada, identificado como "referência interna".
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.audit import audit
from ..data.neighborhoods import GENERAL_SOURCE, NEIGHBORHOODS
from ..db import utcnow
from ..models import Lead, MarketInfo, Property

AGENT = "mercado"
STALE_DAYS = 90
VALID_CONFIDENCE = {"alta", "media", "baixa"}


def seed_knowledge(session: Session) -> int:
    n = 0
    for name, info in NEIGHBORHOODS.items():
        exists = session.scalar(select(MarketInfo.id).where(MarketInfo.neighborhood == name,
                                                            MarketInfo.topic == "perfil"))
        if exists:
            continue
        session.add(MarketInfo(neighborhood=name, topic="perfil", value_text=info["perfil"], source=GENERAL_SOURCE,
                               confidence="baixa", notes="Texto inicial genérico; revisar."))
        session.add(MarketInfo(neighborhood=name, topic="preco_m2", value_num=None, source="Pendente de fonte",
                               confidence="pendente",
                               notes="Importar de fonte confiável (ex.: índice FipeZAP, ITBI/Prefeitura, laudos)."))
        n += 2
    return n


def import_data(session: Session, rows: list[dict], actor: str = "corretora") -> dict:
    ok, errors = 0, []
    for i, r in enumerate(rows):
        if not r.get("source") or not r.get("neighborhood") or not r.get("topic"):
            errors.append({"row": i, "error": "source, neighborhood e topic são obrigatórios"})
            continue
        if r.get("confidence", "media") not in VALID_CONFIDENCE:
            errors.append({"row": i, "error": "confidence deve ser alta|media|baixa"})
            continue
        ref = r.get("reference_date")
        session.add(MarketInfo(neighborhood=r["neighborhood"], topic=r["topic"], value_num=r.get("value_num"),
                               value_text=r.get("value_text"), unit=r.get("unit"), source=r["source"],
                               source_url=r.get("source_url"), confidence=r.get("confidence", "media"),
                               reference_date=datetime.fromisoformat(ref) if ref else None, notes=r.get("notes")))
        ok += 1
    audit(session, actor, "market_import", imported=ok, errors=len(errors))
    return {"imported": ok, "errors": errors}


def internal_stats(session: Session) -> dict[str, dict]:
    props = session.scalars(select(Property)).all()
    leads = session.scalars(select(Lead).where(Lead.lead_type != "vendedor")).all()
    out: dict[str, dict] = {}
    for name in NEIGHBORHOODS:
        ps = [p for p in props if p.neighborhood == name]
        avail = [p for p in ps if p.status == "disponivel"]
        ppm = [p.price_per_m2 for p in avail if p.price_per_m2]
        sold = [p for p in ps if p.status == "vendido"]
        demand = sum(1 for lead in leads if name in ((lead.preferences or {}).get("neighborhoods") or [])
                     and not lead.opted_out)
        days = [(utcnow() - p.listed_at).days for p in avail]
        out[name] = {
            "carteira_disponivel": len(avail), "vendidos_na_base": len(sold), "demanda_compradores": demand,
            "preco_m2_medio_carteira": round(sum(ppm) / len(ppm)) if ppm else None,
            "amostra_preco_m2": len(ppm),
            "dias_medios_anunciado": round(sum(days) / len(days)) if days else None,
            "condominio_medio_carteira": round(sum(p.condo_fee for p in avail if p.condo_fee) /
                                              max(1, len([p for p in avail if p.condo_fee]))) if avail else None,
            "fonte": "Referência interna calculada sobre a carteira cadastrada"
                     + (" (contém dados FICTÍCIOS de teste)" if any(p.is_fictitious for p in ps) else ""),
            "confiabilidade": "media" if len(ppm) >= 5 else "baixa",
            "demanda_vs_oferta": round(demand / len(avail), 2) if avail else None,
        }
    return out


def knowledge(session: Session, neighborhood: str | None = None) -> list[dict]:
    q = select(MarketInfo)
    if neighborhood:
        q = q.where(MarketInfo.neighborhood == neighborhood)
    rows = session.scalars(q.order_by(MarketInfo.neighborhood, MarketInfo.topic)).all()
    now = utcnow()
    return [{"neighborhood": r.neighborhood, "topic": r.topic, "value_num": r.value_num, "value_text": r.value_text,
             "unit": r.unit, "source": r.source, "source_url": r.source_url, "confidence": r.confidence,
             "reference_date": r.reference_date.isoformat() if r.reference_date else None,
             "updated_at": r.updated_at.isoformat(timespec="seconds"),
             "stale": (now - r.updated_at) > timedelta(days=STALE_DAYS), "notes": r.notes} for r in rows]


def health(session: Session) -> dict:
    rows = session.scalars(select(MarketInfo)).all()
    pending = [r for r in rows if r.confidence == "pendente"]
    stale = [r for r in rows if (utcnow() - r.updated_at) > timedelta(days=STALE_DAYS)]
    return {"total": len(rows), "pendentes_de_fonte": len(pending), "desatualizados": len(stale),
            "alerta": "Preço/m² de mercado ainda sem fonte verificada — usar apenas referência interna"
            if pending else None}
