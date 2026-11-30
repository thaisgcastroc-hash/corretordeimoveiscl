"""Agente de Negociação: analisa objeções, sugere argumentos éticos e prepara rascunhos de proposta.

Nunca assume compromissos: qualquer proposta vinculante, desconto ou condição financeira vira uma
ação que exige aprovação explícita da corretora.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Lead, Property
from .base import propose
from .market import internal_stats

AGENT = "negociacao"

ARGUMENTS = {
    "preco_alto": ["Comparar R$/m² com imóveis semelhantes da carteira (dados reais do sistema)",
                   "Explicar o que está incluído (vagas, área, estado de conservação) e os custos evitados com reforma",
                   "Apresentar alternativas compatíveis dentro do orçamento, sem pressionar"],
    "condominio_alto": ["Detalhar o que a taxa cobre (portaria, lazer, manutenção)",
                        "Mostrar opções com condomínio menor na mesma região, se houver"],
    "localizacao": ["Mapear deslocamentos reais do cliente (trabalho/escola) antes de argumentar",
                    "Oferecer opções em bairros vizinhos com perfil semelhante"],
    "precisa_pensar": ["Perguntar qual ponto específico gera dúvida", "Combinar uma data para retomar, sem insistência"],
    "financiamento": ["Sugerir simulação com correspondente bancário/banco de preferência do cliente",
                      "Revisar faixa de imóveis compatível com o crédito aprovado"],
    "vender_antes": ["Oferecer avaliação/captação do imóvel atual do cliente (dupla oportunidade)",
                     "Explicar opções de permuta ou prazo maior, se o proprietário aceitar (validar com a corretora)"],
    "momento": ["Registrar a data indicada e mover para nutrição com lembrete",
                "Enviar apenas novidades relevantes com consentimento"],
    "concorrencia": ["Destacar diferenciais do atendimento sem depreciar concorrentes"],
}


def analyze(session: Session, lead: Lead, prop: Property, offer: float | None = None) -> dict:
    stats = internal_stats(session).get(prop.neighborhood, {})
    objections = lead.objections or []
    res = {
        "lead": lead.name, "property": prop.code, "asking_price": prop.price, "offer": offer,
        "objections": objections,
        "suggested_arguments": {o: ARGUMENTS.get(o, []) for o in objections},
        "market_reference": {
            "preco_m2_imovel": prop.price_per_m2,
            "preco_m2_medio_carteira_bairro": stats.get("preco_m2_medio_carteira"),
            "amostra": stats.get("amostra_preco_m2"),
            "fonte": stats.get("fonte"),
            "aviso": "Referência interna da carteira, não é avaliação de mercado nem laudo.",
        },
        "days_listed": None,
        "guardrails": ["Não prometer desconto, prazo ou condição sem aprovação da corretora",
                       "Não fazer projeções de valorização sem fonte",
                       "Informar ao cliente que a proposta só vale após aceite formal do proprietário"],
    }
    if offer:
        gap = (prop.price - offer) / prop.price * 100
        res["gap_pct"] = round(gap, 1)
        res["assessment"] = ("Oferta próxima do pedido" if gap <= 5 else
                             "Diferença moderada — negociação viável com contrapartidas" if gap <= 12 else
                             "Diferença alta — alinhar expectativas antes de levar ao proprietário")
    return res


def draft_proposal(session: Session, lead: Lead, prop: Property, offer: float, conditions: str,
                   run_id: str | None = None):
    """Gera rascunho de proposta como ação 'binding_proposal' — exige aprovação humana sempre."""
    analysis = analyze(session, lead, prop, offer)
    text = (f"Proposta de compra (RASCUNHO — não vinculante até aprovação da corretora e aceite formal)\n"
            f"Imóvel: {prop.code} — {prop.title}, {prop.neighborhood}\n"
            f"Proponente: {lead.name}\nValor ofertado: R$ {offer:,.0f}\nCondições: {conditions}\n"
            f"Validade sugerida: 5 dias úteis").replace(",", ".")
    return propose(session, agent=AGENT, action_type="binding_proposal", lead=lead, property_id=prop.id,
                   run_id=run_id, objective=f"Proposta de R$ {offer:,.0f} para {prop.code}".replace(",", "."),
                   idem=("proposal", offer, conditions), payload={"draft": text, "offer": offer, "conditions": conditions},
                   data_used={"analysis": analysis}, priority=90)
