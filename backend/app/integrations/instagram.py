"""Instagram — API oficial da Meta ("Instagram API with Instagram Login", sem página do Facebook).

Usos permitidos pela Meta e implementados aqui:
- Resposta privada (direct) a quem COMENTOU uma palavra-chave num post: 1 mensagem por comentário,
  até 7 dias depois do comentário  →  POST /{IG_ID}/messages {"recipient":{"comment_id":...}}
- Resposta a quem mandou DIRECT, dentro da janela de 24 h  →  POST /{IG_ID}/messages {"recipient":{"id":IGSID}}
Nada de mensagem "fria": a conta só fala com quem a procurou (regra da Meta e da LGPD).

Docs: developers.facebook.com/documentation/instagram-platform (private-replies, messaging-api, webhooks).
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import unicodedata
from datetime import timedelta

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..db import utcnow

log = logging.getLogger("imob.instagram")
HOST = "https://graph.instagram.com"


class InstagramError(Exception):
    pass


def get_token(session: Session) -> str:
    from ..core import state
    return state.get(session, "instagram").get("token") or settings.ig_access_token


def configured() -> bool:
    return bool(settings.ig_access_token and settings.ig_account_id)


class InstagramClient:
    def __init__(self, token: str, account_id: str, transport: httpx.BaseTransport | None = None):
        self.account_id = account_id
        self.base = f"{HOST}/{settings.ig_api_version}"
        self.http = httpx.Client(timeout=20, transport=transport,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})

    def _post_message(self, recipient: dict, text: str) -> str:
        text = text[:950]  # limite da Meta: 1000 bytes; margem para acentos
        while len(text.encode()) > 1000:
            text = text[:-10]
        r = self.http.post(f"{self.base}/{self.account_id}/messages", json={"recipient": recipient, "message": {"text": text}})
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", {}).get("message", "")
            except Exception:
                msg = r.text[:200]
            raise InstagramError(f"Instagram {r.status_code}: {msg}")
        return r.json().get("message_id", "")

    def private_reply(self, comment_id: str, text: str) -> str:
        return self._post_message({"comment_id": comment_id}, text)

    def send_dm(self, igsid: str, text: str) -> str:
        return self._post_message({"id": igsid}, text)

    def me(self) -> dict:
        r = self.http.get(f"{self.base}/me", params={"fields": "user_id,username"})
        if r.status_code >= 400:
            raise InstagramError(f"Instagram {r.status_code}")
        return r.json()


_client_override: InstagramClient | None = None


def get_client(session: Session) -> InstagramClient | None:
    if _client_override is not None:
        return _client_override
    if not configured():
        return None
    return InstagramClient(get_token(session), settings.ig_account_id)


def set_client(c: InstagramClient | None) -> None:
    global _client_override
    _client_override = c


def refresh_token_if_needed(session: Session, transport: httpx.BaseTransport | None = None) -> str | None:
    """Tokens de longa duração valem 60 dias; renova a cada ~20 dias (precisa ter 24 h ou mais)."""
    from ..core import state
    if not configured():
        return None
    st = state.get(session, "instagram")
    last = st.get("refreshed_at")
    from datetime import datetime
    if last and datetime.fromisoformat(last) > utcnow() - timedelta(days=20):
        return None
    try:
        with httpx.Client(timeout=20, transport=transport) as h:
            r = h.get(f"{HOST}/refresh_access_token",
                      params={"grant_type": "ig_refresh_token", "access_token": get_token(session)})
        if r.status_code >= 400:
            st["refresh_error"] = f"HTTP {r.status_code}"
            state.put(session, "instagram", st)
            return None
        st.update({"token": r.json()["access_token"], "refreshed_at": utcnow().isoformat(timespec="seconds"),
                   "refresh_error": None})
        state.put(session, "instagram", st)
        return "refreshed"
    except Exception as e:  # nunca derruba o ciclo
        log.warning("Falha ao renovar token do Instagram: %s", e)
        return None


def verify_signature(body: bytes, header: str | None) -> bool:
    if not settings.ig_app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(settings.ig_app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def match_rule(text: str, rules: list[dict]) -> dict | None:
    """Primeira regra cuja palavra-chave aparece como palavra inteira no comentário."""
    t = _norm(text)
    for r in rules:
        kw = _norm(r.get("keyword", "")).strip()
        if kw and re.search(r"(?<![\w])" + re.escape(kw) + r"(?![\w])", t):
            return r
    return None
