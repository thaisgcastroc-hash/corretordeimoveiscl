"""Configuração central. Todos os valores vêm de variáveis de ambiente (ver .env.example).

Nenhuma credencial é definida aqui; ausência de credencial => integração em modo MOCK.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "sim", "on"}


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./data/imobiliaria.db"))
    timezone: str = field(default_factory=lambda: os.getenv("APP_TIMEZONE", "America/Sao_Paulo"))
    brokerage_name: str = field(default_factory=lambda: os.getenv("BROKERAGE_NAME", "Corretora Niterói"))
    broker_name: str = field(default_factory=lambda: os.getenv("BROKER_NAME", "a corretora responsável"))
    creci: str = field(default_factory=lambda: os.getenv("BROKER_CRECI", ""))
    admin_token: str = field(default_factory=lambda: os.getenv("ADMIN_TOKEN", ""))

    # Claude API
    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    claude_model: str = field(default_factory=lambda: os.getenv("CLAUDE_MODEL", "claude-opus-5-5"))
    llm_enabled: bool = field(default_factory=lambda: _bool("LLM_ENABLED", True))
    llm_daily_budget_usd: float = field(default_factory=lambda: float(os.getenv("LLM_DAILY_BUDGET_USD", "2.0")))

    # WhatsApp Business Cloud API (Meta)
    whatsapp_token: str = field(default_factory=lambda: os.getenv("WHATSAPP_TOKEN", ""))
    whatsapp_phone_number_id: str = field(default_factory=lambda: os.getenv("WHATSAPP_PHONE_NUMBER_ID", ""))
    whatsapp_verify_token: str = field(default_factory=lambda: os.getenv("WHATSAPP_VERIFY_TOKEN", ""))
    whatsapp_app_secret: str = field(default_factory=lambda: os.getenv("WHATSAPP_APP_SECRET", ""))

    # Kommo CRM
    kommo_base_url: str = field(default_factory=lambda: os.getenv("KOMMO_BASE_URL", ""))
    kommo_token: str = field(default_factory=lambda: os.getenv("KOMMO_TOKEN", ""))

    # Google Calendar
    google_calendar_id: str = field(default_factory=lambda: os.getenv("GOOGLE_CALENDAR_ID", ""))
    google_credentials_file: str = field(default_factory=lambda: os.getenv("GOOGLE_CREDENTIALS_FILE", ""))

    # Ciclo autônomo
    agent_loop_enabled: bool = field(default_factory=lambda: _bool("AGENT_LOOP_ENABLED", False))
    agent_loop_interval_s: int = field(default_factory=lambda: int(os.getenv("AGENT_LOOP_INTERVAL_S", "900")))
    seed_on_start: bool = field(default_factory=lambda: _bool("SEED_ON_START", True))


settings = Settings()


def reload_settings() -> Settings:
    global settings
    settings = Settings()
    return settings
