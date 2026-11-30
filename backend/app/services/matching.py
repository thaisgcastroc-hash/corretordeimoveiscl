"""Motor de matching imobiliário explicável (comprador <-> imóvel).

Prioriza adequação ao cliente: a comissão NÃO entra no cálculo de compatibilidade.
"""
from __future__ import annotations

from datetime import timedelta

from ..data.neighborhoods import NEIGHBORHOODS, REGION_MEMBERS
from ..db import utcnow
from ..models import Lead, Property

WEIGHTS = {"orcamento": 30, "localizacao": 20, "quartos": 15, "vagas": 10, "metragem": 10,
           "condominio": 5, "caracteristicas": 5, "conservacao": 5}
AVAILABILITY_MAX_AGE_DAYS = 30


def _brl(v: float | None) -> str:
    if v is None:
        return "não informado"
    return "R$ " + f"{v:,.0f}".replace(",", ".")


def _region(nb: str) -> str | None:
    return NEIGHBORHOODS.get(nb, {}).get("regiao")


def match(lead_prefs: dict, prop: Property) -> dict:
    p = lead_prefs or {}
    score = 0.0
    reasons, attention, diffs = [], [], []
    considered = 0.0

    # Orçamento
    budget = p.get("budget_max")
    if budget:
        considered += WEIGHTS["orcamento"]
        if prop.price <= budget:
            score += WEIGHTS["orcamento"]
            reasons.append(f"Preço {_brl(prop.price)} dentro do orçamento ({_brl(budget)})")
            if p.get("budget_min") and prop.price < p["budget_min"] * 0.8:
                attention.append("Valor bem abaixo da faixa informada — confirmar se atende ao padrão desejado")
        elif prop.price <= budget * 1.10:
            pct = (prop.price / budget - 1) * 100
            score += WEIGHTS["orcamento"] * 0.4
            attention.append(f"Preço {pct:.0f}% acima do orçamento informado")
            diffs.append(f"Orçamento: {_brl(budget)} x preço {_brl(prop.price)}")
        else:
            diffs.append(f"Preço {_brl(prop.price)} excede o orçamento em mais de 10%")
            attention.append("Fora do orçamento")

    # Localização
    nbs = p.get("neighborhoods") or []
    if nbs:
        considered += WEIGHTS["localizacao"]
        expanded = set(nbs)
        for n in nbs:
            expanded |= set(REGION_MEMBERS.get(n, []))
        if prop.neighborhood in expanded:
            score += WEIGHTS["localizacao"]
            reasons.append(f"Localizado em {prop.neighborhood}, bairro de interesse")
        elif any(_region(n) and _region(n) == _region(prop.neighborhood) for n in nbs):
            score += WEIGHTS["localizacao"] * 0.5
            diffs.append(f"Bairro {prop.neighborhood} não está na lista, mas é da mesma região")
        else:
            diffs.append(f"Bairro {prop.neighborhood} fora das regiões de interesse")

    # Quartos
    if p.get("bedrooms"):
        considered += WEIGHTS["quartos"]
        if prop.bedrooms >= p["bedrooms"]:
            score += WEIGHTS["quartos"]
            reasons.append(f"{prop.bedrooms} quarto(s) — atende ao mínimo de {p['bedrooms']}")
        elif prop.bedrooms == p["bedrooms"] - 1:
            score += WEIGHTS["quartos"] * 0.4
            diffs.append(f"{prop.bedrooms} quarto(s), um a menos que o desejado")
        else:
            diffs.append(f"{prop.bedrooms} quarto(s), abaixo do desejado ({p['bedrooms']})")

    # Vagas
    if p.get("parking") is not None and p.get("parking") != "":
        considered += WEIGHTS["vagas"]
        if prop.parking >= int(p["parking"]):
            score += WEIGHTS["vagas"]
            if p["parking"]:
                reasons.append(f"{prop.parking} vaga(s) de garagem")
        else:
            diffs.append(f"{prop.parking} vaga(s) — cliente deseja {p['parking']}")

    # Metragem
    if p.get("area_min"):
        considered += WEIGHTS["metragem"]
        if prop.area_m2 >= p["area_min"]:
            score += WEIGHTS["metragem"]
            reasons.append(f"{prop.area_m2:.0f} m², acima do mínimo de {p['area_min']:.0f} m²")
        elif prop.area_m2 >= p["area_min"] * 0.9:
            score += WEIGHTS["metragem"] * 0.5
            diffs.append(f"{prop.area_m2:.0f} m², levemente abaixo de {p['area_min']:.0f} m²")
        else:
            diffs.append(f"{prop.area_m2:.0f} m², abaixo do desejado")

    # Condomínio
    if p.get("max_condo_fee"):
        considered += WEIGHTS["condominio"]
        if prop.condo_fee is None:
            attention.append("Valor de condomínio não informado")
        elif prop.condo_fee <= p["max_condo_fee"]:
            score += WEIGHTS["condominio"]
        else:
            diffs.append(f"Condomínio {_brl(prop.condo_fee)} acima do limite {_brl(p['max_condo_fee'])}")

    # Características
    wanted = set(p.get("features") or [])
    if wanted:
        considered += WEIGHTS["caracteristicas"]
        have = wanted & set(prop.features or [])
        score += WEIGHTS["caracteristicas"] * len(have) / len(wanted)
        if have:
            reasons.append("Possui: " + ", ".join(sorted(have)))
        missing = wanted - have
        if missing:
            diffs.append("Não possui (ou não informado): " + ", ".join(sorted(missing)))

    # Conservação
    if p.get("condition_pref"):
        considered += WEIGHTS["conservacao"]
        if p["condition_pref"] == "pronto_para_morar" and prop.condition in {"novo", "reformado", "bom"}:
            score += WEIGHTS["conservacao"]
        elif p["condition_pref"] == "aceita_reforma":
            score += WEIGHTS["conservacao"]
        else:
            diffs.append(f"Estado de conservação: {prop.condition}")
    if prop.condition == "precisa_reforma":
        attention.append("Imóvel precisa de reforma — considerar custo adicional")

    # Disponibilidade e status
    if prop.status != "disponivel":
        attention.append(f"Status atual: {prop.status}")
    if not prop.availability_confirmed_at or prop.availability_confirmed_at < utcnow() - timedelta(days=AVAILABILITY_MAX_AGE_DAYS):
        attention.append("Disponibilidade não confirmada nos últimos 30 dias — confirmar antes de apresentar")

    pct = round(100 * score / considered) if considered else 0
    # Restrições fortes: fora da região desejada ou >10% acima do orçamento nunca passa de 50%
    hard_miss = []
    if nbs and not any(r.startswith("Localizado em") for r in reasons) and \
            not any("mesma região" in d for d in diffs):
        hard_miss.append("localização")
    if budget and prop.price > budget * 1.10:
        hard_miss.append("orçamento")
    if hard_miss:
        pct = min(pct, 50)
    extra = []
    if prop.condo_fee is not None:
        extra.append(f"Condomínio {_brl(prop.condo_fee)}/mês")
    if prop.iptu_year is not None:
        extra.append(f"IPTU {_brl(prop.iptu_year)}/ano")
    extra.append("ITBI e registro em cartório (valores a confirmar)")

    if pct >= 75 and prop.status == "disponivel":
        nxt = "Apresentar ao cliente e sugerir visita"
    elif pct >= 55:
        nxt = "Apresentar destacando os pontos de atenção"
    else:
        nxt = "Não priorizar"
    if any("Disponibilidade" in a for a in attention) and pct >= 55:
        nxt = "Confirmar disponibilidade com o proprietário; depois " + nxt.lower()

    return {
        "property_id": prop.id, "code": prop.code, "title": prop.title, "neighborhood": prop.neighborhood,
        "compatibility": pct, "criteria_considered": round(considered),
        "hard_constraints_failed": hard_miss,
        "reasons": reasons, "attention": attention, "differences": diffs,
        "price": prop.price, "price_fmt": _brl(prop.price), "extra_costs": extra, "next_action": nxt,
        "is_fictitious": prop.is_fictitious,
    }


def best_matches(lead: Lead, properties: list[Property], limit: int = 5, min_pct: int = 50) -> list[dict]:
    res = [match(lead.preferences, p) for p in properties if p.status == "disponivel"]
    res = [r for r in res if r["compatibility"] >= min_pct and r["criteria_considered"] >= 30]
    res.sort(key=lambda r: (-r["compatibility"], r["price"]))
    return res[:limit]


def buyers_for_property(prop: Property, leads: list[Lead], min_pct: int = 70) -> list[dict]:
    out = []
    for lead in leads:
        if lead.lead_type not in ("comprador", "investidor") or lead.opted_out:
            continue
        if lead.stage in {"venda_concluida", "oportunidade_perdida"}:
            continue
        r = match(lead.preferences, prop)
        if r["compatibility"] >= min_pct and r["criteria_considered"] >= 30:
            out.append({"lead_id": lead.id, "lead_name": lead.name, "score": lead.score,
                        "stage": lead.stage, **r})
    out.sort(key=lambda r: (-r["compatibility"], -r["score"]))
    return out
