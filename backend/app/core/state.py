"""Estado operacional persistente (modo de permissão, kill switch, limites)."""
from __future__ import annotations

from copy import deepcopy

from sqlalchemy.orm import Session

from ..models import Setting

DEFAULTS: dict = {
    "mode": {"value": 2},  # 1 Observador | 2 Copiloto (padrão) | 3 Semiautônomo | 4 Autonomia supervisionada
    "kill_switch": {"active": False, "reason": None},
    # Ações que, no Modo 3, podem ser executadas sem aprovação individual (regras previamente autorizadas)
    "auto_allowed": {"types": ["reply_inbound", "send_followup", "notify_new_match"]},
    "contact_window": {"weekdays": [0, 1, 2, 3, 4, 5], "start_hour": 9, "end_hour": 20},
    "frequency": {"max_outbound_per_7d": 3, "min_hours_between": 24, "max_unanswered_followups": 3},
    "limits": {"max_actions_per_cycle": 40, "max_executions_per_cycle": 20},
    "c2s_sync": {"last_updated": None, "last_run": None, "last_result": None},
    "instagram": {"token": None, "refreshed_at": None, "refresh_error": None},
    # Regras "comente PALAVRA e receba no direct" (configuradas pela corretora = aprovação do texto)
    "ig_rules": {"enabled": True, "auto_reply_dm": False, "rules": [
        {"keyword": "QUERO", "property_code": None,
         "message": "Oi, {nome}! Obrigada pelo interesse 😊 Aqui estão fotos, valores e detalhes: {link}\n"
                    "Se quiser, me mande seu WhatsApp por aqui que a corretora fala com você."}]},
}


def get(session: Session, key: str) -> dict:
    row = session.get(Setting, key)
    if row is None:
        return deepcopy(DEFAULTS[key])
    merged = deepcopy(DEFAULTS.get(key, {}))
    merged.update(row.value or {})
    return merged


def put(session: Session, key: str, value: dict) -> dict:
    row = session.get(Setting, key)
    if row is None:
        row = Setting(key=key, value=value)
        session.add(row)
    else:
        row.value = value
    session.flush()
    return value


def mode(session: Session) -> int:
    return int(get(session, "mode")["value"])


def kill_switch_active(session: Session) -> bool:
    return bool(get(session, "kill_switch")["active"])
