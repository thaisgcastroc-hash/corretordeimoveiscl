"""Funções de CRM expostas no app: etapa/venda/perda, visita, próxima ação, anotação, imóvel, negociação, LGPD."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agents import followup
from app.api import routes
from app.api.routes import api, public
from app.config import settings
from app.core import auth
from app.db import get_session
from app.models import Action, Interaction, Lead, Property, User, Visit

from .conftest import make_lead, make_property


@pytest.fixture
def client(session, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "secret_key", "k")
    routes._public_hits.clear()
    auth._attempts.clear()
    for email, role in [("cor@x.test", "corretora"), ("adm@x.test", "admin"), ("ass@x.test", "assistente")]:
        session.add(User(email=email, name="Claudia Ramos", role=role, password_hash=auth.hash_password("senha-muito-boa")))
    session.commit()
    app = FastAPI()
    app.include_router(public)
    app.include_router(api)
    app.dependency_overrides[get_session] = lambda: session
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"email": "cor@x.test", "password": "senha-muito-boa"}).status_code == 200
    return c


def test_register_sale_feeds_vgv_and_commission(client, session):
    lead = make_lead(session, stage="proposta_enviada")
    r = client.post(f"/api/leads/{lead.id}/stage", json={"stage": "venda_concluida", "evidence": "Escritura assinada",
                                                         "deal_value": 800000})
    assert r.status_code == 200 and lead.stage == "venda_concluida"
    k = client.get("/api/dashboard").json()["kpis"]
    assert k["vgv"] == 800000 and k["comissoes_previstas"] == 40000


def test_register_loss_with_reason(client, session):
    lead = make_lead(session, stage="negociacao")
    client.post(f"/api/leads/{lead.id}/stage", json={"stage": "oportunidade_perdida", "evidence": "desistiu",
                                                     "lost_reason": "Financiamento negado"})
    assert lead.lost_reason == "Financiamento negado"
    assert {"reason": "Financiamento negado", "count": 1} in client.get("/api/dashboard").json()["loss_reasons"]


def test_create_visit_local_time_and_stage(client, session):
    lead = make_lead(session, stage="imoveis_apresentados")
    p = make_property(session)
    r = client.post("/api/visits", json={"lead_id": lead.id, "property_id": p.id, "when_local": "2026-12-05T10:00"})
    assert r.status_code == 200
    v = session.query(Visit).one()
    assert v.scheduled_at.hour == 13  # 10h em Brasília = 13h UTC
    assert lead.stage == "visita_agendada" and p.id in lead.interested_property_ids
    assert client.post("/api/visits", json={"lead_id": lead.id, "property_id": p.id,
                                            "when_local": "2026-12-05T10:00"}).status_code == 409


def test_next_action_note_and_contact_edit(client, session):
    lead = make_lead(session, consent=False)
    r = client.patch(f"/api/leads/{lead.id}", json={"next_action": "Ligar", "next_action_due": "2026-12-01T12:00:00.000Z",
                                                    "phone": "(21) 91111-2222", "consent": True})
    assert r.status_code == 200
    assert lead.next_action_due.tzinfo is None and lead.phone == "5521911112222" and lead.consent
    followup.due_today(session)  # não pode quebrar comparando datas com e sem fuso
    client.post(f"/api/leads/{lead.id}/note", json={"text": "Prefere andar alto"})
    assert session.query(Interaction).filter_by(lead_id=lead.id, direction="note").one().author == "cor@x.test"


def test_property_edit_price_status_and_availability(client, session):
    p = make_property(session, price=900000, published=True)
    r = client.post(f"/api/properties/{p.id}/price-change", json={"new_price": 850000, "reason": "negociado"}).json()
    assert r["action"]["status"] == "executed" and p.price == 850000
    assert p.price_history[-1]["previous"] == 900000
    client.patch(f"/api/properties/{p.id}", json={"status": "vendido", "description": "Ótimo"})
    assert p.status == "vendido" and p.published is False  # sai da vitrine
    assert client.patch(f"/api/properties/{p.id}", json={"status": "xyz"}).status_code == 400


def test_negotiation_draft_goes_to_approval(client, session):
    lead = make_lead(session, objections=["preco_alto"])
    p = make_property(session, price=1_000_000)
    r = client.post("/api/negotiation/analyze", json={"lead_id": lead.id, "property_id": p.id, "offer": 900000,
                                                      "conditions": "à vista", "draft_proposal": True}).json()
    assert r["gap_pct"] == 10.0 and r["suggested_arguments"]["preco_alto"]
    assert r["proposal_action"]["status"] == "pending_approval"


def test_delete_request_needs_approval(client, session):
    lead = make_lead(session)
    a = client.post(f"/api/leads/{lead.id}/delete-request").json()["action"]
    assert a["type"] == "delete_data" and a["status"] == "pending_approval"
    assert lead.name != "Titular anonimizado"


def test_rename_user(client, session):
    me = session.query(User).filter_by(email="cor@x.test").one()
    other = session.query(User).filter_by(email="ass@x.test").one()
    assert client.patch(f"/api/users/{me.id}", json={"name": "Thais Agarra"}).json()["name"] == "Thais Agarra"
    assert client.patch(f"/api/users/{other.id}", json={"name": "X Y"}).status_code == 403


def test_assistant_cannot_edit(client, session):
    client.cookies.clear()
    client.post("/api/auth/login", json={"email": "ass@x.test", "password": "senha-muito-boa"})
    lead = make_lead(session)
    assert client.patch(f"/api/leads/{lead.id}", json={"name": "Z"}).status_code == 403
    assert client.post(f"/api/leads/{lead.id}/stage", json={"stage": "qualificado", "evidence": "x"}).status_code == 403
