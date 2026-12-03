"""Agente Hunter: prospecção e captação a partir de fontes autorizadas.

Fontes aceitas: formulários/landing pages próprios, Google Ads / Meta Lead Ads (webhooks oficiais),
portais e parceiros com integração autorizada, indicações, CRM e bases próprias.
NÃO há scraping de sites, compra de listas ou uso de dados obtidos irregularmente: o Hunter apenas
processa registros que chegam por esses canais, sempre com a origem registrada.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..core.audit import audit
from ..core.security import detect_injection, normalize_email, normalize_phone, sanitize_external
from ..db import utcnow
from ..models import Action, Lead, Opportunity, Property
from ..services import messaging
from ..services.matching import match
from .base import idem_key, propose

AGENT = "hunter"
AUTHORIZED_SOURCES = {"formulario_site", "landing_page", "google_ads", "meta_ads", "instagram", "whatsapp",
                      "portal_parceiro", "indicacao", "crm", "base_propria", "construtora", "api_autorizada",
                      "importacao_manual"}


def find_duplicate(session: Session, phone: str | None, email: str | None) -> Lead | None:
    conds = []
    if phone:
        conds.append(Lead.phone == phone)
    if email:
        conds.append(Lead.email == email)
    if not conds:
        return None
    return session.scalar(select(Lead).where(or_(*conds)))


def ingest_lead(session: Session, data: dict, run_id: str | None = None) -> dict:
    """Recebe lead de fonte autorizada: registra origem, deduplica, avalia relevância e define próximo passo."""
    source = data.get("source", "")
    if source not in AUTHORIZED_SOURCES:
        audit(session, AGENT, "lead_rejected", reason="fonte não autorizada", source=source)
        return {"accepted": False, "reason": f"Fonte '{source}' não está na lista de fontes autorizadas"}
    phone, email = normalize_phone(data.get("phone")), normalize_email(data.get("email"))
    if not phone and not email:
        return {"accepted": False, "reason": "Sem contato"}
    dup = find_duplicate(session, phone, email)
    note = sanitize_external(data.get("message") or "")
    if dup:
        audit(session, AGENT, "lead_duplicate", "lead", dup.id, source=source)
        result = {"accepted": True, "duplicate": True, "lead_id": dup.id}
        if note:
            from .sdr import handle_inbound
            result["inbound"] = handle_inbound(session, dup, note, channel=source, run_id=run_id)
        return result
    consent = bool(data.get("consent"))
    lead = Lead(name=sanitize_external(data.get("name") or "Sem nome", 200), phone=phone, email=email, source=source,
                lead_type=data.get("lead_type", "comprador"), consent=consent,
                consent_source=data.get("consent_text") or (source if consent else None),
                consent_at=utcnow() if consent else None, acquisition_cost=data.get("cost"),
                preferences=data.get("preferences") or {}, is_fictitious=bool(data.get("is_fictitious")))
    session.add(lead)
    session.flush()
    audit(session, AGENT, "lead_created", "lead", lead.id, source=source, consent=consent)
    result = {"accepted": True, "duplicate": False, "lead_id": lead.id}
    internal_note = sanitize_external(data.get("note") or "")
    if internal_note:
        from ..models import Interaction
        session.add(Interaction(lead_id=lead.id, direction="note", channel="interno", content=internal_note,
                                author="corretora"))
    if data.get("skip_welcome"):
        # importação em lote: não gera uma mensagem por cliente; o agente decide depois (reativação, follow-up)
        from ..services import scoring
        scoring.rescore(lead, session.scalars(select(Property)).all())
        return result
    if note:
        from .sdr import handle_inbound
        result["inbound"] = handle_inbound(session, lead, note, channel=source, run_id=run_id)
    else:
        from ..services import scoring
        scoring.rescore(lead, session.scalars(select(Property)).all())
        if consent:
            msg = (f"Olá, {messaging.first_name(lead)}! {messaging.ai_intro()} Recebemos seu contato pelo nosso "
                   f"{source.replace('_', ' ')}. Para eu te ajudar melhor: você procura imóvel para morar ou investir?")
            propose(session, agent=AGENT, action_type="reply_inbound", lead=lead, run_id=run_id,
                    objective="Primeiro retorno a lead que pediu contato", idem=("welcome",),
                    payload={"message": msg, "generated_by": "template"}, priority=70)
        else:
            propose(session, agent=AGENT, action_type="prospecting_first_contact", lead=lead, run_id=run_id,
                    objective="Primeiro contato de prospecção (sem consentimento registrado)", idem=("first",),
                    payload={"message": f"Olá, {messaging.first_name(lead)}! {messaging.ai_intro()} "
                                        "Podemos conversar sobre imóveis em Niterói? Se preferir não receber "
                                        "mensagens, responda SAIR.", "generated_by": "template"}, priority=40)
    return result


def score_listing(session: Session, listing: dict) -> dict:
    """Pontuação de oportunidade de captação (0–100): preço, localização, demanda, liquidez, qualidade."""
    nb = listing.get("neighborhood")
    price, area = listing.get("price"), listing.get("area_m2")
    parts = {}
    # Preço x referência interna (média R$/m² da carteira no bairro — dado interno, não de mercado)
    props = session.scalars(select(Property).where(Property.neighborhood == nb)).all() if nb else []
    ref = [p.price_per_m2 for p in props if p.price_per_m2]
    if price and area and ref:
        ppm = price / area
        avg = sum(ref) / len(ref)
        ratio = ppm / avg
        pts = 25 if ratio <= 0.9 else 18 if ratio <= 1.0 else 10 if ratio <= 1.1 else 3
        parts["preco"] = {"points": pts, "max": 25,
                          "why": f"R$/m² {ppm:,.0f} vs média da carteira no bairro {avg:,.0f} (n={len(ref)}; referência interna)"}
    else:
        parts["preco"] = {"points": 5, "max": 25, "why": "Sem referência interna suficiente para comparar preço"}
    # Demanda: compradores ativos interessados no bairro
    leads = session.scalars(select(Lead).where(Lead.opted_out.is_(False), Lead.lead_type != "vendedor")).all()
    demand_nb = sum(1 for lead in leads if nb in ((lead.preferences or {}).get("neighborhoods") or []))
    parts["localizacao"] = {"points": min(20, demand_nb * 4), "max": 20,
                            "why": f"{demand_nb} comprador(es) ativos com interesse em {nb}"}
    fake = Property(code="TMP", title="", neighborhood=nb or "", price=price or 0, area_m2=area or 0,
                    bedrooms=listing.get("bedrooms") or 0, parking=listing.get("parking") or 0, status="disponivel",
                    features=listing.get("features") or [], condition=listing.get("condition") or "bom")
    compatible = [lead for lead in leads if lead.preferences and match(lead.preferences, fake)["compatibility"] >= 70
                  and match(lead.preferences, fake)["criteria_considered"] >= 30]
    parts["demanda_existente"] = {"points": min(25, len(compatible) * 8), "max": 25,
                                  "why": f"{len(compatible)} comprador(es) cadastrado(s) compatível(is)"}
    days = listing.get("days_listed") or 0
    parts["liquidez"] = {"points": 15 if days >= 90 else 10 if days >= 45 else 5, "max": 15,
                         "why": f"Anunciado há {days} dias" + (" — proprietário pode aceitar parceria" if days >= 90 else "")}
    filled = sum(1 for k in ("price", "area_m2", "bedrooms", "neighborhood", "parking") if listing.get(k))
    parts["qualidade_info"] = {"points": filled * 3, "max": 15, "why": f"{filled}/5 campos essenciais informados"}
    total = sum(p["points"] for p in parts.values())
    return {"score": total, "parts": parts, "compatible_buyers": [lead.id for lead in compatible]}


def ingest_listing(session: Session, listing: dict, run_id: str | None = None) -> dict:
    """Registra anúncio vindo de fonte autorizada como oportunidade de captação."""
    source = listing.get("source", "")
    if source not in AUTHORIZED_SOURCES:
        return {"accepted": False, "reason": f"Fonte '{source}' não autorizada"}
    ref = listing.get("source_ref") or f"{listing.get('neighborhood')}-{listing.get('price')}-{listing.get('area_m2')}"
    dk = idem_key("listing", source, ref)
    existing = session.scalar(select(Opportunity).where(Opportunity.dedupe_key == dk))
    if existing:
        return {"accepted": True, "duplicate": True, "opportunity_id": existing.id}
    desc = sanitize_external(listing.get("description") or "")
    flags = detect_injection(desc)
    sc = score_listing(session, listing)
    opp = Opportunity(kind="captacao", source=source, source_ref=ref, neighborhood=listing.get("neighborhood"),
                      title=sanitize_external(listing.get("title") or f"Imóvel em {listing.get('neighborhood')}", 300),
                      data={k: v for k, v in listing.items() if k not in {"description"}} | {"description": desc,
                                                                                            "injection_flags": len(flags)},
                      score=sc["score"], score_breakdown=sc, dedupe_key=dk,
                      is_fictitious=bool(listing.get("is_fictitious")))
    session.add(opp)
    session.flush()
    audit(session, AGENT, "opportunity_created", "opportunity", opp.id, score=sc["score"], source=source)
    res = {"accepted": True, "duplicate": False, "opportunity_id": opp.id, "score": sc["score"]}
    if sc["score"] >= 50 and listing.get("owner_phone") and listing.get("direct_owner"):
        msg = messaging.captacao_message(listing.get("owner_name"), listing.get("neighborhood"),
                                         len(sc["compatible_buyers"]))
        a = propose(session, agent=AGENT, action_type="captacao_contact", run_id=run_id,
                    objective=f"Captar imóvel em {opp.neighborhood} (score {sc['score']})", idem=("capt", opp.id),
                    payload={"message": msg, "phone": normalize_phone(listing["owner_phone"]),
                             "owner_name": listing.get("owner_name"), "opportunity_id": opp.id,
                             "source_flagged": bool(flags)},
                    data_used={"score": sc}, priority=40 + sc["score"] // 3)
        if a:
            opp.status = "abordagem_proposta"
            res["action_id"] = a.id
    return res


def ingest_c2s(session: Session, item: dict, *, now=None, fresh_hours: int = 48) -> dict:
    """Lead entregue pela imobiliária via CRM C2S. O cliente pediu contato à imobiliária (portal, site,
    anúncio), por isso o consentimento é registrado com essa origem. Leads recentes passam pelo SDR
    (resposta pronta para aprovar); os antigos só são cadastrados, sem gerar mensagem."""
    from ..integrations import c2s
    from ..models import Interaction
    data = c2s.to_lead_data(item)
    if data is None:
        return {"accepted": False, "reason": "sem contato"}
    now = now or utcnow()
    ref = f"c2s:{data['external_id']}"
    lead = session.scalar(select(Lead).where(Lead.external_ref == ref)) if data["external_id"] else None
    if lead is None:
        lead = find_duplicate(session, normalize_phone(data["phone"]), normalize_email(data["email"]))
    origin = ("C2S" + (f" — {data['origin']}" if data["origin"] else ""))[:60]
    if lead is not None:  # já existe: só vincula e registra novidade, sem duplicar
        if not lead.external_ref:
            lead.external_ref = ref
        return {"accepted": True, "duplicate": True, "lead_id": lead.id}
    created = c2s.parse_dt(data["created_at"]) or now
    fresh = created >= now - timedelta(hours=fresh_hours)
    res = ingest_lead(session, {"name": data["name"], "phone": data["phone"], "email": data["email"], "source": "crm",
                                "consent": True,
                                "consent_text": f"Lead recebido da imobiliária via CRM C2S ({origin}); cliente solicitou contato",
                                "message": data["message"] if fresh else None,
                                "note": (f"Importado do C2S ({origin}). Corretor no C2S: {data['seller_name'] or '-'}. "
                                         + (f"Mensagem/interesse: {data['message']}" if data["message"] and not fresh else "")).strip(),
                                "skip_welcome": not fresh})
    if res.get("accepted") and not res.get("duplicate"):
        lead = session.get(Lead, res["lead_id"])
        lead.external_ref = ref
        lead.source = "crm:c2s"
        if not fresh and data["message"]:
            # cliente antigo: guarda as preferências do texto sem disparar resposta
            from ..services import qualification
            lead.preferences = qualification.merge_preferences(lead.preferences, qualification.extract(data["message"]))
        lead.created_at = min(lead.created_at, created)
    res["fresh"] = fresh
    return res


def sync_c2s(session: Session, client=None, max_pages: int = 6) -> dict:
    """Lê do C2S os leads atualizados desde a última sincronização (paginado, sem duplicar)."""
    from ..core import state
    from ..integrations import c2s
    client = client or c2s.get_client()
    if client is None:
        return {"configured": False}
    now = utcnow()
    st = state.get(session, "c2s_sync") if "c2s_sync" in state.DEFAULTS else {}
    since = c2s.parse_dt(st.get("last_updated") or "") or c2s.initial_since(now)
    stats = {"configured": True, "read": 0, "created": 0, "fresh": 0, "linked": 0, "skipped_other_seller": 0,
             "skipped_no_contact": 0, "since": since.isoformat(timespec="seconds")}
    newest = since
    try:
        for page in range(1, max_pages + 1):
            body = client.list_leads(since, page)
            items = body.get("data") or []
            for item in items:
                stats["read"] += 1
                data = c2s.to_lead_data(item)
                upd = c2s.parse_dt((item.get("attributes") or {}).get("updated_at") or "")
                if upd and upd > newest:
                    newest = upd
                if data is None:
                    stats["skipped_no_contact"] += 1
                    continue
                if settings_seller() and data["seller_email"] and data["seller_email"] != settings_seller():
                    stats["skipped_other_seller"] += 1
                    continue
                with session.begin_nested():
                    r = ingest_c2s(session, item, now=now)
                if r.get("accepted") and r.get("duplicate"):
                    stats["linked"] += 1
                elif r.get("accepted"):
                    stats["created"] += 1
                    stats["fresh"] += 1 if r.get("fresh") else 0
            pag = body.get("pagination") or {}
            if not items or page >= int(pag.get("total_pages") or 1):
                break
    except c2s.C2SError as e:
        stats["error"] = str(e)
    state.put(session, "c2s_sync", {"last_updated": newest.isoformat(timespec="seconds"),
                                    "last_run": now.isoformat(timespec="seconds"),
                                    "last_result": {k: v for k, v in stats.items() if k != "since"}})
    audit(session, AGENT, "c2s_sync", **{k: v for k, v in stats.items() if isinstance(v, int)})
    return stats


def settings_seller() -> str:
    from ..config import settings
    return settings.c2s_seller_email


def _ig_lead(session: Session, igsid: str, username: str | None) -> tuple[Lead, bool]:
    lead = session.scalar(select(Lead).where(Lead.instagram_id == igsid))
    if lead:
        if username and not lead.instagram_username:
            lead.instagram_username = username
        return lead, False
    name = sanitize_external(username or "Contato do Instagram", 100)
    lead = Lead(name=f"@{name}" if username else name, source="instagram", instagram_id=igsid,
                instagram_username=username, consent=True, consent_at=utcnow(),
                consent_source="Procurou a conta no Instagram (comentário/direct)")
    session.add(lead)
    session.flush()
    audit(session, AGENT, "lead_created", "lead", lead.id, source="instagram", consent=True)
    return lead, True


def ingest_instagram_comment(session: Session, account_id: str, value: dict, base_url: str) -> dict:
    """Comentário com palavra-chave → lead + direct automático (regra aprovada pela corretora)."""
    from ..core import state
    from ..integrations import instagram
    from ..models import Interaction
    frm = value.get("from") or {}
    igsid, comment_id = str(frm.get("id") or ""), str(value.get("comment_id") or value.get("id") or "")
    text = sanitize_external(value.get("text") or "", 1000)
    if not igsid or not comment_id or igsid == str(account_id):
        return {"ignored": "sem autor/comentário ou comentário da própria conta"}
    if session.scalar(select(Interaction.id).where(Interaction.external_id == f"igc:{comment_id}")):
        return {"duplicate": True}
    cfg = state.get(session, "ig_rules")
    rule = instagram.match_rule(text, cfg.get("rules") or []) if cfg.get("enabled") else None
    if rule is None:
        return {"ignored": "sem palavra-chave"}
    lead, created = _ig_lead(session, igsid, frm.get("username"))
    session.add(Interaction(lead_id=lead.id, direction="in", channel="instagram", author="lead",
                            content=f"Comentou no post: {text}", external_id=f"igc:{comment_id}",
                            flagged_injection=bool(detect_injection(text)),
                            extracted={"media_id": (value.get("media") or {}).get("id"), "keyword": rule.get("keyword")}))
    lead.last_inbound_at = lead.last_contact_at = utcnow()
    if lead.opted_out:
        return {"lead_id": lead.id, "skipped": "opt-out"}
    prop = None
    if rule.get("property_code"):
        prop = session.scalar(select(Property).where(Property.code == rule["property_code"].upper()))
        if prop and prop.id not in (lead.interested_property_ids or []):
            lead.interested_property_ids = list(lead.interested_property_ids or []) + [prop.id]
    link = f"{base_url}/imoveis" + (f"?c={prop.code}&origem=instagram_comentario" if prop and prop.published
                                     else "?origem=instagram_comentario")
    first = (frm.get("username") or "").strip() or "tudo bem"
    msg = (rule.get("message") or "").replace("{nome}", sanitize_external(first, 60)).replace("{link}", link)
    a = propose(session, agent=AGENT, action_type="instagram_private_reply", lead=lead,
                objective=f"Responder no direct quem comentou {rule.get('keyword')}", idem=("igc", comment_id),
                payload={"comment_id": comment_id, "message": msg, "channel": "instagram", "rule": rule.get("keyword")},
                priority=80)
    if a is None:
        return {"lead_id": lead.id, "duplicate_action": True}
    from ..core import state as st
    if not st.kill_switch_active(session) and a.status == "pending_approval":  # Modo 1 (Observador) não envia
        # o texto foi aprovado pela corretora ao criar a regra: envio imediato (o prazo da Meta é curto)
        a.status, a.decided_by, a.decided_at = "approved", f"regra:{rule.get('keyword')}", utcnow()
        a.decision_note = "Regra de palavra-chave configurada pela corretora"
    if a.status == "approved":
        from .executor import execute
        execute(session, a)
    return {"lead_id": lead.id, "created": created, "action_id": a.id, "status": a.status}


def ingest_instagram_message(session: Session, account_id: str, msg: dict) -> dict:
    """Direct recebido → lead + SDR (resposta proposta pelo canal Instagram, dentro da janela de 24 h)."""
    from ..models import Interaction
    sender = str((msg.get("sender") or {}).get("id") or "")
    m = msg.get("message") or {}
    mid, text = m.get("mid"), (m.get("text") or "").strip()
    if not mid:
        return {"ignored": "sem mensagem"}
    if m.get("is_echo") or sender == str(account_id):
        # mensagem enviada pela própria conta (ex.: a corretora respondeu pelo app do Instagram)
        recipient = str((msg.get("recipient") or {}).get("id") or "")
        lead = session.scalar(select(Lead).where(Lead.instagram_id == recipient))
        if lead and text and not session.scalar(select(Interaction.id).where(Interaction.external_id == f"ig:{mid}")):
            session.add(Interaction(lead_id=lead.id, direction="out", channel="instagram", author="corretora",
                                    content=text, external_id=f"ig:{mid}"))
            lead.last_outbound_at = lead.last_contact_at = utcnow()
        return {"echo": True}
    if not text:
        return {"ignored": "mensagem sem texto (foto/áudio)"}
    lead, _ = _ig_lead(session, sender, None)
    from .sdr import handle_inbound
    res = handle_inbound(session, lead, text, channel="instagram", external_id=f"ig:{mid}")
    auto_reply_instagram(session, lead, res)
    return res


def auto_reply_instagram(session: Session, lead: Lead, res: dict) -> list[str]:
    """Se a corretora ligou "responder directs sozinho", envia na hora a resposta de qualificação
    (com links dos imóveis compatíveis). Visitas, propostas e casos suspeitos continuam para aprovação."""
    from ..config import settings
    from ..core import state
    from .executor import execute
    cfg = state.get(session, "ig_rules")
    if not cfg.get("auto_reply_dm") or state.kill_switch_active(session) or res.get("injection_flags") \
            or res.get("opt_out") or res.get("duplicate"):
        return []
    sent = []
    for aid in res.get("actions") or []:
        a = session.get(Action, aid)
        if not a or a.action_type != "reply_inbound" or (a.payload or {}).get("channel") != "instagram":
            continue
        if a.status != "pending_approval" or any("injection" in n for n in (a.risk_notes or [])):
            continue  # Modo 1 deixa "recorded"; bloqueadas ficam como estão
        payload = dict(a.payload)
        links = []
        for pid in payload.get("property_ids") or []:
            p = session.get(Property, pid)
            if p and p.published and settings.public_url:
                links.append(f"{p.code}: {settings.public_url}/imoveis?c={p.code}&origem=instagram_direct")
        if links:
            payload["message"] = payload["message"] + "\nFotos e detalhes:\n" + "\n".join(links)
            a.payload = payload
        a.status, a.decided_by, a.decided_at = "approved", "auto:instagram_dm", utcnow()
        a.decision_note = "Resposta automática de directs ligada pela corretora"
        execute(session, a)
        sent.append(a.id)
    return sent


def ingest_seller(session: Session, data: dict) -> dict:
    """Proprietário que quer vender (página pública "Quer vender seu imóvel?"): vira lead vendedor +
    oportunidade de captação pontuada (quantos compradores da base procuram esse perfil)."""
    phone, email = normalize_phone(data.get("phone")), normalize_email(data.get("email"))
    if not phone:
        return {"accepted": False, "reason": "Sem telefone"}
    listing = {"source": "formulario_site", "source_ref": f"vender-{phone}-{data.get('neighborhood')}-{data.get('bedrooms')}",
               "neighborhood": data.get("neighborhood"), "price": data.get("price"), "area_m2": data.get("area_m2"),
               "bedrooms": data.get("bedrooms"), "parking": data.get("parking"), "title":
               f"{(data.get('property_type') or 'Imóvel').capitalize()} de proprietário em {data.get('neighborhood') or 'Niterói'}",
               "description": data.get("details") or ""}
    sc = score_listing(session, listing)
    lead = find_duplicate(session, phone, email)
    if lead is None:
        lead = Lead(name=sanitize_external(data.get("name") or "Proprietário", 200), phone=phone, email=email,
                    source="formulario_site", lead_type="vendedor", consent=True,
                    consent_source=data.get("consent_text"), consent_at=utcnow(), stage="novo_lead")
        session.add(lead)
        session.flush()
    n = len(sc["compatible_buyers"])
    lead.next_action = (f"Ligar para proprietário: quer vender em {data.get('neighborhood') or 'Niterói'}"
                        + (f" — {n} comprador(es) compatível(is) na base" if n else ""))
    lead.next_action_due = utcnow()
    from ..models import Interaction
    session.add(Interaction(lead_id=lead.id, direction="in", channel="formulario_site", author="lead",
                            content=sanitize_external(
                                f"Quero vender: {listing['title']}. Quartos: {data.get('bedrooms') or '-'}; "
                                f"área: {data.get('area_m2') or '-'} m²; valor pretendido: {data.get('price') or '-'}. "
                                f"{data.get('details') or ''}"),
                            flagged_injection=bool(detect_injection(data.get("details") or ""))))
    lead.last_inbound_at = lead.last_contact_at = utcnow()
    dk = idem_key("listing", "formulario_site", listing["source_ref"])
    opp = session.scalar(select(Opportunity).where(Opportunity.dedupe_key == dk))
    if opp is None:
        opp = Opportunity(kind="captacao", source="formulario_site", source_ref=listing["source_ref"],
                          neighborhood=listing["neighborhood"], title=listing["title"], lead_id=lead.id,
                          data={k: v for k, v in listing.items()}, score=sc["score"], score_breakdown=sc,
                          dedupe_key=dk, status="em_analise")
        session.add(opp)
        session.flush()
    audit(session, AGENT, "seller_lead", "lead", lead.id, opportunity=opp.id, score=sc["score"])
    return {"accepted": True, "lead_id": lead.id, "opportunity_id": opp.id, "compatible_buyers": n}


def materialize_owner_lead(session: Session, action: Action) -> Lead:
    p = action.payload
    lead = find_duplicate(session, p.get("phone"), None)
    if lead is None:
        lead = Lead(name=p.get("owner_name") or "Proprietário", phone=p.get("phone"), lead_type="vendedor",
                    source="captacao", stage="primeiro_contato")
        session.add(lead)
        session.flush()
    action.lead_id = lead.id
    opp = session.get(Opportunity, p.get("opportunity_id"))
    if opp:
        opp.lead_id = lead.id
    return lead


def captacao_opportunities(session: Session, neighborhood: str | None = None, limit: int = 10) -> list[dict]:
    q = select(Opportunity).where(Opportunity.kind == "captacao")
    if neighborhood:
        q = q.where(Opportunity.neighborhood == neighborhood)
    rows = session.scalars(q.order_by(Opportunity.score.desc()).limit(limit)).all()
    return [{"id": o.id, "title": o.title, "neighborhood": o.neighborhood, "score": o.score, "status": o.status,
             "source": o.source, "breakdown": o.score_breakdown.get("parts"), "is_fictitious": o.is_fictitious}
            for o in rows]


def stale_leads_for_reactivation(session: Session, days: int = 60) -> list[Lead]:
    lim = utcnow() - timedelta(days=days)
    return session.scalars(select(Lead).where(
        Lead.opted_out.is_(False), Lead.consent.is_(True), Lead.stage.in_(["nutricao", "oportunidade_perdida"]),
        Lead.last_contact_at < lim)).all()
