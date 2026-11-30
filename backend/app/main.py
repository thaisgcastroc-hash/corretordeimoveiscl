from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .agents import orchestrator
from .api.routes import api
from .config import settings
from .core import queue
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
        if settings.seed_on_start:
            from .seed import seed
            log.info("Seed: %s", seed(s))
    task = asyncio.create_task(_loop()) if settings.agent_loop_enabled else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Agente de Inteligência Comercial Imobiliária — Niterói", version="0.1.0", lifespan=lifespan)
app.include_router(api)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))
