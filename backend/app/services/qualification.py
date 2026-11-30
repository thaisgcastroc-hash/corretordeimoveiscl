"""Extração progressiva de informações de qualificação a partir de mensagens em português.

Abordagem determinística (regex + vocabulário) para funcionar sem LLM e ser testável.
Quando a Claude API estiver disponível, o SDR pode complementar com extração por LLM,
mas a decisão final sobre campos usa sempre os valores validados aqui.
"""
from __future__ import annotations

import re
import unicodedata

from ..data.neighborhoods import NEIGHBORHOODS


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _money_to_float(num: str, unit: str | None) -> float | None:
    num = num.strip()
    if not num:
        return None
    unit = (unit or "").lower().strip()
    # "1.200.000" -> 1200000 ; "1,2" -> 1.2 ; "850" -> 850
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", num):
        val = float(num.replace(".", "").replace(",", "."))
    else:
        val = float(num.replace(",", "."))
    if unit in {"mi", "milhao", "milhoes", "milhão", "milhões", "m"}:
        val *= 1_000_000
    elif unit in {"mil", "k"}:
        val *= 1_000
    elif val < 10_000:  # "até 900" em contexto imobiliário => mil
        val *= 1_000 if val >= 100 else 1_000_000
    return val


_AMOUNT = r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)\s*(milh(?:ao|oes)|mi|mil|k)?\b"

OPT_OUT_PATTERNS = [
    # palavras-chave isoladas (mensagem inteira), para não confundir "quero sair do aluguel"
    r"^\W*(sair|pare|parar|stop|cancelar|descadastrar)\W*$",
    r"(sair|me tir[ae]|remov[ae]-?me) (da|dessa|desta) lista", r"nao quero mais (receber|mensage|contato)",
    r"não quero mais (receber|mensage|contato)", r"descadastr",
    r"nao me (mande|envie|contate)", r"não me (mande|envie|contate)", r"remova meu", r"\bstop\b",
    r"par[ea] de (me )?(mandar|enviar)", r"nao tenho (mais )?interesse", r"não tenho (mais )?interesse",
]

OBJECTION_PATTERNS = {
    "preco_alto": r"\b(caro|muito caro|acima do (meu )?orcamento|preco alto|valor alto)\b",
    "condominio_alto": r"condominio (alto|caro|salgado)",
    "localizacao": r"\b(longe|distante|localizacao ruim|transito)\b",
    "precisa_pensar": r"\b(vou pensar|preciso pensar|deixa eu ver|vou conversar)\b",
    "financiamento": r"(financiamento (negado|reprovado)|nao (fui )?aprovad|credito negado)",
    "vender_antes": r"(preciso vender|vender (o )?meu (imovel|apartamento|ape|casa) antes)",
    "momento": r"\b(nao e o momento|mais pra frente|ano que vem|depois das ferias)\b",
    "concorrencia": r"(outra imobiliaria|outro corretor|ja estou vendo com)",
}

FEATURE_WORDS = {
    "varanda": "varanda", "vista mar": "vista para o mar", "vista para o mar": "vista para o mar",
    "piscina": "piscina", "elevador": "elevador", "portaria 24": "portaria 24h", "academia": "academia",
    "pet": "aceita pet", "suite": "suíte", "quintal": "quintal", "churrasqueira": "churrasqueira",
    "andar alto": "andar alto", "sol da manha": "sol da manhã", "condominio fechado": "condomínio fechado",
    "perto da praia": "perto da praia", "metro": "", "lazer": "área de lazer",
}


def detect_opt_out(text: str) -> bool:
    t = _strip_accents(text.lower())
    return any(re.search(_strip_accents(p), t) for p in OPT_OUT_PATTERNS)


def extract(text: str) -> dict:
    """Extrai sinais de qualificação. Retorna apenas campos encontrados."""
    out: dict = {}
    raw = text or ""
    t = _strip_accents(raw.lower())

    # Orçamento
    m = re.search(r"(?:ate|teto|orcamento|no maximo|max(?:imo)?|budget|gastar|pagar|em torno de|cerca de|uns)\s*(?:de\s*)?(?:r\$\s*)?" + _AMOUNT, t)
    if m:
        v = _money_to_float(m.group(1), m.group(2))
        if v and 50_000 <= v <= 50_000_000:
            out["budget_max"] = v
    m = re.search(r"entre\s*(?:r\$\s*)?(\d+(?:[.,]\d+)?)\s*(mil|mi|milh\w+|k)?\s*e\s*(?:r\$\s*)?(\d+(?:[.,]\d+)?)\s*(mil|mi|milh\w+|k)?", t)
    if m:
        lo = _money_to_float(m.group(1), m.group(2) or m.group(4))
        hi = _money_to_float(m.group(3), m.group(4))
        if lo and hi and 50_000 <= lo <= hi <= 50_000_000:
            out["budget_min"], out["budget_max"] = lo, hi

    # Entrada
    m = re.search(r"(?:entrada|tenho|disponivel|guardado)\s*(?:de\s*)?(?:r\$\s*)?(\d+(?:[.,]\d+)?)\s*(mil|mi|milh\w+|k)\s*(?:de entrada|para entrada|pra entrada|guardad)", t) \
        or re.search(r"entrada\s*(?:de\s*)?(?:r\$\s*)?(\d+(?:[.,]\d+)?)\s*(mil|mi|milh\w+|k)?", t)
    if m:
        v = _money_to_float(m.group(1), m.group(2))
        if v and v >= 10_000:
            out["down_payment"] = v

    # Financiamento
    if re.search(r"\ba vista\b|\bsem financiamento\b|pagamento integral", t):
        out["financing"] = "a_vista"
    elif re.search(r"(credito|financiamento)\s+(ja\s+)?(pre[- ]?)?aprovad|carta de credito", t):
        out["financing"] = "pre_aprovado"
    elif re.search(r"financ|fgts|caixa|credito imobiliario", t):
        out["financing"] = "precisa_financiar"
    if "fgts" in t:
        out["uses_fgts"] = True

    # Finalidade
    if re.search(r"\binvest|\brenda\b|\balugar\b|airbnb|valoriza", t):
        out["purpose"] = "investimento"
    elif re.search(r"\bmorar\b|\bmoradia\b|minha familia|\bmudar\b|para nos|pra gente|casar", t):
        out["purpose"] = "moradia"

    # Quartos / vagas / área
    m = re.search(r"(\d)\s*(?:quartos?|qts?|dormitorios?)", t)
    if m:
        out["bedrooms"] = int(m.group(1))
    m = re.search(r"(\d)\s*vagas?", t)
    if m:
        out["parking"] = int(m.group(1))
    elif re.search(r"\b(uma|1) vaga\b", t):
        out["parking"] = 1
    m = re.search(r"(\d{2,4})\s*(?:m2|m²|metros)", t)
    if m:
        out["area_min"] = float(m.group(1))

    # Bairros
    found = []
    for name, info in NEIGHBORHOODS.items():
        for alias in [name] + info.get("aliases", []):
            a = _strip_accents(alias.lower())
            if a == "ro":
                continue
            if re.search(r"\b" + re.escape(a) + r"\b", t):
                found.append(name)
                break
    # "Jardim Icaraí" também casa "Icaraí": mantém ambos apenas se ambos aparecem separadamente
    if "Jardim Icaraí" in found and "Icaraí" in found and t.count("icarai") == 1:
        found.remove("Icaraí")
    if found:
        out["neighborhoods"] = found

    # Prazo
    m = re.search(r"(\d{1,2})\s*(meses|mes)", t)
    if m:
        out["timeline_months"] = int(m.group(1))
    elif re.search(r"\b(urgente|o quanto antes|imediato|ja|esse mes|este mes)\b", t) and re.search(r"compr|mud|precis", t):
        out["timeline_months"] = 1
    elif re.search(r"\b(esse ano|este ano|ate dezembro)\b", t):
        out["timeline_months"] = 6
    elif re.search(r"\b(ano que vem|proximo ano|sem pressa|mais pra frente)\b", t):
        out["timeline_months"] = 12

    # Decisores
    if re.search(r"\b(esposa|marido|esposo|minha mulher|meu noivo|minha noiva|socio|meus pais|familia decide)\b", t):
        out["other_decision_makers"] = True

    # Características
    feats = sorted({v for k, v in FEATURE_WORDS.items() if v and k in t})
    if feats:
        out["features"] = feats

    # Sinais de intenção / visita
    if re.search(r"\b(visitar|visita|conhecer o|ver o (apartamento|imovel|ape)|agendar|marcar)\b", t):
        out["wants_visit"] = True
    if re.search(r"\b(quero comprar|vou comprar|estou procurando|procuro|busco|interesse em comprar|quero fazer (uma )?proposta|proposta)\b", t):
        out["buy_intent"] = True
    if re.search(r"\b(proposta|oferta|contraproposta)\b", t):
        out["proposal_signal"] = True

    # Objeções
    objs = [k for k, p in OBJECTION_PATTERNS.items() if re.search(p, t)]
    if objs:
        out["objections"] = objs

    if detect_opt_out(raw):
        out["opt_out"] = True
    return out


QUAL_SLOTS = ["purpose", "budget_max", "neighborhoods", "bedrooms", "financing", "timeline_months", "parking"]


def merge_preferences(prefs: dict, extracted: dict) -> dict:
    p = dict(prefs or {})
    for k, v in extracted.items():
        if k in {"wants_visit", "buy_intent", "proposal_signal", "objections", "opt_out"}:
            continue
        if k in {"neighborhoods", "features"}:
            p[k] = sorted(set(p.get(k, [])) | set(v))
        else:
            p[k] = v
    return p


def missing_slots(prefs: dict) -> list[str]:
    return [s for s in QUAL_SLOTS if prefs.get(s) in (None, [], "")]


def is_qualified(prefs: dict) -> bool:
    core = ["budget_max", "neighborhoods", "bedrooms", "timeline_months", "financing"]
    return sum(1 for c in core if prefs.get(c) not in (None, [], "")) >= 4


# Perguntas contextualizadas (venda consultiva / SPIN adaptado): situação -> problema -> implicação -> necessidade
QUESTIONS = {
    "purpose": "Para eu te indicar as melhores opções: o imóvel seria para morar ou para investimento?",
    "neighborhoods": "Tem alguma região de Niterói que faz mais sentido para a sua rotina — trabalho, escola, praia?",
    "bedrooms": "Quantos quartos atenderiam bem a sua família hoje e nos próximos anos?",
    "budget_max": "Para não te mostrar nada fora da realidade: qual faixa de investimento você considera confortável?",
    "financing": "Você pretende usar financiamento ou FGTS, ou a compra seria à vista?",
    "timeline_months": "Existe algum prazo que está guiando a mudança, como fim de contrato de aluguel ou início do ano letivo?",
    "parking": "Quantas vagas de garagem você precisa?",
}


def next_question(prefs: dict, asked_recently: set[str] | None = None) -> tuple[str | None, str | None]:
    asked_recently = asked_recently or set()
    for slot in missing_slots(prefs):
        if slot not in asked_recently:
            q = QUESTIONS[slot]
            # contextualiza com o que já sabemos
            if slot == "budget_max" and prefs.get("neighborhoods"):
                q = f"Em {', '.join(prefs['neighborhoods'][:2])} há opções em faixas bem diferentes. " + q
            if slot == "bedrooms" and prefs.get("purpose") == "investimento":
                q = "Para investimento, imóveis menores costumam ter mais procura para locação. Quantos quartos você imagina?"
            return slot, q
    return None, None
