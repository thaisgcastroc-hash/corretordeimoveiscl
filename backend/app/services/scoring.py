"""Lead scoring explicável (0–100).

Distribuição: Intenção 25 | Compatibilidade financeira 25 | Urgência 20 | Engajamento 15 | Carteira 15.

Não-discriminação: o cálculo lê SOMENTE os campos listados em ALLOWED_PREF_FIELDS, o estágio
do pipeline, datas de interação e compatibilidade com a carteira. Nome, gênero, idade, origem,
religião, estado civil, bairro de residência ou qualquer característica pessoal sensível não são
considerados.
"""
from __future__ import annotations

from datetime import timedelta

from ..db import utcnow
from ..models import Lead, Property
from .matching import best_matches

ALLOWED_PREF_FIELDS = {"purpose", "budget_max", "budget_min", "down_payment", "financing", "timeline_months",
                       "neighborhoods", "bedrooms", "parking", "area_min", "features", "max_condo_fee",
                       "condition_pref"}

STAGE_INTENT = {"novo_lead": 0, "primeiro_contato": 3, "em_qualificacao": 6, "qualificado": 11,
                "imoveis_apresentados": 14, "visita_agendada": 18, "visita_realizada": 20, "negociacao": 23,
                "proposta_enviada": 25, "documentacao": 25, "venda_concluida": 25, "nutricao": 2,
                "oportunidade_perdida": 0}


def classify(score: int) -> str:
    if score >= 80:
        return "prioritario"
    if score >= 60:
        return "quente"
    if score >= 30:
        return "morno"
    return "frio"


TEMPERATURE_LABEL = {"prioritario": "Oportunidade prioritária", "quente": "Lead quente",
                     "morno": "Lead morno", "frio": "Lead frio"}


def compute(lead: Lead, properties: list[Property], signals: dict | None = None) -> dict:
    prefs = {k: v for k, v in (lead.preferences or {}).items() if k in ALLOWED_PREF_FIELDS}
    signals = signals or {}
    now = utcnow()
    parts: dict[str, dict] = {}

    # 1) Intenção (25)
    pts = STAGE_INTENT.get(lead.stage, 0)
    why = [f"Etapa '{lead.stage}' (+{pts})"]
    if prefs.get("purpose"):
        pts += 3
        why.append(f"Finalidade definida: {prefs['purpose']} (+3)")
    if signals.get("buy_intent"):
        pts += 4
        why.append("Declarou intenção de compra (+4)")
    if signals.get("wants_visit"):
        pts += 5
        why.append("Pediu/aceitou visita (+5)")
    if signals.get("proposal_signal"):
        pts += 5
        why.append("Mencionou proposta (+5)")
    parts["intencao"] = {"points": min(25, pts), "max": 25, "why": why}

    # 2) Compatibilidade financeira (25)
    pts, why = 0, []
    budget = prefs.get("budget_max")
    if budget:
        pts += 8
        why.append("Orçamento informado (+8)")
        avail = [p for p in properties if p.status == "disponivel"]
        nbs = set(prefs.get("neighborhoods") or [])
        compatible = [p for p in avail if p.price <= budget * 1.05 and (not nbs or p.neighborhood in nbs)]
        if compatible:
            pts += 8
            why.append(f"{len(compatible)} imóvel(is) na faixa de preço e região (+8)")
        else:
            why.append("Nenhum imóvel da carteira na faixa de preço/região (+0)")
    else:
        why.append("Orçamento ainda não informado")
    if prefs.get("down_payment"):
        pts += 4
        why.append("Valor de entrada informado (+4)")
    fin = prefs.get("financing")
    if fin in ("a_vista", "pre_aprovado"):
        pts += 5
        why.append(f"Pagamento: {fin.replace('_', ' ')} (+5)")
    elif fin == "precisa_financiar":
        pts += 2
        why.append("Precisa de financiamento, ainda sem aprovação (+2)")
    parts["financeiro"] = {"points": min(25, pts), "max": 25, "why": why}

    # 3) Urgência (20)
    tl = prefs.get("timeline_months")
    if tl is None:
        pts, why = 0, ["Prazo não informado"]
    elif tl <= 3:
        pts, why = 20, [f"Prazo de até {tl} mês(es) (+20)"]
    elif tl <= 6:
        pts, why = 14, [f"Prazo de {tl} meses (+14)"]
    elif tl <= 12:
        pts, why = 8, [f"Prazo de {tl} meses (+8)"]
    else:
        pts, why = 3, [f"Prazo longo ({tl} meses) (+3)"]
    parts["urgencia"] = {"points": pts, "max": 20, "why": why}

    # 4) Engajamento (15)
    inbound_30d = signals.get("inbound_30d", 0)
    pts = min(8, 2 * inbound_30d)
    why = [f"{inbound_30d} mensagem(ns) recebida(s) em 30 dias (+{pts})"]
    if lead.last_inbound_at:
        days = (now - lead.last_inbound_at).days
        rec = 7 if days <= 3 else 4 if days <= 14 else 2 if days <= 30 else 0
        pts += rec
        why.append(f"Última resposta há {days} dia(s) (+{rec})")
    else:
        why.append("Nunca respondeu")
    parts["engajamento"] = {"points": min(15, pts), "max": 15, "why": why}

    # 5) Compatibilidade com a carteira (15)
    tmp = Lead(preferences=prefs)
    ms = best_matches(tmp, properties, limit=1, min_pct=0)
    best = ms[0]["compatibility"] if ms else 0
    pts = 15 if best >= 85 else 11 if best >= 70 else 7 if best >= 55 else 3 if best >= 40 else 0
    why = [f"Melhor compatibilidade na carteira: {best}% ({ms[0]['code']})" if ms else "Sem dados para matching",
           f"(+{pts})"]
    parts["carteira"] = {"points": pts, "max": 15, "why": why}

    total = sum(p["points"] for p in parts.values())
    if lead.stage in {"oportunidade_perdida"} or lead.opted_out:
        total = min(total, 10)
    cls = classify(total)
    return {"score": total, "classification": cls, "label": TEMPERATURE_LABEL[cls], "parts": parts,
            "computed_at": now.isoformat(timespec="seconds"),
            "policy": "Sem uso de características pessoais sensíveis"}


def lead_signals(lead: Lead) -> dict:
    now = utcnow()
    since = now - timedelta(days=30)
    sig = {"inbound_30d": 0}
    for it in lead.interactions:
        if it.direction != "in":
            continue
        if it.created_at >= since:
            sig["inbound_30d"] += 1
        ex = it.extracted or {}
        if it.created_at >= now - timedelta(days=60):
            for k in ("buy_intent", "wants_visit", "proposal_signal"):
                if ex.get(k):
                    sig[k] = True
    return sig


def rescore(lead: Lead, properties: list[Property]) -> tuple[int, int]:
    old = lead.score
    res = compute(lead, properties, lead_signals(lead))
    lead.score = res["score"]
    lead.temperature = res["classification"]
    lead.score_breakdown = res
    return old, lead.score
