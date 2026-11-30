"""Interface de comando em linguagem natural para a corretora.

Converte pedidos em intenções estruturadas (determinístico, por palavras-chave) e executa apenas
consultas/análises ou propostas de ações — que seguem o fluxo normal de permissões.
"""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..data.neighborhoods import NEIGHBORHOODS
from ..models import Lead, Property, Visit
from ..services import messaging
from . import analyst, followup, hunter, market, property_agent
from .base import propose


def _n(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


INTENTS = [
    ("hot_leads", [r"mais proximos? de comprar", r"leads? (mais )?quentes", r"prioritari", r"quem (esta|ta) pronto"]),
    ("find_buyers", [r"compradores? compat", r"quem (se interessa|combina)", r"buyers?"]),
    ("followups_today", [r"follow.?up", r"acompanhamento", r"retornar hoje", r"precisam de contato"]),
    ("reactivation", [r"reativ", r"clientes antigos", r"leads antigos"]),
    ("captacao", [r"capta", r"oportunidades de captacao", r"novos imoveis para captar"]),
    ("compare", [r"compar"]),
    ("visits", [r"visitas?", r"agenda da semana"]),
    ("losses", [r"perdendo vendas", r"motivos? de perda", r"por que (estou )?perd", r"gargal"]),
    ("report", [r"relatorio", r"resumo (comercial|do mes)", r"mensal"]),
    ("prioritize_listings", [r"priorizar (na )?divulga", r"quais imoveis (devo )?prioriz", r"divulgacao"]),
    ("market", [r"mercado", r"preco medio", r"metro quadrado", r"m2"]),
]

CODE_RE = re.compile(r"\b([A-Z]{2,4}-?\d{2,4})\b")


def parse(text: str) -> dict:
    t = _n(text)
    intent = "help"
    for name, pats in INTENTS:
        if any(re.search(p, t) for p in pats):
            intent = name
            break
    codes = [c.upper() for c in CODE_RE.findall(text.upper())]
    nb = next((n for n, info in NEIGHBORHOODS.items()
               if any(re.search(r"\b" + re.escape(_n(a)) + r"\b", t) for a in [n] + info["aliases"] if a != "ro")), None)
    return {"intent": intent, "property_codes": codes, "neighborhood": nb, "raw": text}


def execute(session: Session, text: str) -> dict:
    cmd = parse(text)
    i = cmd["intent"]
    out: dict = {"command": cmd, "intent": i}

    if i == "hot_leads":
        leads = session.scalars(select(Lead).where(Lead.opted_out.is_(False),
                                                   Lead.stage.notin_(["venda_concluida", "oportunidade_perdida"]))
                                .order_by(Lead.score.desc()).limit(10)).all()
        out["answer"] = "Leads mais próximos de comprar (score explicável):"
        out["items"] = [{"lead_id": lead.id, "name": lead.name, "score": lead.score, "class": lead.temperature,
                         "stage": lead.stage, "why": {k: v["why"] for k, v in (lead.score_breakdown or {}).get("parts", {}).items()}}
                        for lead in leads]

    elif i == "find_buyers":
        if not cmd["property_codes"]:
            return out | {"answer": "Informe o código do imóvel (ex.: NIT-012)."}
        p = session.scalar(select(Property).where(Property.code == cmd["property_codes"][0]))
        if not p:
            return out | {"answer": f"Imóvel {cmd['property_codes'][0]} não encontrado."}
        buyers = property_agent.buyers_for(session, p, min_pct=60)
        out["answer"] = f"{len(buyers)} comprador(es) compatível(is) com {p.code}:"
        out["items"] = [{k: b[k] for k in ("lead_id", "lead_name", "score", "stage", "compatibility", "reasons",
                                           "differences")} for b in buyers[:15]]

    elif i == "followups_today":
        items = followup.due_today(session)
        out["answer"] = f"{len(items)} lead(s) precisam de acompanhamento hoje. Rode o ciclo para gerar as mensagens."
        out["items"] = items[:25]

    elif i == "reactivation":
        leads = hunter.stale_leads_for_reactivation(session)
        items = []
        for lead in leads[:30]:
            msg, gen = messaging.followup_message(session, lead, "reactivation")
            items.append({"lead_id": lead.id, "message": msg})
        if items:
            a = propose(session, agent="followup", action_type="campaign", objective=f"Reativar {len(items)} clientes antigos",
                        idem=("reactivation_campaign", tuple(sorted(x["lead_id"] for x in items))),
                        payload={"items": items, "trigger": "reactivation"}, priority=45)
            out["action_id"] = a.id if a else None
            out["answer"] = (f"Preparei {len(items)} mensagens de reativação (apenas leads com consentimento e sem "
                             f"pedido de interrupção). A campanha exige sua aprovação no painel.")
            if a is None:
                out["answer"] += " (Já existe uma campanha idêntica proposta.)"
        else:
            out["answer"] = "Nenhum lead elegível para reativação (consentimento + 60 dias sem contato)."
        out["items"] = items

    elif i == "captacao":
        out["items"] = hunter.captacao_opportunities(session, cmd["neighborhood"])
        stats = market.internal_stats(session)
        nb = cmd["neighborhood"]
        out["answer"] = (f"Oportunidades de captação{' em ' + nb if nb else ''}: {len(out['items'])}. ")
        if nb:
            s = stats[nb]
            out["answer"] += (f"Demanda: {s['demanda_compradores']} comprador(es) ativos para "
                              f"{s['carteira_disponivel']} imóvel(is) disponível(is) na carteira.")
            out["market_reference"] = s

    elif i == "compare":
        if len(cmd["property_codes"]) < 2:
            return out | {"answer": "Informe ao menos dois códigos de imóveis para comparar."}
        out["items"] = property_agent.compare(session, cmd["property_codes"])
        out["answer"] = "Comparativo (dados cadastrados):"

    elif i == "visits":
        vs = session.scalars(select(Visit).where(Visit.status.in_(["agendada", "proposta"])).order_by(Visit.scheduled_at)).all()
        out["items"] = [{"visit_id": v.id, "when": v.scheduled_at.isoformat(), "lead": session.get(Lead, v.lead_id).name,
                         "property": session.get(Property, v.property_id).code,
                         "neighborhood": session.get(Property, v.property_id).neighborhood, "status": v.status}
                        for v in vs]
        out["answer"] = f"{len(vs)} visita(s) agendada(s), ordenadas por data (agrupe por bairro para otimizar rotas)."

    elif i in ("losses", "report"):
        b = analyst.bottlenecks(session)
        out["answer"] = "Diagnóstico comercial:" if i == "losses" else "Relatório comercial:"
        out["findings"], out["recommendations"] = b["findings"], b["recommendations"]
        if i == "report":
            d = analyst.dashboard(session)
            out["kpis"], out["funnel"], out["sources"] = d["kpis"], d["funnel"], d["sources"][:5]
        if b["based_on_fictitious_data"]:
            out["warning"] = "Análise baseada em dados FICTÍCIOS de teste."

    elif i == "prioritize_listings":
        out["items"] = analyst.prioritize_listings(session)
        out["answer"] = "Imóveis a priorizar na divulgação (demanda compatível na base + tempo de anúncio):"

    elif i == "market":
        nb = cmd["neighborhood"]
        out["items"] = market.knowledge(session, nb)
        out["internal_reference"] = market.internal_stats(session).get(nb) if nb else None
        out["answer"] = ("Base de conhecimento (com fonte e confiabilidade). Valores de mercado sem fonte "
                         "verificada não são exibidos.")
    else:
        out["answer"] = ("Posso ajudar com: leads mais próximos de comprar; compradores compatíveis com um imóvel "
                         "(informe o código); follow-ups de hoje; reativação de clientes antigos; captação em um "
                         "bairro; comparar imóveis; visitas da semana; motivos de perda; relatório mensal; imóveis a "
                         "priorizar; dados de mercado de um bairro.")
    return out
