from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .agents import orchestrator
from .api.routes import api, public
from .config import settings
from .core import auth, queue
from .db import init_engine, session_scope

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format='{"ts":"%(asctime)s","lvl":"%(levelname)s","logger":"%(name)s","msg":%(message)r}')
log = logging.getLogger("imob")
STATIC = os.path.join(os.path.dirname(__file__), "static")


async def _loop():
    """Ciclo autônomo periódico (desligado por padrão: AGENT_LOOP_ENABLED=true para ativar)."""
    while True:
        await asyncio.sleep(settings.agent_loop_interval_s)
        try:
            with session_scope() as s:
                queue.enqueue(s, "agent_cycle", {"trigger": "agendado"})
                queue.process_due(s, orchestrator.task_handlers())
        except Exception as e:  # nunca derruba a aplicação
            log.error("Erro no ciclo agendado: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_engine(settings.database_url)
    with session_scope() as s:
        recovered = queue.recover_stale(s, older_than_minutes=0)
        if recovered:
            log.info("Recuperadas %s tarefas após reinício", recovered)
        auth.bootstrap_admin(s)
        if not settings.secret_key:
            log.warning("SECRET_KEY não definida: sessões serão encerradas a cada reinício")
        if settings.seed_on_start:
            from .seed import seed
            log.info("Seed: %s", seed(s))
    task = asyncio.create_task(_loop()) if settings.agent_loop_enabled else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Agente de Inteligência Comercial Imobiliária — Niterói", version="0.1.0", lifespan=lifespan)
app.include_router(public)
app.include_router(api)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
        resp.headers.setdefault("Content-Security-Policy", CSP)
    if settings.cookie_secure:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/f", include_in_schema=False)
def public_form():
    # formulário público de captação de leads (não exige login)
    return FileResponse(os.path.join(STATIC, "form.html"))


@app.get("/vender", include_in_schema=False)
def seller_form():
    return FileResponse(os.path.join(STATIC, "vender.html"))


@app.get("/imoveis", include_in_schema=False)
def showcase():
    return FileResponse(os.path.join(STATIC, "imoveis.html"))


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    # servido na raiz para que o service worker controle o app inteiro
    return FileResponse(os.path.join(STATIC, "sw.js"), media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return FileResponse(os.path.join(STATIC, "manifest.webmanifest"), media_type="application/manifest+json")
