"""Tratamento de falhas, fila/agendamento, persistência e recuperação após reinício, seed e fluxo ponta a ponta."""
from datetime import timedelta

from fastapi.testclient import TestClient

from app import db as dbmod
from app.agents import command, executor, orchestrator
from app.agents.base import propose
from app.core import queue, state
from app.db import init_engine, utcnow
from app.integrations.llm import LLMClient, set_llm
from app.models import Action, AgentRun, Lead, LLMUsage, Property, Task

from .conftest import ALL_DAY, ago, make_lead


def _approved_followup(session, lead):
    state.put(session, "mode", {"value": 4})
    return propose(session, agent="followup", action_type="send_followup", lead=lead, objective="t", idem=("f",),
                   payload={"message": "Oi, tudo bem?"})


def test_integration_failure_retries_then_succeeds(session, integ):
    lead = make_lead(session, last_inbound_at=ago(days=10))
    a = _approved_followup(session, lead)
    integ.whatsapp.fail_next = 1
    executor.execute(session, a)
    assert a.status == "approved" and a.attempts == 1 and "Falha simulada" in a.error and a.run_after > utcnow()
    a.run_after = utcnow() - timedelta(seconds=1)
    executor.run_approved(session)
    assert a.status == "executed" and len(integ.whatsapp.sent) == 1 and a.error is None


def test_persistent_failure_marks_failed(session, integ):
    lead = make_lead(session, last_inbound_at=ago(days=10))
    a = _approved_followup(session, lead)
    integ.whatsapp.fail_next = 10
    for _ in range(3):
        a.run_after = None
        executor.execute(session, a)
    assert a.status == "failed" and a.attempts == 3


def test_failure_in_one_agent_does_not_stop_cycle(session, monkeypatch):
    from app.agents import followup

    def boom(*a, **k):
        raise RuntimeError("erro simulado")
    monkeypatch.setattr(followup, "run", boom)
    run = orchestrator.run_cycle(session)
    assert run.status == "done_with_errors" and "erro simulado" in run.errors[0]
    assert "avaliar" in run.phases


def test_queue_retry_backoff_and_dead_letter(session):
    calls = {"n": 0}

    def flaky(s, p):
        calls["n"] += 1
        raise ValueError("falhou")
    t = queue.enqueue(session, "flaky", {}, max_attempts=2)
    queue.process_due(session, {"flaky": flaky})
    assert t.status == "pending" and t.attempts == 1 and t.run_after > utcnow()
    t.run_after = utcnow() - timedelta(seconds=1)
    queue.process_due(session, {"flaky": flaky})
    assert t.status == "dead" and calls["n"] == 2


def test_queue_dedupe_and_scheduling(session):
    a = queue.enqueue(session, "rescore_all", {}, dedupe_key="daily-2026-11-30")
    b = queue.enqueue(session, "rescore_all", {}, dedupe_key="daily-2026-11-30")
    assert a.id == b.id and session.query(Task).count() == 1
    future = queue.enqueue(session, "rescore_all", {}, run_after=utcnow() + timedelta(hours=1))
    stats = queue.process_due(session, orchestrator.task_handlers())
    assert stats["done"] == 1 and future.status == "pending"


def test_scheduled_cycle_task_runs_orchestrator(session):
    queue.enqueue(session, "agent_cycle", {"trigger": "agendado"})
    queue.process_due(session, orchestrator.task_handlers())
    run = session.query(AgentRun).one()
    assert run.trigger == "agendado" and set(run.phases) == {"observar", "analisar", "planejar", "validar",
                                                             "executar", "avaliar"}


def test_memory_persists_and_tasks_recover_after_restart(tmp_path, integ):
    url = f"sqlite:///{tmp_path}/mem.db"
    init_engine(url)
    s = dbmod.SessionLocal()
    lead = make_lead(s, preferences={"budget_max": 800_000, "neighborhoods": ["Ingá"]}, objections=["preco_alto"])
    t = queue.enqueue(s, "rescore_all", {})
    t.status, t.started_at = "running", utcnow()  # simula queda no meio da execução
    state.put(s, "mode", {"value": 3})
    lead_id, task_id = lead.id, t.id
    s.commit()
    s.close()
    dbmod.get_engine().dispose()

    init_engine(url)  # "reinício"
    s = dbmod.SessionLocal()
    lead = s.get(Lead, lead_id)
    assert lead.preferences["neighborhoods"] == ["Ingá"] and lead.objections == ["preco_alto"]
    assert state.mode(s) == 3
    assert queue.recover_stale(s, older_than_minutes=0) == 1
    assert s.get(Task, task_id).status == "pending"
    queue.process_due(s, orchestrator.task_handlers())
    assert s.get(Task, task_id).status == "done"
    s.close()


def test_seed_dataset_shape(seeded):
    s = seeded
    assert s.query(Property).count() == 30 and s.query(Lead).count() == 50
    assert all(lead.is_fictitious for lead in s.query(Lead).all())
    assert all(p.is_fictitious for p in s.query(Property).all())
    stages = {lead.stage for lead in s.query(Lead).all()}
    assert len(stages) == 13
    assert {lead.preferences.get("financing") for lead in s.query(Lead).all()} >= {"a_vista", "pre_aprovado",
                                                                                   "precisa_financiar"}
    assert any(lead.objections for lead in s.query(Lead).all())
    nbs = {p.neighborhood for p in s.query(Property).all()}
    assert len(nbs) == 12


def test_seed_cycle_end_to_end(seeded):
    s = seeded
    run = orchestrator.run_cycle(s)
    assert run.status == "done", run.errors
    created = run.summary["acoes_criadas"]
    assert created > 0
    assert all(a.status in {"pending_approval", "blocked"} for a in s.query(Action).filter_by(run_id=run.id))
    run2 = orchestrator.run_cycle(s)
    assert run2.summary["acoes_criadas"] == 0  # sem duplicidade entre ciclos


def test_commands(seeded):
    s = seeded
    cases = {
        "Quais clientes estão mais próximos de comprar?": "hot_leads",
        "Encontre compradores compatíveis com NIT-001": "find_buyers",
        "Quais leads precisam de follow-up hoje?": "followups_today",
        "Prepare mensagens para reativar clientes antigos": "reactivation",
        "Analise as oportunidades de captação em Icaraí": "captacao",
        "Compare NIT-001, NIT-005 e NIT-030": "compare",
        "Organize minhas visitas da semana": "visits",
        "Identifique por que estou perdendo vendas": "losses",
        "Prepare um relatório comercial mensal": "report",
        "Quais imóveis devo priorizar na divulgação?": "prioritize_listings",
    }
    for text, intent in cases.items():
        r = command.execute(s, text)
        assert r["intent"] == intent, (text, r["intent"])
        assert r["answer"]
    r = command.execute(s, "Encontre compradores compatíveis com NIT-001")
    assert r["items"] and all(i["compatibility"] >= 60 for i in r["items"])
    camp = command.execute(s, "Prepare mensagens para reativar clientes antigos")
    if camp.get("action_id"):
        assert s.get(Action, camp["action_id"]).status == "pending_approval"


class FakeLLM(LLMClient):
    name = "fake"

    def __init__(self):
        self.prompts = []

    def generate(self, session, purpose, prompt, max_tokens=1024):
        self.prompts.append(prompt)
        session.add(LLMUsage(purpose=purpose, model="fake", input_tokens=10, output_tokens=5, cost_usd=0.0001))
        return "Texto refinado pelo modelo."


def test_llm_used_when_available_and_external_content_wrapped(session):
    from app.agents import sdr
    fake = FakeLLM()
    set_llm(fake)
    lead = make_lead(session)
    r = sdr.handle_inbound(session, lead, "Oi, procuro apartamento")
    a = session.get(Action, r["actions"][0])
    assert a.payload["generated_by"] == "claude" and a.payload["message"] == "Texto refinado pelo modelo."
    assert "<dados_externos" in fake.prompts[0]
    assert session.query(LLMUsage).count() == 1


def test_llm_fallback_to_template(session):
    from app.agents import sdr
    lead = make_lead(session)
    r = sdr.handle_inbound(session, lead, "Oi, procuro apartamento")
    assert session.get(Action, r["actions"][0]).payload["generated_by"] == "template"


def test_api_approval_flow_with_edit(monkeypatch, integ):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("SEED_ON_START", "true")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@exemplo.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "senha-forte-123")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("WEBHOOK_SECRET", "segredo-webhook")
    from app import config
    config.reload_settings()
    import app.main as main
    try:
        with TestClient(main.app) as c:
            s = dbmod.SessionLocal()
            state.put(s, "contact_window", ALL_DAY)
            s.commit()
            s.close()
            assert c.get("/api/dashboard").status_code == 401  # sem login, nada de dados
            assert c.post("/api/auth/login", json={"email": "admin@exemplo.test", "password": "errada"}).status_code == 401
            assert c.post("/api/auth/login", json={"email": "ADMIN@exemplo.test", "password": "senha-forte-123"}).status_code == 200
            assert c.get("/api/status").json()["mode"] == 2
            assert c.get("/api/dashboard").json()["has_fictitious_data"] is True
            c.post("/api/agent/cycle")
            pend = c.get("/api/actions?status=pending_approval&limit=500").json()
            msg_action = next(a for a in pend if a["type"] == "send_followup")
            r = c.post(f"/api/actions/{msg_action['id']}/decision",
                       json={"decision": "approve", "edited_message": "Mensagem revisada pela corretora."}).json()
            assert r["status"] == "executed", r
            assert integ.whatsapp.sent[-1]["text"] == "Mensagem revisada pela corretora."
            assert r["payload"]["edited_by_human"] is True
            other = next(a for a in pend if a["id"] != msg_action["id"])
            assert c.post(f"/api/actions/{other['id']}/decision", json={"decision": "reject", "note": "não"}).json()["status"] == "rejected"
            assert c.post(f"/api/actions/{other['id']}/decision", json={"decision": "approve"}).status_code == 409
            lead = c.get("/api/leads").json()[0]
            assert "*" in lead["phone"]  # contatos mascarados na API
            assert c.get("/").status_code == 200
            assert c.get("/manifest.webmanifest").status_code == 200 and c.get("/sw.js").status_code == 200
            assert "Content-Security-Policy" in c.get("/").headers
            body = {"name": "Novo", "phone": "21 90000-7777", "source": "formulario_site", "consent": True,
                    "message": "Quero 2 quartos em Santa Rosa até 500 mil"}
            assert c.post("/api/webhooks/lead", json=body).status_code == 401  # sem segredo
            r = c.post("/api/webhooks/lead", json=body, headers={"X-Webhook-Secret": "segredo-webhook"}).json()
            assert r["accepted"] and r["inbound"]["actions"]
            assert c.post("/api/webhooks/whatsapp", content=b"{}").status_code == 401  # assinatura obrigatória
            # base fictícia pode ser apagada pelo admin antes de operar com dados reais
            assert c.post("/api/admin/purge-fictitious", json={"confirm": "sim"}).status_code == 400
            res = c.post("/api/admin/purge-fictitious", json={"confirm": "APAGAR DADOS FICTICIOS"}).json()
            assert res["leads"] == 50 and res["properties"] == 30
            assert c.get("/api/dashboard").json()["has_fictitious_data"] is False
            assert [x["name"] for x in c.get("/api/leads").json()] == ["Novo"]
            c.post("/api/auth/logout")
            c.cookies.clear()
            assert c.get("/api/leads").status_code == 401
    finally:
        for k in ("SEED_ON_START", "ADMIN_EMAIL", "ADMIN_PASSWORD", "COOKIE_SECURE", "WEBHOOK_SECRET", "DATABASE_URL"):
            monkeypatch.delenv(k, raising=False)
        config.reload_settings()



def test_seed_never_returns_after_purge(session):
    from app.core.audit import audit
    from app.seed import seed
    assert seed(session)["seeded"] is True
    session.query(Action).delete()
    for m in (Lead, Property):
        for x in session.query(m).all():
            session.delete(x)
    audit(session, "admin", "fictitious_purged", leads=50, properties=30)
    session.flush()
    assert seed(session) == {"seeded": False, "reason": "dados de demonstração já foram apagados"}
    assert session.query(Lead).count() == 0
