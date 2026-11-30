import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SEED_ON_START", "false")
os.environ.setdefault("ANTHROPIC_API_KEY", "")

from app import db as dbmod  # noqa: E402
from app.core import state  # noqa: E402
from app.db import init_engine, utcnow  # noqa: E402
from app.integrations.channels import Integrations, MockCalendar, MockCRM, MockWhatsApp, set_integrations  # noqa: E402
from app.integrations.llm import MockLLM, set_llm  # noqa: E402
from app.models import Lead, Property  # noqa: E402

ALL_DAY = {"weekdays": [0, 1, 2, 3, 4, 5, 6], "start_hour": 0, "end_hour": 24}


@pytest.fixture
def integ():
    i = Integrations(MockWhatsApp(), MockCRM(), MockCalendar())
    set_integrations(i)
    return i


TEST_DB = os.getenv("TEST_DATABASE_URL")  # ex.: postgresql+psycopg://postgres@127.0.0.1:5544/imob


@pytest.fixture
def session(integ):
    if TEST_DB:
        eng = init_engine(TEST_DB)
        dbmod.Base.metadata.drop_all(eng)
        dbmod.Base.metadata.create_all(eng)
    else:
        init_engine("sqlite:///:memory:")
    set_llm(MockLLM())
    s = dbmod.SessionLocal()
    state.put(s, "contact_window", ALL_DAY)  # testes não dependem do relógio
    s.commit()
    yield s
    s.rollback()
    s.close()


@pytest.fixture
def seeded(session):
    from app.seed import seed
    seed(session)
    session.commit()
    return session


def make_property(session, **kw):
    n = session.query(Property).count() + 1
    d = dict(code=f"T-{n:03d}", title="Apto teste", neighborhood="Icaraí", bedrooms=3, parking=1, area_m2=100,
             price=900_000, condo_fee=1200, condition="bom", features=["varanda"], status="disponivel",
             availability_confirmed_at=utcnow(), is_fictitious=True)
    d.update(kw)
    p = Property(**d)
    p.matched_signature = p.match_signature  # não dispara busca reversa, salvo quando o teste quiser
    session.add(p)
    session.flush()
    return p


def make_lead(session, **kw):
    n = session.query(Lead).count() + 1
    d = dict(name=f"Lead Teste {n}", phone=f"5521900099{n:03d}", source="formulario_site", consent=True,
             consent_source="teste", is_fictitious=True, stage="novo_lead", preferences={})
    d.update(kw)
    lead = Lead(**d)
    session.add(lead)
    session.flush()
    return lead


def ago(**kw):
    return utcnow() - timedelta(**kw)
