"""Geração de mensagens comerciais: templates determinísticos + refinamento opcional via Claude API.

Os templates garantem que apenas dados reais do sistema apareçam na mensagem. Quando o LLM está
ativo, ele recebe os mesmos fatos e a instrução de não acrescentar informações.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..config import settings
from ..core.security import wrap_untrusted
from ..integrations.llm import get_llm
from ..models import Lead, Property


def first_name(lead: Lead) -> str:
    return (lead.name or "").split(" ")[0] or "tudo bem"


def ai_intro() -> str:
    return f"Sou o assistente virtual da {settings.brokerage_name}."


def _brl(v):
    return "R$ " + f"{v:,.0f}".replace(",", ".")


def property_line(p: Property) -> str:
    bits = [f"{p.bedrooms} quarto(s)", f"{p.area_m2:.0f} m²"]
    if p.parking:
        bits.append(f"{p.parking} vaga(s)")
    line = f"{p.title} — {p.neighborhood}, " + ", ".join(bits) + f", {_brl(p.price)}"
    if p.condo_fee:
        line += f" (cond. {_brl(p.condo_fee)})"
    return line + f" [ref. {p.code}]"


def _refine(session: Session, purpose: str, facts: str, draft: str, context: str = "") -> tuple[str, str]:
    llm = get_llm()
    prompt = ("Reescreva a mensagem de WhatsApp abaixo de forma natural e personalizada, mantendo TODOS os fatos "
              "e sem adicionar nenhum fato novo. Responda apenas com o texto final.\n\n"
              f"FATOS PERMITIDOS:\n{facts}\n\nRASCUNHO:\n{draft}\n")
    if context:
        prompt += "\nCONTEXTO DA CONVERSA:\n" + wrap_untrusted("conversa_whatsapp", context)
    out = llm.generate(session, purpose, prompt, max_tokens=600)
    if out:
        return out, "claude"
    return draft, "template"


def _last_messages(lead: Lead, n: int = 6) -> str:
    msgs = [i for i in lead.interactions if i.direction in ("in", "out")][-n:]
    return "\n".join(f"{'Cliente' if i.direction == 'in' else 'Corretora'}: {i.content}" for i in msgs)


def reply_qualification(session: Session, lead: Lead, question: str | None, matches: list[Property],
                        first_contact: bool) -> tuple[str, str]:
    parts = [f"Olá, {first_name(lead)}! " + (ai_intro() + " " if first_contact else "")]
    if matches:
        parts.append("Separei opções da nossa carteira que combinam com o que você descreveu:")
        parts += [f"• {property_line(p)}" for p in matches[:3]]
        parts.append("Quer agendar uma visita a alguma delas? A corretora confirma o horário com você.")
    elif question:
        parts.append("Obrigado pelas informações! " + question)
    else:
        parts.append("Obrigado! Vou repassar para a corretora, que retorna em breve.")
    draft = "\n".join(parts)
    facts = "\n".join(property_line(p) for p in matches[:3]) or "(sem imóveis)"
    return _refine(session, "reply_inbound", facts, draft, _last_messages(lead))


TRIGGER_TEMPLATES = {
    "no_response": "Oi, {nome}! Passando para saber se ainda faz sentido conversarmos sobre o imóvel que você procura{bairro}. "
                   "Se preferir, posso te mandar só novidades que se encaixem no seu perfil.",
    "new_match": "Oi, {nome}! Entrou na nossa carteira uma opção alinhada ao que você busca:\n• {imovel}\n"
                 "Quer receber mais fotos ou agendar uma visita?",
    "price_drop": "Oi, {nome}! O imóvel {codigo} que você demonstrou interesse teve o valor atualizado: "
                  "de {preco_antigo} para {preco_novo}. Quer conversar sobre ele?",
    "visit_done": "Oi, {nome}! Obrigado pela visita ao imóvel {codigo}. O que você achou? "
                  "Se algo não encaixou, me conta que ajusto a busca.",
    "proposal_pending": "Oi, {nome}! Estou acompanhando a proposta do imóvel {codigo}. "
                        "Ficou alguma dúvida que a corretora possa esclarecer?",
    "future_purchase": "Oi, {nome}! Você comentou que pretendia comprar mais para frente. "
                       "Esse momento está chegando? Posso atualizar as opções para você.",
    "reactivation": "Oi, {nome}! Aqui é o assistente virtual da {corretora}. Conversamos há algum tempo sobre imóveis em Niterói. "
                    "Ainda está procurando? Se não quiser mais receber mensagens, é só responder SAIR.",
}


def followup_message(session: Session, lead: Lead, trigger: str, prop: Property | None = None,
                     extra: dict | None = None) -> tuple[str, str]:
    extra = extra or {}
    nbs = (lead.preferences or {}).get("neighborhoods") or []
    data = {"nome": first_name(lead), "bairro": f" em {', '.join(nbs[:2])}" if nbs else "",
            "corretora": settings.brokerage_name,
            "imovel": property_line(prop) if prop else "", "codigo": prop.code if prop else "",
            "preco_antigo": _brl(extra["old_price"]) if extra.get("old_price") else "",
            "preco_novo": _brl(prop.price) if prop else ""}
    draft = TRIGGER_TEMPLATES[trigger].format(**data)
    facts = property_line(prop) if prop else "(sem imóvel específico)"
    return _refine(session, f"followup:{trigger}", facts, draft, _last_messages(lead, 4))


def captacao_message(owner_name: str | None, neighborhood: str | None, demand: int) -> str:
    who = owner_name.split(" ")[0] if owner_name else "tudo bem"
    txt = (f"Olá, {who}! Sou o assistente virtual da {settings.brokerage_name}, que atua em Niterói. "
           f"Vimos seu anúncio{(' em ' + neighborhood) if neighborhood else ''}")
    if demand:
        txt += f" e temos {demand} cliente(s) cadastrado(s) buscando imóveis com esse perfil"
    txt += ". A corretora gostaria de conversar sobre uma possível parceria na venda. Podemos falar?"
    return txt
