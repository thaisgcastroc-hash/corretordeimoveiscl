"""Precisão do matching e atualização do pipeline."""
from app.agents import executor, property_agent, sdr
from app.agents.base import propose
from app.core import state
from app.models import Action, Lead, Visit
from app.services.matching import best_matches, buyers_for_property, match

from .conftest import ago, make_lead, make_property

PREFS = {"budget_max": 1_000_000, "neighborhoods": ["Icaraí"], "bedrooms": 3, "parking": 1, "area_min": 90,
         "features": ["varanda"]}


def test_perfect_match_is_100_with_reasons(session):
    p = make_property(session, price=950_000)
    r = match(PREFS, p)
    assert r["compatibility"] == 100
    assert any("orçamento" in x for x in r["reasons"]) and r["differences"] == []
    assert any("Condomínio" in c for c in r["extra_costs"])
    assert r["next_action"].startswith("Apresentar")


def test_over_budget_and_wrong_area_rank_lower(session):
    good = make_property(session, price=950_000)
    slightly = make_property(session, price=1_080_000)
    far = make_property(session, price=1_500_000, neighborhood="Itaipu", bedrooms=2)
    lead = make_lead(session, preferences=PREFS)
    ranked = best_matches(lead, [far, slightly, good], limit=5, min_pct=0)
    assert [r["code"] for r in ranked] == [good.code, slightly.code, far.code]
    assert any("acima do orçamento" in a for a in ranked[1]["attention"])
    assert ranked[2]["compatibility"] < 50


def test_region_expansion_and_partial_region(session):
    p = make_property(session, neighborhood="Camboinhas", price=900_000)
    r = match({"neighborhoods": ["Região Oceânica"], "budget_max": 1_000_000}, p)
    assert r["compatibility"] == 100
    r2 = match({"neighborhoods": ["Itaipu"], "budget_max": 1_000_000}, p)  # mesma região, outro bairro
    assert 50 < r2["compatibility"] < 100


def test_unconfirmed_availability_and_reform_flagged(session):
    p = make_property(session, availability_confirmed_at=ago(days=60), condition="precisa_reforma")
    r = match(PREFS, p)
    assert any("Disponibilidade" in a for a in r["attention"])
    assert any("reforma" in a for a in r["attention"])
    assert r["next_action"].startswith("Confirmar disponibilidade")


def test_commission_does_not_affect_compatibility(session):
    a = make_property(session, commission_pct=2.0)
    b = make_property(session, commission_pct=8.0)
    assert match(PREFS, a)["compatibility"] == match(PREFS, b)["compatibility"]


def test_unavailable_properties_not_recommended(session):
    make_property(session, status="vendido")
    lead = make_lead(session, preferences=PREFS)
    assert best_matches(lead, session.query(__import__("app.models", fromlist=["Property"]).Property).all()) == []


def test_reverse_matching_on_new_property(session):
    l1 = make_lead(session, preferences=PREFS, stage="qualificado")
    make_lead(session, preferences={**PREFS, "neighborhoods": ["Itaipu"]}, stage="qualificado")
    p = make_property(session, price=990_000)
    p.matched_signature = None  # imóvel novo, ainda não analisado
    buyers = buyers_for_property(p, session.query(Lead).all())
    assert [b["lead_id"] for b in buyers] == [l1.id]
    res = property_agent.scan_new_properties(session)
    assert res == {"properties_scanned": 1, "actions_proposed": 1}
    assert property_agent.scan_new_properties(session)["properties_scanned"] == 0  # não repete


def test_pipeline_advances_with_evidence(session):
    make_property(session, price=900_000)
    lead = make_lead(session, stage="primeiro_contato", last_outbound_at=ago(hours=2))
    r = sdr.handle_inbound(session, lead, "Busco 3 quartos em Icaraí até 950 mil, financiamento aprovado, "
                                          "prazo de 3 meses")
    assert lead.stage == "qualificado" and r["stage_changed_to"] == "qualificado"
    from app.models import AuditLog
    ev = session.query(AuditLog).filter_by(event="stage_changed", entity_id=lead.id).all()
    assert ev and all(e.details.get("evidence") for e in ev)


def test_pipeline_does_not_regress_automatically(session):
    lead = make_lead(session, stage="negociacao", last_outbound_at=ago(days=1))
    sdr.handle_inbound(session, lead, "Oi, tudo bem? Procuro 3 quartos em Icaraí")
    assert lead.stage == "negociacao"


def test_visit_execution_moves_stage_and_creates_event(session, integ):
    state.put(session, "mode", {"value": 2})
    p = make_property(session)
    lead = make_lead(session, stage="imoveis_apresentados")
    a = propose(session, agent="sdr", action_type="schedule_visit", lead=lead, property_id=p.id,
                objective="visita", idem=("v1",), payload={"when": "2026-12-05T13:00:00"})
    assert a.status == "pending_approval"
    a.status = "approved"
    executor.execute(session, a)
    assert a.status == "executed" and lead.stage == "visita_agendada"
    assert session.query(Visit).count() == 1 and len(integ.calendar.events) == 1


def test_qualified_lead_gets_property_suggestions(session):
    p = make_property(session, price=900_000)
    lead = make_lead(session)
    r = sdr.handle_inbound(session, lead, "Quero 3 quartos em Icaraí até 950 mil, à vista, para morar em 2 meses")
    reply = session.get(Action, r["actions"][0])
    assert reply.action_type == "reply_inbound"
    assert p.code in reply.payload["message"] and p.id in reply.payload["property_ids"]
    assert "assistente virtual" in reply.payload["message"]  # identifica-se no primeiro contato
