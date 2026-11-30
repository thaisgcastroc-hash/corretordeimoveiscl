"""Autenticação: senhas com scrypt (biblioteca padrão), sessão em cookie HttpOnly assinado (HMAC-SHA256).

Sem dependências extras. Papéis:
- admin: tudo, inclusive usuários, modo operacional e interrupção emergencial
- corretora: opera o sistema e aprova ações
- assistente: consulta e registra informações; não aprova ações nem altera configurações
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_session, utcnow
from ..models import User

log = logging.getLogger("imob.auth")
COOKIE = "imob_session"
_ephemeral_key = secrets.token_hex(32)


def _key() -> bytes:
    if not settings.secret_key:
        return _ephemeral_key.encode()  # sessões caem a cada reinício: defina SECRET_KEY em produção
    return settings.secret_key.encode()


# ------------------------------------------------------------------ senhas
def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, s, h = stored.split("$")
        dk = hashlib.scrypt(pw.encode(), salt=base64.b64decode(s), n=2 ** 14, r=8, p=1, dklen=32)
        return hmac.compare_digest(dk, base64.b64decode(h))
    except Exception:
        return False


def validate_password_strength(pw: str) -> str | None:
    if len(pw) < 10:
        return "A senha deve ter pelo menos 10 caracteres"
    return None


# ------------------------------------------------------------------ tokens
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(user: User) -> str:
    body = _b64(json.dumps({"uid": user.id, "v": user.token_version,
                            "exp": int(time.time()) + settings.session_hours * 3600}).encode())
    sig = _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def parse_token(token: str) -> dict | None:
    try:
        body, sig = token.split(".")
        expected = _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(_unb64(body))
        if data["exp"] < time.time():
            return None
        return data
    except Exception:
        return None


# ------------------------------------------------------------------ limitador de tentativas de login
_attempts: dict[str, deque] = defaultdict(deque)
MAX_ATTEMPTS, WINDOW_S = 8, 15 * 60


def login_allowed(key: str) -> bool:
    q = _attempts[key]
    now = time.time()
    while q and q[0] < now - WINDOW_S:
        q.popleft()
    return len(q) < MAX_ATTEMPTS


def register_failure(key: str) -> None:
    _attempts[key].append(time.time())


def reset_failures(key: str) -> None:
    _attempts.pop(key, None)


# ------------------------------------------------------------------ dependências FastAPI
def current_user(request: Request, session: Session = Depends(get_session)) -> User:
    token = request.cookies.get(COOKIE)
    auth = request.headers.get("Authorization", "")
    if not token and auth.startswith("Bearer "):
        token = auth[7:]
    data = parse_token(token) if token else None
    if not data:
        raise HTTPException(401, "Não autenticado")
    user = session.get(User, data["uid"])
    if not user or not user.active or user.token_version != data.get("v"):
        raise HTTPException(401, "Sessão inválida")
    return user


def require_role(*roles: str):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Seu perfil não tem permissão para esta operação")
        return user
    return dep


can_operate = require_role("admin", "corretora")
admin_only = require_role("admin")


def bootstrap_admin(session: Session) -> str | None:
    """Cria o primeiro administrador a partir de ADMIN_EMAIL/ADMIN_PASSWORD, se ainda não há usuários."""
    if session.scalar(select(func.count()).select_from(User)):
        return None
    if not (settings.admin_email and settings.admin_password):
        log.warning("Nenhum usuário cadastrado: defina ADMIN_EMAIL e ADMIN_PASSWORD para criar o administrador")
        return None
    err = validate_password_strength(settings.admin_password)
    if err:
        log.error("ADMIN_PASSWORD fraca: %s", err)
        return None
    u = User(email=settings.admin_email.strip().lower(), name="Administrador", role="admin",
             password_hash=hash_password(settings.admin_password))
    session.add(u)
    session.flush()
    log.info("Administrador inicial criado")
    return u.id


def touch_login(user: User) -> None:
    user.last_login_at = utcnow()
