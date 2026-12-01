"""Interfaces de integração externa + implementações MOCK identificadas.

Pendências (dependem de credenciais da corretora) — ver ROADMAP.md:
- WhatsApp Business Cloud API (Meta): WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID, templates aprovados.
- Kommo CRM: KOMMO_BASE_URL, KOMMO_TOKEN.
- Google Calendar: GOOGLE_CALENDAR_ID, conta de serviço.
Enquanto não configuradas, as implementações Mock registram a operação e retornam `provider="mock"`.
Nada é enviado para fora do sistema em modo mock.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from datetime import datetime

import httpx

from ..config import settings

log = logging.getLogger("imob.integrations")


class IntegrationError(Exception):
    pass


# ---------------------------------------------------------------- WhatsApp
class WhatsAppClient:
    provider = "base"

    def send_text(self, to: str, text: str) -> str:
        raise NotImplementedError


class MockWhatsApp(WhatsAppClient):
    provider = "mock"

    def __init__(self):
        self.sent: list[dict] = []
        self.fail_next = 0  # usado em testes de falha

    def send_text(self, to, text):
        if self.fail_next > 0:
            self.fail_next -= 1
            raise IntegrationError("Falha simulada no provedor de WhatsApp (mock)")
        mid = "mock-" + uuid.uuid4().hex[:10]
        self.sent.append({"to": to, "text": text, "id": mid})
        log.info("[MOCK WhatsApp] mensagem registrada (não enviada) id=%s", mid)
        return mid


class ManualWhatsApp(WhatsAppClient):
    """Sem API da Meta: a corretora envia pelo próprio WhatsApp (link wa.me com o texto pronto).
    Ao aprovar, a ação é registrada como enviada por ela; nada sai automaticamente do servidor."""
    provider = "manual"

    def send_text(self, to, text):
        return "manual-" + uuid.uuid4().hex[:10]


def wa_link(phone: str | None, text: str = "") -> str | None:
    from urllib.parse import quote
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) < 10:
        return None
    return f"https://wa.me/{digits}" + (f"?text={quote(text)}" if text else "")


class MetaWhatsApp(WhatsAppClient):
    """WhatsApp Business Cloud API oficial. Observação: fora da janela de 24h de atendimento
    a Meta exige templates pré-aprovados — mensagens livres só são permitidas como resposta."""
    provider = "meta"
    GRAPH = "https://graph.facebook.com/v21.0"

    def __init__(self, token: str, phone_number_id: str):
        self.token, self.pnid = token, phone_number_id

    def send_text(self, to, text):
        r = httpx.post(f"{self.GRAPH}/{self.pnid}/messages", timeout=20,
                       headers={"Authorization": f"Bearer {self.token}"},
                       json={"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}})
        if r.status_code >= 400:
            raise IntegrationError(f"Meta API {r.status_code}: {r.text[:200]}")
        return r.json()["messages"][0]["id"]


def verify_meta_signature(body: bytes, signature_header: str | None) -> bool:
    """Valida X-Hub-Signature-256 do webhook da Meta."""
    if not settings.whatsapp_app_secret:
        return False
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(settings.whatsapp_app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.split("=", 1)[1])


# ---------------------------------------------------------------- CRM
class CRMClient:
    provider = "base"

    def upsert_lead(self, lead: dict) -> str:
        raise NotImplementedError


class MockCRM(CRMClient):
    provider = "mock"

    def __init__(self):
        self.records: dict[str, dict] = {}

    def upsert_lead(self, lead):
        self.records[lead["id"]] = lead
        return "mock-crm-" + lead["id"]


class KommoCRM(CRMClient):
    """Esqueleto da integração Kommo (API v4). Mapeamento de campos personalizados pendente."""
    provider = "kommo"

    def __init__(self, base_url: str, token: str):
        self.base, self.token = base_url.rstrip("/"), token

    def upsert_lead(self, lead):
        r = httpx.post(f"{self.base}/api/v4/leads", timeout=20, headers={"Authorization": f"Bearer {self.token}"},
                       json=[{"name": lead["name"], "price": int(lead.get("budget_max") or 0)}])
        if r.status_code >= 400:
            raise IntegrationError(f"Kommo {r.status_code}: {r.text[:200]}")
        return str(r.json()["_embedded"]["leads"][0]["id"])


# ---------------------------------------------------------------- Calendar
class CalendarClient:
    provider = "base"

    def create_event(self, title: str, start: datetime, minutes: int, description: str) -> str:
        raise NotImplementedError


class MockCalendar(CalendarClient):
    provider = "mock"

    def __init__(self):
        self.events: list[dict] = []

    def create_event(self, title, start, minutes, description):
        eid = "mock-cal-" + uuid.uuid4().hex[:8]
        self.events.append({"id": eid, "title": title, "start": start.isoformat(), "minutes": minutes})
        return eid


class GoogleCalendar(CalendarClient):
    provider = "google"

    def create_event(self, title, start, minutes, description):  # pragma: no cover - depende de credencial
        raise IntegrationError("Google Calendar ainda não configurado: defina GOOGLE_CALENDAR_ID e credenciais "
                               "de conta de serviço (ver ROADMAP.md, Fase 3).")


class Integrations:
    def __init__(self, whatsapp: WhatsAppClient, crm: CRMClient, calendar: CalendarClient):
        self.whatsapp, self.crm, self.calendar = whatsapp, crm, calendar

    def status(self) -> dict:
        return {"whatsapp": self.whatsapp.provider, "crm": self.crm.provider, "calendar": self.calendar.provider}


_integrations: Integrations | None = None


def get_integrations() -> Integrations:
    global _integrations
    if _integrations is None:
        wa = MetaWhatsApp(settings.whatsapp_token, settings.whatsapp_phone_number_id) \
            if settings.whatsapp_token and settings.whatsapp_phone_number_id else \
            (MockWhatsApp() if settings.whatsapp_mode == "mock" else ManualWhatsApp())
        crm = KommoCRM(settings.kommo_base_url, settings.kommo_token) \
            if settings.kommo_base_url and settings.kommo_token else MockCRM()
        cal = GoogleCalendar() if settings.google_calendar_id and settings.google_credentials_file else MockCalendar()
        _integrations = Integrations(wa, crm, cal)
    return _integrations


def set_integrations(i: Integrations | None) -> None:
    global _integrations
    _integrations = i
