"""Autenticação, sessões e perfis de acesso (o sistema é hospedado na internet)."""
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import api, public
from app.config import normalize_db_url, settings
from app.core import auth
from app.db import get_session
from app.models import User


@pytest.fixture
def client(session, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "secret_key", "chave-de-teste")
    auth._attempts.clear()
    for email, role in [("adm@x.test", "admin"), ("cor@x.test", "corretora"), ("ass@x.test", "assistente")]:
        session.add(User(email=email, name=role, role=role, password_hash=auth.hash_password("senha-muito-boa")))
    session.commit()
    app = FastAPI()
    app.include_router(public)
    app.include_router(api)
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": "senha-muito-boa"})
    assert r.status_code == 200, r.text
    return r


def test_password_hashing():
    h = auth.hash_password("abc12345678")
    assert h != "abc12345678" and auth.verify_password("abc12345678", h)
    assert not auth.verify_password("outra", h) and not auth.verify_password("x", "lixo")


def test_token_tamper_and_expiry(monkeypatch):
    monkeypatch.setattr(settings, "secret_key", "k1")
    u = User(id="u1", email="a", name="a", password_hash="x", token_version=0)
    t = auth.make_token(u)
    assert auth.parse_token(t)["uid"] == "u1"
    body, sig = t.split(".")
    assert auth.parse_token(body + "x." + sig) is None
    monkeypatch.setattr(settings, "secret_key", "outra-chave")
    assert auth.parse_token(t) is None
    monkeypatch.setattr(settings, "secret_key", "k1")
    monkeypatch.setattr(settings, "session_hours", -1)
    assert auth.parse_token(auth.make_token(u)) is None


def test_everything_requires_login(client):
    for path in ["/api/leads", "/api/dashboard", "/api/actions", "/api/status", "/api/audit", "/api/properties"]:
        assert client.get(path).status_code == 401, path
    assert client.get("/api/health").json() == {"ok": True}  # público, sem dados


def test_login_cookie_is_httponly(client):
    r = login(client, "cor@x.test")
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=lax" in sc
    assert client.get("/api/auth/me").json()["role"] == "corretora"


def test_roles(client):
    login(client, "ass@x.test")
    assert client.get("/api/leads").status_code == 200
    assert client.post("/api/agent/cycle").status_code == 403
    assert client.post("/api/settings/mode", json={"mode": 4}).status_code == 403
    client.cookies.clear()
    login(client, "cor@x.test")
    assert client.post("/api/agent/cycle").status_code == 200
    assert client.post("/api/settings/mode", json={"mode": 4}).status_code == 403
    assert client.post("/api/settings/kill-switch", json={"active": True}).status_code == 403
    assert client.get("/api/users").status_code == 403
    client.cookies.clear()
    login(client, "adm@x.test")
    assert client.post("/api/settings/mode", json={"mode": 3}).status_code == 200


def test_rate_limit_login(client):
    for _ in range(auth.MAX_ATTEMPTS):
        assert client.post("/api/auth/login", json={"email": "cor@x.test", "password": "errada"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": "cor@x.test", "password": "senha-muito-boa"})
    assert r.status_code == 429


def test_user_management_and_deactivation(client, session):
    login(client, "adm@x.test")
    assert client.post("/api/users", json={"email": "n@x.test", "name": "N", "password": "curta"}).status_code == 400
    u = client.post("/api/users", json={"email": "N@x.test", "name": "N", "password": "senha-boa-123",
                                        "role": "assistente"}).json()
    assert u["email"] == "n@x.test"
    other = TestClient(client.app)
    assert other.post("/api/auth/login", json={"email": "n@x.test", "password": "senha-boa-123"}).status_code == 200
    assert other.get("/api/leads").status_code == 200
    assert client.post(f"/api/users/{u['id']}/deactivate").status_code == 200
    assert other.get("/api/leads").status_code == 401  # sessão existente derrubada


def test_admin_resets_password(client, session):
    login(client, "adm@x.test")
    cor = session.query(User).filter_by(email="cor@x.test").one()
    other = TestClient(client.app)
    login(other, "cor@x.test")
    assert client.post(f"/api/users/{cor.id}/password", json={"new_password": "provisoria-123"}).status_code == 200
    assert other.get("/api/auth/me").status_code == 401
    assert other.post("/api/auth/login", json={"email": "cor@x.test", "password": "provisoria-123"}).status_code == 200
    other.cookies.clear()
    login(other, "ass@x.test")
    assert other.post(f"/api/users/{cor.id}/password", json={"new_password": "senha-qualquer-1"}).status_code == 403


def test_password_change_invalidates_other_sessions(client):
    login(client, "cor@x.test")
    other = TestClient(client.app)
    login(other, "cor@x.test")
    r = client.post("/api/auth/password", json={"current_password": "senha-muito-boa", "new_password": "nova-senha-123"})
    assert r.status_code == 200
    assert client.get("/api/auth/me").status_code == 200  # a sessão atual recebe novo cookie
    assert other.get("/api/auth/me").status_code == 401


def test_bootstrap_admin(session, monkeypatch):
    monkeypatch.setattr(settings, "admin_email", "Dono@X.test")
    monkeypatch.setattr(settings, "admin_password", "curta")
    assert auth.bootstrap_admin(session) is None  # senha fraca recusada
    monkeypatch.setattr(settings, "admin_password", "senha-forte-123")
    assert auth.bootstrap_admin(session)
    assert session.query(User).one().email == "dono@x.test"
    assert auth.bootstrap_admin(session) is None  # só uma vez


def test_cron_endpoint_requires_secret(client, session, monkeypatch):
    from app.models import AgentRun
    monkeypatch.setattr(settings, "cron_secret", "")
    assert client.post("/api/cron/cycle").status_code == 503
    monkeypatch.setattr(settings, "cron_secret", "s3gredo")
    assert client.post("/api/cron/cycle").status_code == 401
    assert client.post("/api/cron/cycle", headers={"X-Cron-Secret": "errado"}).status_code == 401
    r = client.post("/api/cron/cycle", headers={"X-Cron-Secret": "s3gredo"})
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert session.query(AgentRun).one().trigger == "agendador_externo"


def test_db_url_normalization():
    assert normalize_db_url("postgres://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_db_url("postgresql://u@h/db") == "postgresql+psycopg://u@h/db"
    assert normalize_db_url("sqlite:///./x.db") == "sqlite:///./x.db"
    assert time  # noqa
