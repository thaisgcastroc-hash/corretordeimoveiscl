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


def normalize_db_url(url: str) -> str:
    """Provedores (Render, Supabase, Neon, Railway) entregam 'postgres://...'; o SQLAlchemy usa psycopg 3."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: normalize_db_url(os.getenv("DATABASE_URL", "sqlite:///./data/imobiliaria.db")))
    timezone: str = field(default_factory=lambda: os.getenv("APP_TIMEZONE", "America/Sao_Paulo"))
    brokerage_name: str = field(default_factory=lambda: os.getenv("BROKERAGE_NAME", "Corretora Niterói"))
    broker_name: str = field(default_factory=lambda: os.getenv("BROKER_NAME", "a corretora responsável"))
    creci: str = field(default_factory=lambda: os.getenv("BROKER_CRECI", ""))
    app_env: str = field(default_factory=lambda: os.getenv("APP_ENV", "production"))  # production|dev|test
    # Autenticação (obrigatória: o sistema é hospedado na internet)
    secret_key: str = field(default_factory=lambda: os.getenv("SECRET_KEY", ""))
    admin_email: str = field(default_factory=lambda: os.getenv("ADMIN_EMAIL", ""))
    admin_password: str = field(default_factory=lambda: os.getenv("ADMIN_PASSWORD", ""))
    session_hours: int = field(default_factory=lambda: int(os.getenv("SESSION_HOURS", "720")))
    cookie_secure: bool = field(default_factory=lambda: _bool("COOKIE_SECURE", os.getenv("APP_ENV", "production") == "production"))
    # Segredo compartilhado com formulários/n8n que enviam leads e anúncios (header X-Webhook-Secret)
    webhook_secret: str = field(default_factory=lambda: os.getenv("WEBHOOK_SECRET", ""))
    # Segredo do "despertador" externo (GitHub Actions) que aciona o ciclo em hospedagens que dormem
    cron_secret: str = field(default_factory=lambda: os.getenv("CRON_SECRET", ""))

    # Claude API
    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    claude_model: str = field(default_factory=lambda: os.getenv("CLAUDE_MODEL", "claude-opus-5-5"))
    llm_enabled: bool = field(default_factory=lambda: _bool("LLM_ENABLED", True))
    llm_daily_budget_usd: float = field(default_factory=lambda: float(os.getenv("LLM_DAILY_BUDGET_USD", "2.0")))

    # WhatsApp Business Cloud API (Meta)
    # Sem WHATSAPP_TOKEN: "manual" (padrão; a corretora envia com um toque pelo próprio WhatsApp) ou "mock"
    whatsapp_mode: str = field(default_factory=lambda: os.getenv("WHATSAPP_MODE", "manual"))
    whatsapp_token: str = field(default_factory=lambda: os.getenv("WHATSAPP_TOKEN", ""))
    whatsapp_phone_number_id: str = field(default_factory=lambda: os.getenv("WHATSAPP_PHONE_NUMBER_ID", ""))
    whatsapp_verify_token: str = field(default_factory=lambda: os.getenv("WHATSAPP_VERIFY_TOKEN", ""))
    whatsapp_app_secret: str = field(default_factory=lambda: os.getenv("WHATSAPP_APP_SECRET", ""))

    # Instagram (API oficial "Instagram API with Instagram Login")
    ig_access_token: str = field(default_factory=lambda: os.getenv("IG_ACCESS_TOKEN", ""))  # token de longa duração
    ig_account_id: str = field(default_factory=lambda: os.getenv("IG_ACCOUNT_ID", ""))  # ID da conta profissional
    ig_app_secret: str = field(default_factory=lambda: os.getenv("IG_APP_SECRET", ""))  # valida a assinatura do webhook
    ig_verify_token: str = field(default_factory=lambda: os.getenv("IG_VERIFY_TOKEN", ""))
    ig_api_version: str = field(default_factory=lambda: os.getenv("IG_API_VERSION", "v27.0"))
    public_url: str = field(default_factory=lambda: os.getenv("PUBLIC_URL", "").rstrip("/"))

    # CRM C2S (Contact2Sale) da imobiliária — token gerado numa conta master do C2S
    c2s_token: str = field(default_factory=lambda: os.getenv("C2S_TOKEN", ""))
    c2s_base_url: str = field(default_factory=lambda: os.getenv("C2S_BASE_URL", "https://api.contact2sale.com/integration"))
    # Se preenchido, importa só os leads distribuídos para este corretor (e-mail do vendedor no C2S)
    c2s_seller_email: str = field(default_factory=lambda: os.getenv("C2S_SELLER_EMAIL", "").strip().lower())
    c2s_initial_days: int = field(default_factory=lambda: int(os.getenv("C2S_INITIAL_DAYS", "7")))

    # Kommo CRM
    kommo_base_url: str = field(default_factory=lambda: os.getenv("KOMMO_BASE_URL", ""))
    kommo_token: str = field(default_factory=lambda: os.getenv("KOMMO_TOKEN", ""))

    # Google Calendar
    google_calendar_id: str = field(default_factory=lambda: os.getenv("GOOGLE_CALENDAR_ID", ""))
    google_credentials_file: str = field(default_factory=lambda: os.getenv("GOOGLE_CREDENTIALS_FILE", ""))

    # Ciclo autônomo
    agent_loop_enabled: bool = field(default_factory=lambda: _bool("AGENT_LOOP_ENABLED", False))
    agent_loop_interval_s: int = field(default_factory=lambda: int(os.getenv("AGENT_LOOP_INTERVAL_S", "900")))
    # Base FICTÍCIA: ligada por padrão só fora de produção (em produção, use SEED_ON_START=true apenas para demonstração)
    seed_on_start: bool = field(default_factory=lambda: _bool("SEED_ON_START", os.getenv("APP_ENV", "production") != "production"))


settings = Settings()


def reload_settings() -> Settings:
    """Relê o ambiente atualizando o MESMO objeto (outros módulos guardam referência a ele)."""
    settings.__dict__.update(Settings().__dict__)
    return settings
