"""Integração com o CRM C2S (Contact2Sale) — leitura dos leads que a imobiliária distribui.

API oficial: https://docs-api-leads.c2sapp.com/  (base https://api.contact2sale.com/integration)
- Autenticação: header "Authorization: Bearer <token>"; o token é gerado numa conta master do C2S.
- GET /leads com paginação (page, perpage ≤ 50), ordenação (sort=updated_at) e filtro updated_gte.

Por que leitura periódica e não webhook: o C2S aceita UM único webhook por token; cadastrar o nosso
apagaria o webhook que a imobiliária já usa. A leitura não interfere em nada do lado dela.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import httpx

from ..config import settings

log = logging.getLogger("imob.c2s")
PER_PAGE = 50


class C2SError(Exception):
    pass


class C2SClient:
    def __init__(self, token: str, base_url: str, transport: httpx.BaseTransport | None = None):
        self.base = base_url.rstrip("/")
        self.http = httpx.Client(timeout=30, transport=transport,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})

    def list_leads(self, updated_gte: datetime, page: int = 1) -> dict:
        r = self.http.get(f"{self.base}/leads", params={
            "page": page, "perpage": PER_PAGE, "sort": "updated_at",
            "updated_gte": updated_gte.strftime("%Y-%m-%dT%H:%M:%S")})
        if r.status_code in (401, 403):
            raise C2SError("Token do C2S recusado (verifique o C2S_TOKEN)")
        if r.status_code == 429:
            raise C2SError("Limite de requisições do C2S atingido; tenta de novo no próximo ciclo")
        if r.status_code >= 400:
            raise C2SError(f"C2S respondeu {r.status_code}")
        return r.json()

    def get_lead(self, lead_id: str) -> dict:
        r = self.http.get(f"{self.base}/leads/{lead_id}")
        if r.status_code >= 400:
            raise C2SError(f"C2S respondeu {r.status_code}")
        return r.json().get("data") or {}


def get_client(transport: httpx.BaseTransport | None = None) -> C2SClient | None:
    if not settings.c2s_token:
        return None
    return C2SClient(settings.c2s_token, settings.c2s_base_url, transport)


def _s(v) -> str:
    return str(v).strip() if v not in (None, "") else ""


def to_lead_data(item: dict) -> dict | None:
    """Converte um lead do C2S no formato de entrada do Hunter. Retorna None se não houver contato."""
    at = item.get("attributes") or {}
    cust = at.get("customer") or {}
    phone = _s(cust.get("phone_global")) or _s(cust.get("phone")) or _s(cust.get("phone2"))
    email = _s(cust.get("email"))
    if not phone and not email:
        return None
    prod = at.get("product") or {}
    origin = _s((at.get("lead_source") or {}).get("name")) or _s((at.get("channel") or {}).get("name"))
    first_msgs = [m.get("body") for m in (item.get("messages") or [])
                  if isinstance(m, dict) and _s(m.get("body")) and _s(m.get("sender_type")).lower() in {"", "customer", "lead", "cliente"}]
    parts = []
    if _s(at.get("description")):
        parts.append(_s(at.get("description")))
    if first_msgs:
        parts.append(_s(first_msgs[0]))
    if prod:
        p = [_s(prod.get("description")), _s(prod.get("neighbourhood")), _s(prod.get("city"))]
        price = prod.get("price_float") or None
        desc = ", ".join(x for x in p if x)
        if desc or price:
            parts.append("Interesse no imóvel " + (f"ref. {_s(prod.get('prop_ref'))} " if _s(prod.get("prop_ref")) else "")
                         + desc + (f", valor R$ {float(price):,.0f}".replace(",", ".") if price else ""))
    seller = at.get("seller") or {}
    return {
        "external_id": _s(item.get("id")) or _s(item.get("internal_id")),
        "name": _s(cust.get("name")) or "Lead C2S",
        "phone": phone, "email": email,
        "message": ". ".join(parts)[:1500],
        "origin": origin,
        "seller_email": _s(seller.get("email")).lower(),
        "seller_name": _s(seller.get("name")),
        "status": _s((at.get("lead_status") or {}).get("alias")).lower(),
        "created_at": _s(at.get("created_at")),
        "updated_at": _s(at.get("updated_at")),
    }


def parse_dt(s: str) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo:
            from datetime import timezone
            d = d.astimezone(timezone.utc).replace(tzinfo=None)
        return d
    except ValueError:
        return None


def initial_since(now: datetime) -> datetime:
    return now - timedelta(days=settings.c2s_initial_days)
