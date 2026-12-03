"""Importação de imóveis por planilha (CSV do Excel/Google Sheets)."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import routes
from app.api.routes import api, parse_money, public
from app.config import settings
from app.core import auth
from app.db import get_session
from app.models import Action, Property, User

from .conftest import make_lead, make_property


@pytest.fixture
def client(session, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "secret_key", "k")
    auth._attempts.clear()
    for email, role in [("cor@x.test", "corretora"), ("ass@x.test", "assistente")]:
        session.add(User(email=email, name=role, role=role, password_hash=auth.hash_password("senha-muito-boa")))
    session.commit()
    app = FastAPI()
    app.include_router(public)
    app.include_router(api)
    app.dependency_overrides[get_session] = lambda: session
    c = TestClient(app)
    c.post("/api/auth/login", json={"email": "cor@x.test", "password": "senha-muito-boa"})
    return c


@pytest.mark.parametrize("raw,val", [("850000", 850000), ("R$ 850.000,00", 850000), ("850 mil", 850000),
                                     ("1,2 milhão", 1_200_000), ("1.250.000", 1_250_000), ("1200,50", 1200.5),
                                     ("", None), ("a combinar", None)])
def test_parse_money(raw, val):
    assert parse_money(raw) == val


CSV = ("Código;Título;Bairro;Tipo;Quartos;Vagas;Área (m²);Preço;Condomínio;Características\n"
       "AP-101;Apto vista mar;icarai;Apto;3;1;95 m²;R$ 850.000,00;1.200;varanda, elevador\n"
       ";Casa;Itaipu;casa;4;2;220;1,2 milhão;;piscina/quintal\n"
       "AP-102;Sem preço;Ingá;apartamento;2;1;70;;;\n"
       "\n")


def test_import_properties(client, session):
    make_lead(session, preferences={"neighborhoods": ["Icaraí"], "budget_max": 900_000, "bedrooms": 3},
              stage="qualificado")
    r = client.post("/api/properties/import", json={"csv": CSV, "publish_all": True}).json()
    assert r["created"] == 2 and r["errors"] == [{"linha": 4, "erro": "preço ou bairro inválido"}]
    ap = session.query(Property).filter_by(code="AP-101").one()
    assert (ap.neighborhood, ap.property_type, ap.bedrooms, ap.area_m2, ap.price, ap.condo_fee) == \
        ("Icaraí", "apartamento", 3, 95, 850000, 1200)
    assert ap.features == ["varanda", "elevador"] and ap.published is True
    casa = session.query(Property).filter(Property.code != "AP-101").one()
    assert casa.code.startswith("IMV-") and casa.price == 1_200_000 and casa.features == ["piscina", "quintal"]
    assert r["buyers_messages"] == 1 and session.query(Action).filter_by(action_type="notify_new_match").count() == 1
    # reimportar não duplica
    r2 = client.post("/api/properties/import", json={"csv": CSV}).json()
    assert r2["duplicates"] == 1 and session.query(Property).filter_by(code="AP-101").count() == 1


def test_import_requires_columns_and_operator(client, session):
    assert client.post("/api/properties/import", json={"csv": "nome;quartos\nx;2\n"}).status_code == 400
    client.cookies.clear()
    client.post("/api/auth/login", json={"email": "ass@x.test", "password": "senha-muito-boa"})
    assert client.post("/api/properties/import", json={"csv": CSV}).status_code == 403
    assert routes and make_property
