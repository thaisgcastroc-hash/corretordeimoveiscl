"""Captação de oportunidades: formulários públicos, vitrine, importação, envio manual pelo WhatsApp, migração."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.agents import executor, hunter
from app.agents.base import propose
from app.api import routes
from app.api.routes import api, public
from app.config import settings
from app.core import auth, state
from app.db import get_session
from app.integrations.channels import Integrations, ManualWhatsApp, MockCalendar, MockCRM, set_integrations
from app.models import Action, Interaction, Lead, Opportunity, OutboundMessage, Property, User

from .conftest import ago, make_lead, make_property


@pytest.fixture
def client(session, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "secret_key", "k")
    routes._public_hits.clear()
    auth._attempts.clear()
    for email, role in [("cor@x.test", "corretora"), ("ass@x.test", "assistente")]:
        session.add(User(email=email, name=role, role=role, password_hash=auth.hash_password("senha-muito-boa")))
    session.commit()
    app = FastAPI()
    app.include_router(public)
    app.include_router(api)
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


def login(c, email="cor@x.test"):
    assert c.post("/api/auth/login", json={"email": email, "password": "senha-muito-boa"}).status_code == 200


LEAD = {"name": "Maria Cliente", "phone": "(21) 98888-1111", "consent": True,
        "interest": "Procuro 3 quartos em Icaraí até 900 mil, financiamento aprovado, mudar em 3 meses"}


# ---------------------------------------------------------------- formulário público
def test_public_form_creates_qualified_lead_with_origin(client, session):
    make_property(session, price=850_000)
    r = client.post("/api/public/lead", json={**LEAD, "origin": "instagram"})
    assert r.status_code == 200
    lead = session.query(Lead).one()
    assert lead.source == "formulario_site:instagram" and lead.consent and "Formulário público" in lead.consent_source
    assert lead.preferences["bedrooms"] == 3 and lead.stage == "qualificado"
    reply = session.query(Action).filter_by(lead_id=lead.id, action_type="reply_inbound").one()
    assert reply.status == "pending_approval"


def test_public_form_requires_consent_and_blocks_bots(client, session):
    assert client.post("/api/public/lead", json={**LEAD, "consent": False}).status_code == 400
    assert client.post("/api/public/lead", json={**LEAD, "website": "spam.com"}).status_code == 200
    assert session.query(Lead).count() == 0


def test_public_form_rate_limit(client):
    for i in range(5):
        assert client.post("/api/public/lead", json={**LEAD, "phone": f"2198888{i:04d}"}).status_code == 200
    assert client.post("/api/public/lead", json={**LEAD, "phone": "21988889999"}).status_code == 429


def test_property_interest_and_referral(client, session):
    p = make_property(session, code="IMV-001", published=True)
    hidden = make_property(session, code="IMV-002", published=False)
    client.post("/api/public/lead", json={**LEAD, "interest": "", "property_code": "imv-001", "origin": "vitrine"})
    lead = session.query(Lead).one()
    assert lead.interested_property_ids == [p.id]
    assert "IMV-001" in session.query(Interaction).filter_by(lead_id=lead.id, direction="in").one().content
    client.post("/api/public/lead", json={**LEAD, "phone": "21977776666", "property_code": "IMV-002",
                                          "referrer": "João Antigo", "origin": "indicacao"})
    ref = session.query(Lead).filter(Lead.phone.like("%977776666")).one()
    assert hidden.id not in (ref.interested_property_ids or [])  # imóvel não publicado é ignorado
    assert ref.source.startswith("indicacao")
    assert session.query(Interaction).filter_by(lead_id=ref.id, direction="note").one().content == "Indicado por: João Antigo"


def test_existing_lead_gives_consent_via_form(client, session):
    make_lead(session, phone="5521988881111", consent=False)
    client.post("/api/public/lead", json=LEAD)
    lead = session.query(Lead).one()
    assert lead.consent is True


# ---------------------------------------------------------------- proprietário (captação)
def test_seller_form_creates_opportunity_with_demand(client, session):
    for i in range(3):
        make_lead(session, preferences={"neighborhoods": ["Icaraí"], "budget_max": 1_000_000, "bedrooms": 3})
    r = client.post("/api/public/seller", json={"name": "Dono", "phone": "21966665555", "neighborhood": "Icaraí",
                                                "bedrooms": 3, "parking": 1, "area_m2": 100, "price": 900000,
                                                "consent": True})
    assert r.status_code == 200
    seller = session.query(Lead).filter_by(lead_type="vendedor").one()
    opp = session.query(Opportunity).one()
    assert opp.lead_id == seller.id and opp.kind == "captacao"
    assert "3 comprador(es)" in seller.next_action
    login(client)
    t = client.get("/api/today").json()
    assert t["sellers"][0]["compatible_buyers"] == 3
    assert all(x["id"] != seller.id for x in t["new_leads"])  # proprietário não aparece como comprador
    assert any(d["lead_id"] == seller.id for d in t["due"])


# ---------------------------------------------------------------- vitrine
def test_showcase_shows_only_published_available_without_private_data(client, session):
    make_property(session, code="A-1", published=True, commission_pct=6)
    make_property(session, code="A-2", published=False)
    make_property(session, code="A-3", published=True, status="vendido")
    items = client.get("/api/public/properties").json()
    assert [i["code"] for i in items] == ["A-1"]
    assert "commission_pct" not in items[0] and "id" not in items[0]
    assert client.get("/api/public/properties/A-2").status_code == 404


def test_publish_and_notify_buyers(client, session):
    login(client)
    p = make_property(session, code="B-1")
    make_lead(session, preferences={"neighborhoods": ["Icaraí"], "budget_max": 1_000_000, "bedrooms": 3},
              stage="qualificado", last_inbound_at=ago(days=1))
    assert client.post(f"/api/properties/{p.id}/publish", json={"published": True}).json()["published"] is True
    r = client.post(f"/api/properties/{p.id}/notify-buyers").json()
    assert r["created"] == 1
    assert client.post(f"/api/properties/{p.id}/notify-buyers").json()["created"] == 0  # sem duplicar


def test_create_property_auto_code_triggers_matching(client, session):
    login(client)
    make_lead(session, preferences={"neighborhoods": ["Santa Rosa"], "budget_max": 600_000, "bedrooms": 2},
              stage="qualificado")
    r = client.post("/api/properties", json={"title": "Apto 2q", "neighborhood": "Santa Rosa", "bedrooms": 2,
                                             "parking": 1, "area_m2": 70, "price": 550000}).json()
    assert r["property"]["code"].startswith("IMV-") and r["buyer_scan"]["actions_proposed"] == 1


# ---------------------------------------------------------------- importação
CSV = "Nome;Telefone;E-mail;Consentimento;Observações\nAna;(21) 97777-0001;ana@x.test;sim;quer 2 quartos\n" \
      "Beto;21977770002;;não;\nSem contato;;;;\nAna de novo;21977770001;;;\n"


def test_import_csv(client, session):
    login(client)
    r = client.post("/api/leads/import", json={"csv": CSV, "source": "base_propria"}).json()
    assert r == {"created": 2, "duplicates": 1, "rejected": 1}
    ana = session.query(Lead).filter_by(name="Ana").one()
    assert ana.consent and not session.query(Lead).filter_by(name="Beto").one().consent
    assert session.query(Action).count() == 0  # importar não dispara mensagens
    assert session.query(Interaction).filter_by(lead_id=ana.id, direction="note").one().content == "quer 2 quartos"
    assert client.post("/api/leads/import", json={"csv": "x;y\n1;2\n"}).status_code == 400


def test_assistant_cannot_import_or_see_phone(client, session):
    login(client, "ass@x.test")
    assert client.post("/api/leads/import", json={"csv": CSV}).status_code == 403
    lead = make_lead(session, last_inbound_at=ago(days=10))
    propose(session, agent="followup", action_type="send_followup", lead=lead, objective="t", idem=("x",),
            payload={"message": "oi"})
    session.commit()
    acts = client.get("/api/actions?status=pending_approval").json()
    assert acts and "wa_phone" not in acts[0]
    client.cookies.clear()
    login(client)
    assert client.get("/api/actions?status=pending_approval").json()[0]["wa_phone"] == lead.phone


# ---------------------------------------------------------------- WhatsApp manual (um toque)
@pytest.fixture
def manual(session):
    i = Integrations(ManualWhatsApp(), MockCRM(), MockCalendar())
    set_integrations(i)
    return i


def test_manual_mode_never_marks_sent_automatically(session, manual):
    state.put(session, "mode", {"value": 4})
    lead = make_lead(session, last_inbound_at=ago(days=10))
    a = propose(session, agent="followup", action_type="send_followup", lead=lead, objective="t", idem=("m",),
                payload={"message": "Olá"})
    assert a.status == "pending_approval"


def test_manual_send_is_recorded_even_outside_window(session, manual):
    state.put(session, "contact_window", {"weekdays": [], "start_hour": 9, "end_hour": 10})
    lead = make_lead(session, last_inbound_at=ago(days=10), last_outbound_at=ago(hours=1))
    a = Action(agent="followup", action_type="send_followup", lead_id=lead.id, objective="t",
               payload={"message": "Olá!"}, idempotency_key="k1", status="approved", decided_by="cor@x.test")
    session.add(a)
    session.flush()
    executor.execute(session, a)
    assert a.status == "executed" and a.result["provider"] == "manual"
    assert session.query(OutboundMessage).one().provider == "manual"


def test_default_provider_is_manual(monkeypatch):
    from app.integrations import channels
    monkeypatch.setattr(settings, "whatsapp_token", "")
    monkeypatch.setattr(settings, "whatsapp_mode", "manual")
    channels.set_integrations(None)
    assert channels.get_integrations().whatsapp.provider == "manual"
    channels.set_integrations(None)


# ---------------------------------------------------------------- migração aditiva
def test_add_missing_columns_on_existing_database(tmp_path, integ):
    from app import db as dbmod
    url = f"sqlite:///{tmp_path}/old.db"
    eng = create_engine(url)
    with eng.begin() as c:  # banco "antigo", sem a coluna published
        c.execute(text("CREATE TABLE properties (id VARCHAR(32) PRIMARY KEY, code VARCHAR(32), title VARCHAR(300), "
                       "neighborhood VARCHAR(64), price FLOAT)"))
        c.execute(text("INSERT INTO properties (id, code, title, neighborhood, price) VALUES ('p1','X','t','Icaraí',1)"))
    eng.dispose()
    dbmod.init_engine(url)
    cols = {c["name"] for c in inspect(dbmod.get_engine()).get_columns("properties")}
    assert {"published", "matched_signature", "bedrooms"} <= cols
    with dbmod.get_engine().connect() as c:
        assert c.execute(text("SELECT published FROM properties")).scalar() in (0, False)


def test_public_pages_served():
    from app.main import app
    c = TestClient(app)
    for path in ["/f", "/vender", "/imoveis"]:
        r = c.get(path)
        assert r.status_code == 200 and "<form" in r.text or "grid" in r.text
    assert hunter.AUTHORIZED_SOURCES >= {"formulario_site", "indicacao"}
