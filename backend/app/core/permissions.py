"""Catálogo de ações e matriz de permissões por modo operacional.

Modo 1 — Observador: analisa e recomenda; nenhuma ação externa é executada.
Modo 2 — Copiloto (padrão): toda ação externa vai para aprovação humana.
Modo 3 — Semiautônomo: executa ações externas listadas em `auto_allowed`; demais exigem aprovação.
Modo 4 — Autonomia supervisionada: executa ações externas de rotina; as críticas sempre exigem aprovação.

Ações críticas (ALWAYS_APPROVAL) exigem aprovação humana em QUALQUER modo.
"""
from __future__ import annotations

from dataclasses import dataclass

# Ações que nunca são executadas sem aprovação explícita da corretora
ALWAYS_APPROVAL = {
    "prospecting_first_contact": "Primeiro contato de prospecção ativa",
    "campaign": "Campanha de mensagens",
    "price_change": "Alteração de preço",
    "discount": "Concessão de desconto",
    "financial_commitment": "Compromisso financeiro",
    "binding_proposal": "Proposta vinculante",
    "publish_listing": "Publicação de anúncio",
    "sign_contract": "Assinatura de contrato",
    "delete_data": "Exclusão de dados",
    "captacao_contact": "Abordagem de captação a proprietário",
}

# Ações externas de rotina (contato com cliente já relacionado, agenda, CRM)
EXTERNAL_ROUTINE = {
    "reply_inbound": "Responder mensagem recebida",
    "send_followup": "Enviar follow-up",
    "notify_new_match": "Avisar cliente sobre imóvel compatível",
    "reactivation_message": "Mensagem individual de reativação",
    "schedule_visit": "Agendar visita",
    "crm_sync": "Sincronizar com CRM externo",
    "handoff_to_broker": "Transferir atendimento para a corretora",
    "instagram_private_reply": "Direct automático para quem comentou a palavra-chave",
}

# Ações internas (alteram apenas o estado do sistema; reversíveis e auditadas)
INTERNAL = {
    "update_score": "Atualizar lead score",
    "update_stage": "Atualizar etapa do pipeline",
    "create_reminder": "Criar lembrete interno",
    "record_recommendation": "Registrar recomendação",
}

ALL_ACTIONS = {**ALWAYS_APPROVAL, **EXTERNAL_ROUTINE, **INTERNAL}


@dataclass
class PermissionDecision:
    decision: str  # execute | needs_approval | record_only | blocked
    permission: str
    reason: str


def evaluate(action_type: str, mode: int, auto_allowed: list[str], approved: bool = False) -> PermissionDecision:
    if action_type not in ALL_ACTIONS:
        return PermissionDecision("blocked", "desconhecida", f"Tipo de ação desconhecido: {action_type}")

    if action_type in INTERNAL:
        return PermissionDecision("execute", "nenhuma", "Ação interna auditável")

    if action_type in ALWAYS_APPROVAL:
        if approved:
            return PermissionDecision("execute", "aprovacao_humana", "Aprovada pela corretora")
        if mode == 1:
            return PermissionDecision("record_only", "aprovacao_humana",
                                      "Modo Observador: apenas recomendação; ação crítica exige aprovação")
        return PermissionDecision("needs_approval", "aprovacao_humana",
                                  f"{ALWAYS_APPROVAL[action_type]} exige aprovação humana em qualquer modo")

    # Ação externa de rotina
    if approved:
        return PermissionDecision("execute", "aprovacao_humana", "Aprovada pela corretora")
    if mode == 1:
        return PermissionDecision("record_only", "modo_observador", "Modo Observador não executa ações externas")
    if mode == 2:
        return PermissionDecision("needs_approval", "aprovacao_humana", "Modo Copiloto: ação externa requer aprovação")
    if mode == 3:
        if action_type in auto_allowed:
            return PermissionDecision("execute", "regra_pre_autorizada",
                                      "Modo Semiautônomo: tipo de ação pré-autorizado")
        return PermissionDecision("needs_approval", "aprovacao_humana",
                                  "Modo Semiautônomo: tipo de ação não pré-autorizado")
    if mode == 4:
        return PermissionDecision("execute", "autonomia_supervisionada", "Modo 4: rotina autorizada com auditoria")
    return PermissionDecision("blocked", "invalida", f"Modo inválido: {mode}")
