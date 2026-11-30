from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from ..models import AuditLog

log = logging.getLogger("imob.audit")


def audit(session: Session, actor: str, event: str, entity: str | None = None,
          entity_id: str | None = None, **details) -> None:
    session.add(AuditLog(actor=actor, event=event, entity=entity, entity_id=entity_id, details=details))
    # log estruturado (JSON) — nunca inclui conteúdo de mensagens completo nem contatos
    log.debug(json.dumps({"actor": actor, "event": event, "entity": entity, "entity_id": entity_id,
                         "keys": sorted(details.keys())}, ensure_ascii=False))
