"""Qualificação de leads e lead scoring explicável."""
from app.services import qualification, scoring

from .conftest import ago, make_lead, make_property


def test_extracts_full_profile():
    ex = qualification.extract("Oi, quero comprar um apê de 3 quartos em Icaraí ou Santa Rosa, até 900 mil, "
                               "2 vagas. Vou usar financiamento com FGTS, preciso mudar em 4 meses")
    assert ex["budget_max"] == 900_000
    assert ex["bedrooms"] == 3 and ex["parking"] == 2
    assert set(ex["neighborhoods"]) == {"Icaraí", "Santa Rosa"}
    assert ex["financing"] == "precisa_financiar" and ex["uses_fgts"]
    assert ex["timeline_months"] == 4 and ex["buy_intent"]


def test_extracts_money_formats_and_purpose():
    assert qualification.extract("orçamento de R$ 1,2 milhão")["budget_max"] == 1_200_000
    assert qualification.extract("até 1.500.000")["budget_max"] == 1_500_000
    ex = qualification.extract("entre 600 e 800 mil, entrada de 150 mil, à vista, para investir")
    assert (ex["budget_min"], ex["budget_max"], ex["down_payment"]) == (600_000, 800_000, 150_000)
    assert ex["financing"] == "a_vista" and ex["purpose"] == "investimento"


def test_objections_and_decision_makers():
    ex = qualification.extract("Achei caro, vou pensar. Minha esposa precisa ver.")
    assert set(ex["objections"]) == {"preco_alto", "precisa_pensar"}
    assert ex["other_decision_makers"]


def test_opt_out_detection():
    for msg in ["SAIR", "Por favor não quero mais receber mensagens", "pare de me mandar isso", "descadastrar"]:
        assert qualification.detect_opt_out(msg), msg
    for msg in ["Quero sair do aluguel e comprar um apartamento", "Não quero mais apartamento, prefiro casa",
                "Pode parar o carro na garagem?"]:
        assert not qualification.detect_opt_out(msg), msg


def test_next_question_avoids_repetition_and_uses_context():
    prefs = {"neighborhoods": ["Icaraí"], "purpose": "moradia"}
    slot, q = qualification.next_question(prefs)
    assert slot == "budget_max" and "Icaraí" in q
    slot2, _ = qualification.next_question(prefs, asked_recently={"budget_max"})
    assert slot2 != "budget_max"


def test_score_range_classes_and_justification(session):
    make_property(session, price=850_000, neighborhood="Icaraí", bedrooms=3)
    props = session.query(__import__("app.models", fromlist=["Property"]).Property).all()
    cold = make_lead(session)
    res = scoring.compute(cold, props, {})
    assert 0 <= res["score"] <= 100 and res["classification"] == "frio"
    hot = make_lead(session, stage="visita_agendada", last_inbound_at=ago(days=1),
                    preferences={"budget_max": 900_000, "neighborhoods": ["Icaraí"], "bedrooms": 3,
                                 "financing": "pre_aprovado", "timeline_months": 2, "purpose": "moradia",
                                 "down_payment": 200_000})
    res = scoring.compute(hot, props, {"inbound_30d": 4, "wants_visit": True})
    assert res["score"] >= 80 and res["classification"] == "prioritario"
    for part in res["parts"].values():
        assert part["why"] and 0 <= part["points"] <= part["max"]
    assert sum(p["max"] for p in res["parts"].values()) == 100


def test_classification_boundaries():
    assert [scoring.classify(s) for s in (0, 29, 30, 59, 60, 79, 80, 100)] == \
           ["frio", "frio", "morno", "morno", "quente", "quente", "prioritario", "prioritario"]


def test_score_ignores_personal_attributes(session):
    from app.models import Property
    make_property(session)
    props = session.query(Property).all()
    prefs = {"budget_max": 950_000, "neighborhoods": ["Icaraí"], "bedrooms": 3, "timeline_months": 5,
             "religiao": "x", "estado_civil": "y", "idade": 70}
    a = make_lead(session, name="Maria da Silva", source="indicacao", preferences=prefs)
    b = make_lead(session, name="John Smith", source="meta_ads", preferences={k: v for k, v in prefs.items()
                                                                           if k in scoring.ALLOWED_PREF_FIELDS})
    assert scoring.compute(a, props, {})["score"] == scoring.compute(b, props, {})["score"]


def test_score_updates_with_new_interactions(session, integ):
    from app.agents import sdr
    make_property(session, price=880_000)
    lead = make_lead(session)
    r1 = sdr.handle_inbound(session, lead, "Oi, tenho interesse em imóveis")
    r2 = sdr.handle_inbound(session, lead, "Procuro 3 quartos em Icaraí até 900 mil, crédito pré-aprovado, "
                                           "preciso mudar em 2 meses")
    assert r2["score"]["new"] > r1["score"]["new"]
    assert lead.score_breakdown["parts"]["urgencia"]["points"] == 20
