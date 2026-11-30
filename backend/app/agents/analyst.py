"""Agente Analista: métricas comerciais, gargalos e recomendações."""
from __future__ import annotations

from collections import Counter
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import FUNNEL_STAGES, STAGES, Action, Lead, Property, Visit
from ..services.matching import buyers_for_property

STAGE_INDEX = {s: i for i, s in enumerate(FUNNEL_STAGES)}


def _reached(lead: Lead) -> int:
    """Índice máximo do funil alcançado (perdidos/nutrição contam até onde chegaram, via breakdown)."""
    cur = STAGE_INDEX.get(lead.stage, 0)
    return max(cur, lead.max_stage_index or 0)


def dashboard(session: Session, days: int | None = None) -> dict:
    q = select(Lead).where(Lead.lead_type != "vendedor")
    if days:
        q = q.where(Lead.created_at >= utcnow() - timedelta(days=days))
    leads = session.scalars(q).all()
    total = len(leads)
    reached = Counter()
    for lead in leads:
        r = _reached(lead)
        for i in range(r + 1):
            reached[FUNNEL_STAGES[i]] += 1
    funnel = []
    for i, s in enumerate(FUNNEL_STAGES):
        nxt = FUNNEL_STAGES[i + 1] if i + 1 < len(FUNNEL_STAGES) else None
        conv = round(100 * reached[nxt] / reached[s], 1) if nxt and reached[s] else None
        funnel.append({"stage": s, "label": dict(STAGES)[s], "reached": reached[s], "conversion_to_next": conv})

    by_stage = Counter(lead.stage for lead in leads)
    qualified = sum(1 for lead in leads if _reached(lead) >= STAGE_INDEX["qualificado"])
    sold = [lead for lead in leads if lead.stage == "venda_concluida"]
    vgv = sum(lead.deal_value or 0 for lead in sold)
    commission = sum((lead.deal_value or 0) * (lead.commission_pct or 0) / 100 for lead in sold)
    pipeline_value = sum((lead.preferences or {}).get("budget_max") or 0 for lead in leads
                         if lead.stage in {"negociacao", "proposta_enviada", "documentacao"})
    resp = [lead.first_response_seconds for lead in leads if lead.first_response_seconds is not None]
    costs = [lead.acquisition_cost for lead in leads if lead.acquisition_cost is not None]
    total_cost = sum(costs) if costs else None

    source_q = Counter()
    source_tot = Counter()
    for lead in leads:
        source_tot[lead.source] += 1
        if _reached(lead) >= STAGE_INDEX["qualificado"]:
            source_q[lead.source] += 1
    sources = sorted([{"source": s, "leads": n, "qualified": source_q[s],
                       "qualified_rate": round(100 * source_q[s] / n, 1)} for s, n in source_tot.items()],
                     key=lambda r: (-r["qualified"], -r["qualified_rate"]))
    losses = Counter(lead.lost_reason or "não informado" for lead in leads if lead.stage == "oportunidade_perdida")

    props = session.scalars(select(Property)).all()
    interest = Counter()
    for lead in leads:
        for pid in lead.interested_property_ids or []:
            interest[pid] += 1
    pmap = {p.id: p for p in props}
    top_props = [{"code": pmap[pid].code, "title": pmap[pid].title, "neighborhood": pmap[pid].neighborhood,
                  "interested_leads": n} for pid, n in interest.most_common(8) if pid in pmap]

    visits = session.scalars(select(Visit)).all()
    pending = session.scalar(select(func.count()).select_from(Action).where(Action.status == "pending_approval"))
    reactivation = [lead for lead in leads if lead.stage in {"nutricao", "oportunidade_perdida"} and lead.consent
                    and not lead.opted_out and lead.last_contact_at
                    and lead.last_contact_at < utcnow() - timedelta(days=60)
                    and lead.lost_reason != "Solicitou interrupção de contato"]

    return {
        "has_fictitious_data": any(lead.is_fictitious for lead in leads),
        "kpis": {
            "leads_captados": total,
            "leads_qualificados": qualified,
            "leads_prioritarios": sum(1 for lead in leads if lead.temperature == "prioritario"
                                      and lead.stage not in {"venda_concluida", "oportunidade_perdida"}),
            "leads_quentes": sum(1 for lead in leads if lead.temperature == "quente"
                                 and lead.stage not in {"venda_concluida", "oportunidade_perdida"}),
            "visitas_agendadas": sum(1 for v in visits if v.status == "agendada"),
            "visitas_realizadas": sum(1 for v in visits if v.status == "realizada"),
            "propostas_enviadas": reached["proposta_enviada"],
            "vendas_concluidas": len(sold),
            "vgv": vgv, "comissoes_previstas": round(commission, 2),
            "valor_em_negociacao": pipeline_value,
            "tempo_medio_resposta_min": round(sum(resp) / len(resp) / 60, 1) if resp else None,
            "custo_por_lead": round(total_cost / len(costs), 2) if costs else None,
            "custo_por_oportunidade_qualificada": round(total_cost / qualified, 2) if costs and qualified else None,
            "acoes_pendentes": pending,
        },
        "by_stage": {s: by_stage.get(s, 0) for s, _ in STAGES},
        "funnel": funnel,
        "sources": sources,
        "loss_reasons": [{"reason": r, "count": n} for r, n in losses.most_common()],
        "top_properties": top_props,
        "reactivation": [{"lead_id": lead.id, "name": lead.name, "stage": lead.stage,
                          "last_contact_days": (utcnow() - lead.last_contact_at).days} for lead in reactivation[:15]],
        "reactivation_count": len(reactivation),
    }


def bottlenecks(session: Session) -> dict:
    d = dashboard(session)
    findings, recs = [], []
    worst = None
    for f in d["funnel"][:-1]:
        if f["reached"] >= 3 and f["conversion_to_next"] is not None:
            if worst is None or f["conversion_to_next"] < worst["conversion_to_next"]:
                worst = f
    if worst:
        findings.append(f"Menor conversão: '{worst['label']}' → próxima etapa ({worst['conversion_to_next']}%)")
        tips = {
            "novo_lead": "Responder novos leads em minutos; ativar resposta automática no Modo 3 para 'reply_inbound'.",
            "primeiro_contato": "Revisar a primeira mensagem: ser específico e fazer uma pergunta fácil de responder.",
            "em_qualificacao": "Reduzir perguntas por mensagem e apresentar 1–2 imóveis cedo para gerar engajamento.",
            "qualificado": "Apresentar imóveis compatíveis em até 24h após a qualificação.",
            "imoveis_apresentados": "Oferecer horários concretos de visita junto com cada apresentação.",
            "visita_agendada": "Confirmar visitas na véspera para reduzir não comparecimento.",
            "visita_realizada": "Fazer follow-up pós-visita em até 24h e mapear objeções.",
            "negociacao": "Usar o Agente de Negociação para preparar argumentos com dados da carteira.",
            "proposta_enviada": "Acompanhar resposta do proprietário e manter cliente informado a cada 48h.",
            "documentacao": "Antecipar checklist de documentos e certidões.",
        }
        recs.append(tips.get(worst["stage"], "Analisar etapa com a corretora."))
    if d["loss_reasons"]:
        top = d["loss_reasons"][0]
        findings.append(f"Principal motivo de perda: {top['reason']} ({top['count']})")
        if "preço" in top["reason"].lower() or "orçamento" in top["reason"].lower():
            recs.append("Qualificar orçamento mais cedo e ampliar captação na faixa de preço mais procurada.")
        if "financiamento" in top["reason"].lower():
            recs.append("Encaminhar leads para simulação de crédito antes das visitas.")
    leads = session.scalars(select(Lead).where(Lead.stage.notin_(["venda_concluida", "oportunidade_perdida"]))).all()
    stale = [lead for lead in leads if lead.last_contact_at and lead.last_contact_at < utcnow() - timedelta(days=7)
             and not lead.opted_out]
    if stale:
        findings.append(f"{len(stale)} lead(s) ativo(s) sem contato há mais de 7 dias")
        recs.append("Rodar o ciclo de follow-up e aprovar as mensagens sugeridas no painel.")
    # Demanda sem oferta
    props = session.scalars(select(Property).where(Property.status == "disponivel")).all()
    no_match = [lead for lead in leads if lead.preferences.get("budget_max") and
                not any(p.price <= lead.preferences["budget_max"] * 1.05 and
                        (not lead.preferences.get("neighborhoods") or p.neighborhood in lead.preferences["neighborhoods"])
                        for p in props)]
    if no_match:
        nbs = Counter(n for lead in no_match for n in lead.preferences.get("neighborhoods", []))
        findings.append(f"{len(no_match)} comprador(es) sem imóvel compatível na carteira")
        if nbs:
            recs.append("Priorizar captação em: " + ", ".join(f"{n} ({c})" for n, c in nbs.most_common(3)))
    if d["kpis"]["tempo_medio_resposta_min"] and d["kpis"]["tempo_medio_resposta_min"] > 30:
        findings.append(f"Tempo médio de resposta alto: {d['kpis']['tempo_medio_resposta_min']} min")
        recs.append("Considerar Modo 3 com 'reply_inbound' pré-autorizado no horário comercial.")
    return {"findings": findings, "recommendations": recs, "funnel": d["funnel"],
            "based_on_fictitious_data": d["has_fictitious_data"]}


def prioritize_listings(session: Session, limit: int = 10) -> list[dict]:
    props = session.scalars(select(Property).where(Property.status == "disponivel")).all()
    leads = session.scalars(select(Lead).where(Lead.opted_out.is_(False))).all()
    out = []
    for p in props:
        buyers = buyers_for_property(p, leads, min_pct=70)
        days = (utcnow() - p.listed_at).days
        hot = sum(1 for b in buyers if b["score"] >= 60)
        prio = len(buyers) * 10 + hot * 10 + min(days, 120) // 10
        out.append({"code": p.code, "title": p.title, "neighborhood": p.neighborhood, "price": p.price,
                    "compatible_buyers": len(buyers), "hot_buyers": hot, "days_listed": days, "priority": prio,
                    "why": f"{len(buyers)} comprador(es) compatível(is), {hot} quente(s); anunciado há {days} dias"})
    out.sort(key=lambda r: -r["priority"])
    return out[:limit]
