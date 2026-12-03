"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const brl = (v) => (v == null ? "—" : Number(v).toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 }));
const dt = (s) => (s ? new Date(s + (/[Z+]/.test(s.slice(-6)) ? "" : "Z")).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—");
const ago = (s) => { if (!s) return "nunca"; const d = (Date.now() - new Date(s + "Z")) / 864e5; return d < 1 ? "hoje" : d < 2 ? "ontem" : `há ${Math.floor(d)} dias`; };

let STAGES = {}, ME = null;
const TEMP = { prioritario: "Prioritário", quente: "Quente", morno: "Morno", frio: "Frio" };
const STATUS = { pending_approval: "aguardando aprovação", approved: "aprovada", executed: "executada", blocked: "bloqueada", rejected: "rejeitada", failed: "falhou", recorded: "recomendação", done: "concluído", done_with_errors: "concluído com erros", aborted: "abortado", running: "em execução" };
const PARTS = { intencao: "Intenção", financeiro: "Compat. financeira", urgencia: "Urgência", engajamento: "Engajamento", carteira: "Compat. com a carteira" };
const MODES = { 1: ["Observador", "Analisa e recomenda. Nenhuma ação externa."], 2: ["Copiloto (padrão)", "Prepara mensagens e tarefas para sua aprovação."], 3: ["Semiautônomo", "Executa só os tipos pré-autorizados; o resto pede aprovação."], 4: ["Autonomia supervisionada", "Executa rotinas autorizadas com auditoria. Ações críticas sempre pedem aprovação."] };
const TITLES = { links: "Links de captação", home: "Início", approvals: "Aprovar ações", leads: "Clientes", command: "Assistente", more: "Mais", properties: "Imóveis", visits: "Visitas", market: "Mercado e captação", runs: "Execuções", settings: "Configurações" };
const st = (s) => STATUS[s] || s;
const canOperate = () => ME && ME.role !== "assistente";
const applyRole = () => $$(".op-only").forEach((el) => el.classList.toggle("hidden", !canOperate()));

// ---------------------------------------------------------------- API
async function api(path, opts = {}) {
  const r = await fetch("/api" + path, { method: opts.method || "GET", credentials: "same-origin",
    headers: opts.body ? { "Content-Type": "application/json" } : {}, body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (r.status === 401 && !path.startsWith("/auth/login")) { showLogin(); throw new Error("Sessão expirada. Entre novamente."); }
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch {} throw new Error(typeof m === "string" ? m : JSON.stringify(m)); }
  return r.json();
}
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.remove("hidden"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.add("hidden"), 3500); }

// ---------------------------------------------------------------- login
function showLogin() { $("#app").classList.add("hidden"); $("#sheet").classList.add("hidden"); $("#login").classList.remove("hidden"); }
$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault(); $("#loginErr").textContent = "";
  try { const r = await api("/auth/login", { method: "POST", body: { email: $("#loginEmail").value, password: $("#loginPass").value } }); $("#loginPass").value = ""; ME = r.user; await start(); }
  catch (err) { $("#loginErr").textContent = err.message; }
});
$("#logoutBtn").addEventListener("click", async () => { await fetch("/api/auth/logout", { method: "POST" }); ME = null; showLogin(); });

// ---------------------------------------------------------------- navegação
const LOADERS = { links: loadLinks, home: loadHome, approvals: loadActions, leads: loadLeads, command: () => {}, more: () => {}, properties: loadProps, visits: loadVisits, market: loadMarket, runs: loadRuns, settings: loadSettings };
function go(view, push = true) {
  $$(".view").forEach((v) => v.classList.toggle("on", v.id === view));
  const tab = ["home", "approvals", "leads", "command"].includes(view) ? view : "more";
  $$("#nav button").forEach((b) => b.classList.toggle("on", b.dataset.go === tab));
  $("#pageTitle").textContent = TITLES[view] || "";
  if (push) history.pushState({ view }, "", "#" + view);
  window.scrollTo(0, 0);
  Promise.resolve(LOADERS[view]?.()).catch((e) => toast(e.message));
}
document.addEventListener("click", (e) => { const b = e.target.closest("[data-go]"); if (b) go(b.dataset.go); });
window.addEventListener("popstate", (e) => { if (!$("#sheet").classList.contains("hidden")) { closeSheet(false); return; } go(e.state?.view || "home", false); });
function openSheet(html) { $("#sheetBody").innerHTML = html; $("#sheet").classList.remove("hidden"); $("#sheet").scrollTop = 0; history.pushState({ sheet: 1 }, "", location.hash); }
function closeSheet(back = true) { $("#sheet").classList.add("hidden"); if (back) history.back(); }
$("#sheetClose").addEventListener("click", () => closeSheet());

// ---------------------------------------------------------------- status
async function loadStatus() {
  const h = await api("/status");
  $("#modeBadge").textContent = `Modo ${h.mode}`;
  $("#modeBadge").className = "badge" + (h.kill_switch.active ? " danger" : "");
  $("#killBanner").classList.toggle("hidden", !h.kill_switch.active);
  return h;
}
async function refreshPending() {
  const n = (await api("/actions?status=pending_approval&limit=500")).length;
  $("#pendingCount").textContent = n > 99 ? "99+" : n; $("#pendingCount").classList.toggle("hidden", !n);
}

// ---------------------------------------------------------------- início
function bars(el, rows, label, value, max, fmt = (v) => v) {
  const m = max ?? Math.max(1, ...rows.map(value));
  el.innerHTML = rows.length ? rows.map((r) => `<div class="bar-row"><span>${esc(label(r))}</span><div class="bar"><i style="width:${(100 * value(r)) / m}%"></i></div><span class="num">${fmt(value(r), r)}</span></div>`).join("") : '<p class="muted small">Sem dados.</p>';
}
// Computador (mouse): abre direto o WhatsApp Web, sempre na mesma aba ("whatsapp").
// Celular (toque): abre o aplicativo do WhatsApp.
const IS_DESKTOP = !window.matchMedia("(pointer: coarse)").matches;
const WA_TARGET = IS_DESKTOP ? "whatsapp" : "_blank";
function waHref(phone, text) {
  const t = text ? encodeURIComponent(text) : "";
  if (IS_DESKTOP) return `https://web.whatsapp.com/send?phone=${phone}` + (t ? `&text=${t}` : "");
  return `https://wa.me/${phone}` + (t ? `?text=${t}` : "");
}
async function loadToday() {
  const t = await api("/today");
  const leadRow = (l) => `<div class="item tap" data-lead="${l.id}"><div class="head"><b>${esc(l.name)}</b><span class="score small t-${l.temperature}">${l.score}</span></div><div class="meta"><span>${esc(l.source.replace(/_/g, " "))}</span><span>${esc(STAGES[l.stage] || l.stage)}</span><span>${ago(l.created_at)}</span></div><div class="pref">${prefTags(l.preferences)}</div></div>`;
  let h = `<div class="card today"><h3>📌 Hoje</h3>`;
  h += t.pending_messages ? `<button class="primary big block" data-go="approvals">💬 ${t.pending_messages} mensagem(ns) pronta(s) para enviar</button>` : `<p class="small muted">Nenhuma mensagem esperando você.</p>`;
  if (t.new_leads.length) h += `<h3>🆕 Novos leads (48h)</h3>` + t.new_leads.slice(0, 6).map(leadRow).join("");
  if (t.sellers.length) h += `<h3>🏷️ Proprietários querendo vender</h3>` + t.sellers.slice(0, 5).map((o) => `<div class="item ${o.lead_id ? "tap" : ""}" ${o.lead_id ? `data-lead="${o.lead_id}"` : ""}><b>${esc(o.title)}</b><div class="meta"><span>${o.compatible_buyers} comprador(es) compatível(is)</span><span>nota ${o.score}</span><span>${esc(o.source)}</span></div></div>`).join("");
  if (t.hot_without_contact.length) h += `<h3>🔥 Quentes sem contato há 3+ dias</h3>` + t.hot_without_contact.slice(0, 5).map(leadRow).join("");
  if (t.due.length) h += `<h3>⏰ Acompanhar hoje</h3>` + t.due.slice(0, 5).map((x) => `<div class="item tap" data-lead="${x.lead_id}"><b>${esc(x.name)}</b><div class="meta"><span>${esc(STAGES[x.stage] || x.stage)}</span><span>${esc((x.triggers || []).join(", ") || x.next_action || "")}</span></div></div>`).join("");
  if (!t.published_count) h += `<div class="note">Nenhum imóvel na vitrine pública. Em <b>Imóveis</b>, toque em "Publicar na vitrine" para começar a receber interessados.</div>`;
  h += `<button class="block" data-go="links" style="width:100%;margin-top:8px">🔗 Links para divulgar e captar clientes</button></div>`;
  $("#today").innerHTML = h;
  $$("#today [data-lead]").forEach((el) => el.addEventListener("click", () => openLead(el.dataset.lead)));
}
async function loadHome() {
  loadOnboarding().catch(() => {});
  loadToday().catch((e) => toast(e.message));
  const [d, b] = await Promise.all([api("/dashboard"), api("/analysis/bottlenecks")]);
  $("#fict").classList.toggle("hidden", !d.has_fictitious_data);
  const k = d.kpis;
  const items = [["Ações pendentes", k.acoes_pendentes, "approvals"], ["Prioritários", k.leads_prioritarios, "leads"], ["Quentes", k.leads_quentes, "leads"], ["Leads captados", k.leads_captados], ["Qualificados", k.leads_qualificados], ["Visitas agendadas", k.visitas_agendadas, "visits"], ["Visitas realizadas", k.visitas_realizadas], ["Propostas", k.propostas_enviadas], ["Vendas", k.vendas_concluidas], ["VGV", brl(k.vgv)], ["Comissões previstas", brl(k.comissoes_previstas)], ["1ª resposta (média)", k.tempo_medio_resposta_min == null ? "—" : k.tempo_medio_resposta_min + " min"], ["Custo por lead", k.custo_por_lead == null ? "—" : brl(k.custo_por_lead)], ["Custo por qualificado", k.custo_por_oportunidade_qualificada == null ? "—" : brl(k.custo_por_oportunidade_qualificada)]];
  $("#kpis").innerHTML = items.map(([l, v, g]) => `<div class="kpi" ${g ? `data-go="${g}" role="button"` : ""}><div class="l">${l}</div><div class="v">${esc(v)}</div></div>`).join("");
  bars($("#funnel"), d.funnel, (r) => r.label, (r) => r.reached, d.funnel[0].reached || 1, (v, r) => `${v}${r.conversion_to_next != null ? " · " + r.conversion_to_next + "%" : ""}`);
  bars($("#sources"), d.sources, (r) => r.source.replace(/_/g, " "), (r) => r.qualified, null, (v, r) => `${v}/${r.leads}`);
  bars($("#losses"), d.loss_reasons, (r) => r.reason, (r) => r.count);
  bars($("#topProps"), d.top_properties, (r) => `${r.code} · ${r.neighborhood}`, (r) => r.interested_leads);
  $("#reactivation").innerHTML = d.reactivation.length ? `<p class="small muted">${d.reactivation_count} lead(s) com consentimento e mais de 60 dias sem contato. Peça ao Assistente: “reativar clientes antigos”.</p>` + d.reactivation.slice(0, 6).map((r) => `<div class="small">${esc(r.name)}: ${r.last_contact_days} dias</div>`).join("") : '<p class="muted small">Nenhum.</p>';
  $("#bottlenecks").innerHTML = `<ul>${b.findings.map((f) => `<li>${esc(f)}</li>`).join("")}</ul><b class="small">Recomendações</b><ul class="small">${b.recommendations.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>`;
  $("#runCycle").classList.toggle("hidden", !canOperate());
}
$("#runCycle").addEventListener("click", async (e) => {
  e.target.disabled = true; e.target.textContent = "Executando…";
  try { const r = await api("/agent/cycle", { method: "POST" }); toast(r.status === "aborted" ? "Ciclo abortado: interrupção emergencial ativa." : `${r.summary?.acoes_criadas ?? 0} nova(s) ação(ões). ${r.summary?.pendentes_aprovacao ?? 0} aguardando você.`); await loadHome(); await refreshPending(); }
  catch (err) { toast(err.message); } finally { e.target.disabled = false; e.target.textContent = "▶ Executar ciclo do agente"; }
});

// ---------------------------------------------------------------- aprovações
let actionStatus = "pending_approval";
$("#actionSeg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; actionStatus = b.dataset.st; $$("#actionSeg button").forEach((x) => x.classList.toggle("on", x === b)); loadActions(); });
async function loadActions() {
  const rows = await api(`/actions?status=${actionStatus}&limit=200`);
  $("#actionsList").innerHTML = rows.length ? rows.map(actionCard).join("") : `<div class="card center muted">${actionStatus === "pending_approval" ? "Tudo em dia. Nenhuma ação aguardando aprovação." : "Nada aqui."}</div>`;
  rows.forEach((a) => {
    const el = document.getElementById("a-" + a.id); if (!el) return;
    el.querySelector(".approve")?.addEventListener("click", () => decide(a, "approve", el));
    el.querySelector("a.wa")?.addEventListener("click", (ev) => {
      const ta = el.querySelector("textarea.edit");
      ev.currentTarget.href = waHref(a.wa_phone, ta ? ta.value : a.payload?.message); // usa o texto editado
      setTimeout(() => decide(a, "approve", el), 300); // registra como enviada
    });
    el.querySelector(".reject")?.addEventListener("click", () => decide(a, "reject", el));
    el.querySelector(".lead-link")?.addEventListener("click", (ev) => { ev.preventDefault(); openLead(a.lead_id); });
  });
  if (actionStatus === "pending_approval") { $("#pendingCount").textContent = rows.length; $("#pendingCount").classList.toggle("hidden", !rows.length); }
}
function actionCard(a) {
  const msg = a.payload?.message, draft = a.payload?.draft;
  const editable = (a.status === "pending_approval" || a.status === "recorded") && canOperate();
  return `<div class="item" id="a-${a.id}">
    <div class="head"><b>${esc(a.type_label)}</b><span class="badge">${esc(st(a.status))}</span></div>
    <div class="meta">${a.lead_name ? `<a href="#" class="lead-link">${esc(a.lead_name)}</a>` : ""}<span>${dt(a.created_at)}</span><span>agente ${esc(a.agent)}</span></div>
    <div><b>Objetivo:</b> ${esc(a.objective)}</div>
    ${(a.risk_notes || []).map((r) => `<div class="risk">⚠ ${esc(r)}</div>`).join("")}
    ${a.error ? `<div class="err">${esc(a.error)}</div>` : ""}
    ${msg != null ? (editable ? `<textarea class="edit" aria-label="Mensagem">${esc(msg)}</textarea>` : `<div class="msg">${esc(msg)}</div>`) : ""}
    ${draft ? `<div class="msg">${esc(draft)}</div>` : ""}
    ${a.payload?.items ? `<details><summary>${a.payload.items.length} mensagem(ns) na campanha</summary>${a.payload.items.map((i) => `<div class="msg">${esc(i.message)}</div>`).join("")}</details>` : ""}
    <details><summary>Por que o agente sugeriu isto?</summary><div class="small">${esc(a.decision_note || "")}<br>Permissão: ${esc(a.permission_required)} · texto: ${esc(a.payload?.generated_by || "—")}</div>${a.data_used && Object.keys(a.data_used).length ? `<pre>${esc(JSON.stringify(a.data_used, null, 2))}</pre>` : ""}</details>
    ${a.result && Object.keys(a.result).length ? `<details><summary>Resultado</summary><pre>${esc(JSON.stringify(a.result, null, 2))}</pre></details>` : ""}
    ${editable && a.wa_phone && msg != null ? `<a class="btn primary block wa" href="${waHref(a.wa_phone, msg)}" target="${WA_TARGET}" rel="noopener">📲 ${IS_DESKTOP ? "Enviar pelo WhatsApp Web" : "Enviar no WhatsApp"}</a><div class="actions-row"><button class="reject">Rejeitar</button><button class="approve">Já enviei / aprovar</button></div>` : editable ? `<div class="actions-row"><button class="reject">Rejeitar</button><button class="primary approve">${msg != null ? "Aprovar e enviar" : "Aprovar"}</button></div>` : ""}
  </div>`;
}
async function decide(a, decision, el) {
  const ta = el.querySelector("textarea.edit");
  const body = { decision };
  if (ta && decision === "approve" && ta.value !== ta.defaultValue) body.edited_message = ta.value;
  if (decision === "reject") { const n = prompt("Motivo da rejeição (opcional):"); if (n === null) return; body.note = n || null; }
  $$("button", el).forEach((b) => (b.disabled = true));
  try { const r = await api(`/actions/${a.id}/decision`, { method: "POST", body }); toast(`Ação ${st(r.status)}${r.error ? ": " + r.error : ""}`); el.remove(); refreshPending(); }
  catch (e) { toast(e.message); $$("button", el).forEach((b) => (b.disabled = false)); }
}

// ---------------------------------------------------------------- leads
let tempFilter = "";
$("#tempSeg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; tempFilter = b.dataset.t; $$("#tempSeg button").forEach((x) => x.classList.toggle("on", x === b)); loadLeads(); });
let _deb; $("#leadSearch").addEventListener("input", () => { clearTimeout(_deb); _deb = setTimeout(loadLeads, 300); });
$("#leadStage").addEventListener("change", loadLeads);
function prefTags(p = {}) {
  const b = [];
  if (p.neighborhoods?.length) b.push(...p.neighborhoods.slice(0, 3));
  if (p.bedrooms) b.push(p.bedrooms + " quartos");
  if (p.budget_max) b.push("até " + brl(p.budget_max));
  if (p.financing) b.push(p.financing.replace(/_/g, " "));
  if (p.timeline_months) b.push(p.timeline_months + " meses");
  return b.map((x) => `<span class="tag">${esc(x)}</span>`).join("");
}
async function loadLeads() {
  const p = new URLSearchParams();
  if ($("#leadSearch").value) p.set("q", $("#leadSearch").value);
  if ($("#leadStage").value) p.set("stage", $("#leadStage").value);
  if (tempFilter) p.set("temperature", tempFilter);
  const rows = await api("/leads?" + p);
  $("#leadsList").innerHTML = rows.length ? rows.map((l) => `<div class="item tap" data-lead="${l.id}">
      <div class="head"><div><b>${esc(l.name)}</b>${l.opted_out ? ' <span class="badge danger">não contatar</span>' : ""}<div class="meta"><span>${esc(STAGES[l.stage] || l.stage)}</span><span>${esc(l.source.replace(/_/g, " "))}</span><span>contato ${ago(l.last_contact_at)}</span></div></div>
      <div class="center"><div class="score t-${l.temperature}">${l.score}</div><div class="small t-${l.temperature}">${TEMP[l.temperature]}</div></div></div>
      <div class="pref">${prefTags(l.preferences)}</div></div>`).join("") : '<div class="card center muted">Nenhum lead encontrado.</div>';
  $$("[data-lead]").forEach((el) => el.addEventListener("click", () => openLead(el.dataset.lead)));
}
async function openLead(id) {
  const l = await api("/leads/" + id);
  const parts = l.score_breakdown?.parts || {};
  openSheet(`
    <h1>${esc(l.name)}</h1>
    <div class="meta muted small">${l.is_fictitious ? '<span class="badge warn">fictício</span> ' : ""}${esc(l.phone)} · ${esc(l.email)} · ${esc(l.source)}<br>Consentimento: ${l.consent ? "sim (" + esc(l.consent_source || "") + ")" : "não registrado"}${l.opted_out ? ' · <b class="err">pediu para não ser contatado</b>' : ""}</div>
    ${l.instagram_username ? `<a class="btn block" href="https://ig.me/m/${encodeURIComponent(l.instagram_username)}" target="_blank" rel="noopener" style="margin-bottom:8px">📸 Abrir direct de @${esc(l.instagram_username)}</a>` : ""}
    ${l.wa_phone ? `<a class="btn primary block" href="${waHref(l.wa_phone)}" target="${WA_TARGET}" rel="noopener" style="margin-bottom:12px">📲 Abrir conversa no WhatsApp</a>` : ""}
    <div class="card"><span class="score t-${l.temperature}">${l.score}/100</span> <b class="t-${l.temperature}">${esc(l.score_breakdown?.label || "")}</b><div class="small">Etapa: <b>${esc(STAGES[l.stage] || l.stage)}</b>${l.lost_reason && l.stage === "oportunidade_perdida" ? ` · motivo: ${esc(l.lost_reason)}` : ""}</div>
      ${l.next_action ? `<div class="small">Próxima ação: <b>${esc(l.next_action)}</b>${l.next_action_due ? " · " + dt(l.next_action_due) : ""}</div>` : ""}
      <details><summary>Como a nota foi calculada</summary><div class="parts">${Object.entries(parts).map(([k, v]) => `<div class="part"><b>${esc(PARTS[k] || k)}</b> ${v.points}/${v.max}<br>${v.why.map(esc).join("<br>")}</div>`).join("")}</div><p class="small muted">${esc(l.score_breakdown?.policy || "")}</p></details></div>
    <h3>O que o cliente procura</h3><div class="pref">${prefTags(l.preferences) || '<span class="muted small">Ainda sem informações.</span>'}</div>
    ${l.objections?.length ? `<p class="small"><b>Objeções:</b> ${l.objections.map((o) => esc(o.replace(/_/g, " "))).join(", ")}</p>` : ""}
    <h3>Imóveis recomendados</h3>
    ${l.matches.length ? l.matches.map((m) => `<div class="item"><div class="head"><b>${esc(m.code)} · ${esc(m.neighborhood)}</b><span class="badge ${m.compatibility >= 75 ? "ok" : ""}">${m.compatibility}%</span></div><div class="small">${esc(m.title)}: <b>${esc(m.price_fmt)}</b></div><div class="small">${m.reasons.map((r) => "✓ " + esc(r)).join("<br>")}</div>${m.attention.length ? `<div class="risk small">${m.attention.map((r) => "⚠ " + esc(r)).join("<br>")}</div>` : ""}${m.differences.length ? `<div class="small muted">${m.differences.map((r) => "≠ " + esc(r)).join("<br>")}</div>` : ""}<div class="small muted">${m.extra_costs.map(esc).join(" · ")}</div><div class="small"><b>Próximo passo:</b> ${esc(m.next_action)}</div></div>`).join("") : '<p class="muted small">Nenhum imóvel compatível (≥40%).</p>'}
    <h3>Conversa</h3><div class="chat">${l.interactions.map((i) => `<div class="bubble ${i.direction}">${esc(i.content)}${i.flagged_injection ? '<br><span class="risk">⚠ possível tentativa de manipulação, tratada como texto</span>' : ""}<small>${esc(i.author)} · ${dt(i.created_at)}</small></div>`).join("") || '<p class="muted small">Sem mensagens.</p>'}</div>
    ${canOperate() ? `<div class="card"><h3>Registrar mensagem recebida</h3><p class="small muted">Use para lançar o que o cliente respondeu por outro canal (ou para testar o SDR).</p><form id="simForm" class="stack"><textarea id="simText" placeholder="Ex.: Quero 3 quartos em Icaraí até 900 mil, financiamento, 3 meses"></textarea><button class="primary">Enviar ao agente</button></form></div>` : ""}
    <div id="leadManage"></div>
    <h3>Histórico de ações</h3>${l.actions.map((a) => `<div class="small">${dt(a.created_at)} · <b>${esc(a.type_label)}</b> · ${esc(st(a.status))}</div>`).join("") || '<p class="muted small">Nenhuma.</p>'}`);
  if (canOperate()) renderLeadManage(l);
  $("#simForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try { const r = await api(`/leads/${id}/inbound`, { method: "POST", body: { text: $("#simText").value } }); toast(r.opt_out ? "Pedido de não contato registrado." : `Nota ${r.score?.old} → ${r.score?.new}. ${r.actions.length} ação(ões) sugerida(s).`); history.back(); setTimeout(() => openLead(id), 50); refreshPending(); }
    catch (err) { toast(err.message); }
  });
}

// ---------------------------------------------------------------- imóveis / visitas
async function loadProps() {
  const rows = await api("/properties");
  $("#propsList").innerHTML = rows.map((p) => `<div class="item">${p.photos?.length ? `<img class="thumb" src="/api/public/photos/${p.photos[0]}" alt="" loading="lazy">` : ""}<div class="head"><b>${esc(p.code)} · ${esc(p.neighborhood)}</b><span class="badge ${p.status === "disponivel" ? "ok" : "warn"}">${esc(p.status)}</span></div>
    <div class="small">${esc(p.title)}</div><div class="meta"><span>${p.bedrooms} quartos</span><span>${p.parking} vaga(s)</span><span>${p.area_m2} m²</span><span>${esc(p.condition.replace(/_/g, " "))}</span></div>
    <div><b>${brl(p.price)}</b> <span class="small muted">${brl(p.price_per_m2)}/m²</span>${p.price_history.length > 1 ? ' <span class="badge ok">preço reduzido</span>' : ""}</div>
    ${p.published ? '<div class="small" style="color:var(--ok);margin-top:6px">● Publicado na vitrine</div>' : ""}
    <button class="block buyers" data-code="${esc(p.code)}" style="margin-top:10px;width:100%">Ver compradores compatíveis</button>
    ${canOperate() ? `<button class="block primary" data-divulgar="${p.id}" style="margin-top:8px;width:100%">📣 Divulgar</button><button class="block" data-edit="${p.id}" style="margin-top:8px;width:100%">✏️ Editar (fotos, preço, status, dados)</button>` : ""}
    ${canOperate() && p.status === "disponivel" ? `<div class="actions-row"><button data-notify="${p.id}">💬 Avisar compatíveis</button><button data-pub="${p.id}" data-on="${p.published ? 0 : 1}">${p.published ? "Tirar da vitrine" : "Publicar na vitrine"}</button></div>${p.published ? `<button class="block" data-share="${esc(p.code)}" style="margin-top:8px;width:100%">🔗 Compartilhar anúncio</button>` : ""}` : ""}</div>`).join("") || '<div class="card center muted">Nenhum imóvel cadastrado. Toque em “Novo imóvel”.</div>';
  $$("[data-divulgar]").forEach((b) => b.addEventListener("click", () => divulgarSheet(rows.find((x) => x.id === b.dataset.divulgar))));
  $$("[data-edit]").forEach((b) => b.addEventListener("click", () => editPropSheet(rows.find((x) => x.id === b.dataset.edit))));
  $$("[data-pub]").forEach((b) => b.addEventListener("click", async () => { try { await api(`/properties/${b.dataset.pub}/publish`, { method: "POST", body: { published: b.dataset.on === "1" } }); toast(b.dataset.on === "1" ? "Publicado na vitrine" : "Removido da vitrine"); loadProps(); } catch (e) { toast(e.message); } }));
  $$("[data-notify]").forEach((b) => b.addEventListener("click", async () => { b.disabled = true; try { const r = await api(`/properties/${b.dataset.notify}/notify-buyers`, { method: "POST" }); toast(r.created ? `${r.created} mensagem(ns) prontas em “Aprovar”.` : "Nenhum comprador novo para avisar (já avisados, sem compatíveis ou com limite de contato)."); refreshPending(); } catch (e) { toast(e.message); } b.disabled = false; }));
  $$("[data-share]").forEach((b) => b.addEventListener("click", () => shareLink(location.origin + "/imoveis?c=" + encodeURIComponent(b.dataset.share), "Imóvel à venda em Niterói")));
  $$("button.buyers").forEach((b) => b.addEventListener("click", async () => {
    const list = await api(`/properties/${b.dataset.code}/buyers`);
    openSheet(`<h1>Compradores para ${esc(b.dataset.code)}</h1>` + (list.length ? list.map((x) => `<div class="item tap" data-lead="${x.lead_id}"><div class="head"><b>${esc(x.lead_name)}</b><span class="badge ok">${x.compatibility}%</span></div><div class="meta"><span>nota ${x.score}</span><span>${esc(STAGES[x.stage] || x.stage)}</span></div><div class="small">${x.reasons.map((r) => "✓ " + esc(r)).join("<br>")}</div><div class="small muted">${x.differences.map((r) => "≠ " + esc(r)).join("<br>")}</div></div>`).join("") : '<p class="muted">Nenhum comprador com compatibilidade de 60% ou mais.</p>'));
    $$("#sheetBody [data-lead]").forEach((el) => el.addEventListener("click", () => { history.back(); setTimeout(() => openLead(el.dataset.lead), 50); }));
  }));
}
async function loadVisits() {
  const rows = await api("/visits");
  $("#visitsList").innerHTML = rows.length ? rows.map((v) => `<div class="item"><div class="head"><b>${dt(v.when)}</b><span class="badge">${esc(v.status)}</span></div><div>${esc(v.lead)}</div><div class="meta"><span>${esc(v.property)}</span><span>${esc(v.neighborhood)}</span></div>
    ${v.status === "agendada" && canOperate() ? `<div class="actions-row"><button data-v="${v.id}" data-s="cancelada">Cancelar</button><button class="primary" data-v="${v.id}" data-s="realizada">Marcar realizada</button></div>` : ""}</div>`).join("") : '<div class="card center muted">Nenhuma visita.</div>';
  $$("#visitsList [data-v]").forEach((b) => b.addEventListener("click", async () => { try { await api(`/visits/${b.dataset.v}/status`, { method: "POST", body: { status: b.dataset.s } }); toast("Visita atualizada"); loadVisits(); } catch (e) { toast(e.message); } }));
}

// ---------------------------------------------------------------- mercado
async function loadMarket() {
  renderMarketForm();
  const [m, o] = await Promise.all([api("/market"), api("/opportunities")]);
  $("#marketHealth").textContent = (m.health.alerta ? m.health.alerta + ". " : "") + "Todo dado mostra fonte, data e confiabilidade; nada é estimado sem fonte.";
  $("#opps").innerHTML = o.map((x) => `<div class="item"><div class="head"><b>${esc(x.title)}</b><span class="badge">${x.score} pts</span></div><div class="meta"><span>${esc(x.neighborhood)}</span><span>${esc(x.status.replace(/_/g, " "))}</span><span>fonte: ${esc(x.source)}</span></div>${x.injection_flags ? '<div class="risk">⚠ anúncio com conteúdo suspeito</div>' : ""}<details><summary>Composição da nota</summary><div class="small">${Object.entries(x.breakdown || {}).map(([k, v]) => `<b>${k.replace(/_/g, " ")}</b> ${v.points}/${v.max}: ${esc(v.why)}`).join("<br>")}</div></details></div>`).join("") || '<p class="muted small">Nenhuma.</p>';
  $("#internal").innerHTML = Object.entries(m.internal).map(([n, s]) => `<div class="item"><div class="head"><b>${esc(n)}</b><span class="badge">${esc(s.confiabilidade)}</span></div><div class="meta"><span>${s.carteira_disponivel} disponível(is)</span><span>${s.demanda_compradores} comprador(es)</span><span>${s.preco_m2_medio_carteira ? brl(s.preco_m2_medio_carteira) + "/m² (n=" + s.amostra_preco_m2 + ")" : "sem R$/m²"}</span></div></div>`).join("") + '<p class="small muted">Referência interna calculada sobre a carteira cadastrada. Não é dado de mercado.</p>';
}

// ---------------------------------------------------------------- assistente (comando)
const EXAMPLES = ["Quais clientes estão mais próximos de comprar?", "Quais leads precisam de follow-up hoje?", "Encontre compradores compatíveis com NIT-001", "Prepare mensagens para reativar clientes antigos", "Analise as oportunidades de captação em Icaraí", "Compare NIT-001, NIT-005 e NIT-030", "Organize minhas visitas da semana", "Identifique por que estou perdendo vendas", "Prepare um relatório comercial mensal", "Quais imóveis devo priorizar na divulgação?"];
$("#chips").innerHTML = EXAMPLES.map((e) => `<button type="button">${esc(e)}</button>`).join("");
$$("#chips button").forEach((b) => b.addEventListener("click", () => { $("#cmdInput").value = b.textContent; sendCmd(); }));
$("#cmdForm").addEventListener("submit", (e) => { e.preventDefault(); sendCmd(); });
$("#chat").innerHTML = `<div class="bubble bot">Olá! Sou o assistente da corretora. Pergunte sobre leads, imóveis, visitas ou peça um relatório. Toque numa sugestão abaixo para começar.</div>`;
function renderItems(items, intent) {
  if (!items?.length) return "";
  const rows = items.slice(0, 10).map((i) => {
    if (i.lead_id && i.name !== undefined) return `<div class="item tap" data-lead="${i.lead_id}"><b>${esc(i.name)}</b> <span class="small muted">${i.score != null ? "nota " + i.score : ""} ${esc(STAGES[i.stage] || i.stage || "")}</span>${i.triggers?.length ? `<div class="small">${i.triggers.map(esc).join(", ")}</div>` : ""}</div>`;
    if (i.lead_id && i.lead_name) return `<div class="item tap" data-lead="${i.lead_id}"><b>${esc(i.lead_name)}</b> <span class="badge ok">${i.compatibility}%</span></div>`;
    if (i.lead_id && i.message) return `<div class="msg small">${esc(i.message)}</div>`;
    if (i.code) return `<div class="item"><b>${esc(i.code)}</b> ${esc(i.neighborhood || "")} ${i.price ? "· " + brl(i.price) : ""}${i.price_per_m2 ? ` · ${brl(i.price_per_m2)}/m²` : ""}${i.why ? `<div class="small">${esc(i.why)}</div>` : ""}${i.compatible_buyers != null && !i.why ? `<div class="small">${i.compatible_buyers} comprador(es)</div>` : ""}${i.bedrooms != null ? `<div class="small muted">${i.bedrooms} quartos · ${i.area_m2} m² · ${i.parking} vaga(s) · cond. ${brl(i.condo_fee)}</div>` : ""}</div>`;
    if (i.visit_id) return `<div class="item"><b>${dt(i.when)}</b> · ${esc(i.lead)}<div class="small muted">${esc(i.property)} · ${esc(i.neighborhood)}</div></div>`;
    if (i.title && i.score != null) return `<div class="item"><b>${esc(i.title)}</b> · ${i.score} pts <span class="small muted">${esc(i.neighborhood || "")}</span></div>`;
    return `<pre>${esc(JSON.stringify(i, null, 2))}</pre>`;
  });
  return rows.join("");
}
async function sendCmd() {
  const text = $("#cmdInput").value.trim(); if (!text) return;
  const chat = $("#chat");
  chat.insertAdjacentHTML("beforeend", `<div class="bubble me">${esc(text)}</div>`);
  $("#cmdInput").value = "";
  try {
    const r = await api("/command", { method: "POST", body: { text } });
    let html = `<div class="bubble bot">${esc(r.answer)}`;
    if (r.warning) html += `<div class="risk">${esc(r.warning)}</div>`;
    if (r.findings) html += `<ul>${r.findings.map((f) => `<li>${esc(f)}</li>`).join("")}</ul><b>Recomendações</b><ul>${r.recommendations.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>`;
    if (r.kpis) html += `<div class="small">Leads: ${r.kpis.leads_captados} · qualificados: ${r.kpis.leads_qualificados} · visitas: ${r.kpis.visitas_realizadas} · vendas: ${r.kpis.vendas_concluidas} · VGV ${brl(r.kpis.vgv)}</div>`;
    html += renderItems(r.items, r.intent);
    if (r.action_id) html += `<button class="primary block" data-go="approvals" style="margin-top:8px;width:100%">Revisar e aprovar</button>`;
    chat.insertAdjacentHTML("beforeend", html + "</div>");
    $$("#chat [data-lead]").forEach((el) => { if (!el._b) { el._b = 1; el.addEventListener("click", () => openLead(el.dataset.lead)); } });
    refreshPending();
  } catch (e) { chat.insertAdjacentHTML("beforeend", `<div class="bubble bot err">${esc(e.message)}</div>`); }
  window.scrollTo(0, document.body.scrollHeight);
}

// ---------------------------------------------------------------- execuções
async function loadRuns() {
  const [runs, audit] = await Promise.all([api("/agent/runs"), api("/audit?limit=60")]);
  $("#runsList").innerHTML = runs.map((r) => `<div class="item"><div class="head"><b>${dt(r.started_at)}</b><span class="badge">${esc(st(r.status))}</span></div><div class="meta"><span>gatilho: ${esc(r.trigger)}</span><span>modo ${r.mode}</span><span>${r.summary?.acoes_criadas ?? 0} ação(ões)</span></div>${Object.entries(r.phases || {}).map(([k, v]) => `<details><summary><b>${k.toUpperCase()}</b>: ${esc(v.objective)}</summary><pre>${esc(JSON.stringify(v.result ?? v.data_used ?? v, null, 2))}</pre></details>`).join("")}${r.errors?.length ? `<div class="err">${r.errors.map(esc).join("<br>")}</div>` : ""}</div>`).join("") || '<div class="card center muted">Nenhuma execução ainda.</div>';
  $("#auditList").innerHTML = audit.map((a) => `<div class="item small"><b>${esc(a.event)}</b> · ${esc(a.actor)}<div class="muted">${dt(a.ts)} ${esc(a.entity || "")}</div></div>`).join("");
}

// ---------------------------------------------------------------- configurações
async function loadSettings() {
  const h = await loadStatus();
  loadC2S().catch(() => {});
  loadInstagram().catch(() => {});
  const isAdmin = ME?.role === "admin";
  $$(".admin-only").forEach((el) => el.classList.toggle("hidden", !isAdmin));
  $("#modes").innerHTML = `<div class="modes">${Object.entries(MODES).map(([k, [n, d]]) => `<label><input type="radio" name="mode" value="${k}" ${+k === h.mode ? "checked" : ""} ${isAdmin ? "" : "disabled"}><span><b>${k}. ${n}</b><br><span class="small muted">${d}</span></span></label>`).join("")}</div><p class="small muted">Sempre pedem aprovação: prospecção, campanhas, preços, descontos, propostas, contratos e exclusão de dados.${isAdmin ? "" : " Somente o administrador altera o modo."}</p>`;
  $$('input[name="mode"]').forEach((r) => r.addEventListener("change", async () => { try { await api("/settings/mode", { method: "POST", body: { mode: +r.value } }); toast("Modo alterado"); loadStatus(); } catch (e) { toast(e.message); } }));
  const ks = h.kill_switch.active;
  $("#kill").innerHTML = !isAdmin ? `<p class="small">${ks ? '<b class="err">ATIVA</b>' : "Inativa"}. Somente o administrador altera.</p>` : ks ? `<p class="err">ATIVA${h.kill_switch.reason ? ": " + esc(h.kill_switch.reason) : ""}</p><button class="primary block" id="ksBtn" style="width:100%">Desativar interrupção</button>` : `<button class="danger big" id="ksBtn" style="width:100%">⛔ Interromper agora</button>`;
  $("#ksBtn")?.addEventListener("click", async () => { const reason = ks ? null : prompt("Motivo (opcional):"); if (!ks && reason === null) return; try { await api("/settings/kill-switch", { method: "POST", body: { active: !ks, reason } }); toast(ks ? "Interrupção desativada" : "Interrupção ativada"); loadSettings(); } catch (e) { toast(e.message); } });
  const names = { whatsapp: "WhatsApp", crm: "CRM", calendar: "Agenda" };
  const lbl = (v) => v === "mock" ? "simulado (nada é enviado)" : v === "manual" ? "pelo seu WhatsApp, com um toque" : v;
  $("#integrations").innerHTML = Object.entries(h.integrations).map(([k, v]) => `<div class="small">${names[k] || k}: <span class="badge ${v === "mock" ? "warn" : "ok"}">${lbl(v)}</span></div>`).join("") + `<div class="small">Redação por IA: <span class="badge ${h.llm === "mock" ? "warn" : "ok"}">${h.llm === "mock" ? "modelos de texto prontos" : "Claude API"}</span></div>`;
  if (isAdmin) {
    const us = await api("/users");
    $("#usersList").innerHTML = us.map((u) => `<div class="item small"><div class="head"><b>${esc(u.name)}</b><span class="badge ${u.active ? "" : "danger"}">${esc(u.role)}${u.active ? "" : " · inativo"}</span></div><div class="muted">${esc(u.email)} · último acesso ${u.last_login_at ? dt(u.last_login_at) : "nunca"}</div>${u.active && u.id !== ME.id ? `<div class="actions-row"><button data-rename="${u.id}" data-name="${esc(u.name)}">Editar nome</button><button data-reset="${u.id}">Redefinir senha</button><button data-deact="${u.id}">Desativar</button></div>` : ""}</div>`).join("");
    $$("[data-rename]").forEach((b) => b.addEventListener("click", async () => { const n = prompt("Nome do usuário:", b.dataset.name); if (!n) return; try { await api(`/users/${b.dataset.rename}`, { method: "PATCH", body: { name: n } }); toast("Nome atualizado"); if (b.dataset.rename === ME.id) { ME.name = n; $("#whoami").textContent = `${ME.name} (${ME.email}) · perfil ${ME.role}`; } loadSettings(); } catch (e) { toast(e.message); } }));
    $$("[data-reset]").forEach((b) => b.addEventListener("click", async () => { const pw = prompt("Nova senha provisória (mín. 10 caracteres). Informe ao usuário e peça que troque no primeiro acesso:"); if (!pw) return; try { await api(`/users/${b.dataset.reset}/password`, { method: "POST", body: { new_password: pw } }); toast("Senha redefinida"); } catch (e) { toast(e.message); } }));
    $$("[data-deact]").forEach((b) => b.addEventListener("click", async () => { if (!confirm("Desativar este usuário?")) return; try { await api(`/users/${b.dataset.deact}/deactivate`, { method: "POST" }); loadSettings(); } catch (e) { toast(e.message); } }));
  }
}
$("#pwForm").addEventListener("submit", async (e) => { e.preventDefault(); try { await api("/auth/password", { method: "POST", body: { current_password: $("#pwCur").value, new_password: $("#pwNew").value } }); e.target.reset(); toast("Senha alterada"); } catch (err) { toast(err.message); } });
$("#userForm").addEventListener("submit", async (e) => { e.preventDefault(); try { await api("/users", { method: "POST", body: { name: $("#uName").value, email: $("#uEmail").value, password: $("#uPass").value, role: $("#uRole").value } }); e.target.reset(); toast("Usuário criado"); loadSettings(); } catch (err) { toast(err.message); } });
$("#purgeBtn").addEventListener("click", async () => {
  const c = prompt('Isso apaga TODOS os dados fictícios de demonstração. Para confirmar, digite: APAGAR DADOS FICTICIOS');
  if (c === null) return;
  try { const r = await api("/admin/purge-fictitious", { method: "POST", body: { confirm: c } }); toast(`Removidos: ${r.leads} leads, ${r.properties} imóveis, ${r.opportunities} oportunidades.`); refreshPending(); } catch (e) { toast(e.message); }
});

// ---------------------------------------------------------------- instalação (PWA)
let installEvt = null;
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvt = e; $("#installBtn").classList.remove("hidden"); });
$("#installBtn").addEventListener("click", async () => { if (!installEvt) return; installEvt.prompt(); await installEvt.userChoice; installEvt = null; $("#installBtn").classList.add("hidden"); });
if ("serviceWorker" in navigator) window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));

// ---------------------------------------------------------------- início
async function start() {
  $("#login").classList.add("hidden"); $("#app").classList.remove("hidden");
  $("#whoami").textContent = `${ME.name} (${ME.email}) · perfil ${ME.role}`;
  applyRole();
  applyAdv();
  if (!Object.keys(STAGES).length) {
    const sts = await api("/stages"); sts.forEach((s) => (STAGES[s.key] = s.label));
    $("#leadStage").insertAdjacentHTML("beforeend", sts.map((s) => `<option value="${s.key}">${s.label}</option>`).join(""));
  }
  await loadStatus();
  const v = location.hash.slice(1);
  go(LOADERS[v] ? v : "home", false);
  history.replaceState({ view: LOADERS[v] ? v : "home" }, "", location.hash || "#home");
  refreshPending();
}
(async function init() {
  try { ME = await api("/auth/me"); await start(); } catch { showLogin(); }
})();


// ---------------------------------------------------------------- cadastro rápido e captação
const NBS = ["Icaraí", "Jardim Icaraí", "Santa Rosa", "São Francisco", "Charitas", "Ingá", "Boa Viagem", "Camboinhas", "Piratininga", "Itaipu", "Itacoatiara", "Pendotiba", "Região Oceânica"];
const SOURCES = { indicacao: "Indicação", whatsapp: "WhatsApp", instagram: "Instagram", portal_parceiro: "Portal", formulario_site: "Site/formulário", base_propria: "Base própria", importacao_manual: "Outro" };
async function shareLink(url, title) {
  try { localStorage.setItem("imob_links_shared", "1"); } catch {}
  if (navigator.share) { try { await navigator.share({ title, url }); return; } catch { /* cancelado */ } }
  try { await navigator.clipboard.writeText(url); toast("Link copiado"); } catch { prompt("Copie o link:", url); }
}
document.addEventListener("click", (e) => {
  if (e.target.id === "newLeadBtn") newLeadSheet();
  if (e.target.id === "importBtn") importSheet();
  if (e.target.id === "newPropBtn") newPropSheet();
  if (e.target.id === "importPropBtn") importPropSheet();
});
function newLeadSheet() {
  openSheet(`<h1>Novo lead</h1><form id="nlForm" class="stack">
    <input name="name" placeholder="Nome" required>
    <input name="phone" placeholder="WhatsApp com DDD" inputmode="tel" required>
    <input name="email" type="email" placeholder="E-mail (opcional)">
    <select name="source">${Object.entries(SOURCES).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
    <textarea name="message" placeholder="O que a pessoa procura? Ex.: 3 quartos em Icaraí até 900 mil, financiamento, mudar em 3 meses"></textarea>
    <label class="check"><input type="checkbox" name="consent" checked> <span>A pessoa pediu ou autorizou contato (LGPD)</span></label>
    <button class="primary big">Salvar e qualificar</button></form>
    <p class="small muted">O agente lê o texto, preenche as preferências, calcula a nota e sugere a primeira mensagem com imóveis compatíveis.</p>`);
  $("#nlForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    const body = { name: f.get("name"), phone: f.get("phone"), email: f.get("email") || null, source: f.get("source"), consent: !!f.get("consent"), message: f.get("message") || null };
    try { const r = await api("/leads", { method: "POST", body }); if (!r.accepted) throw new Error(r.reason); toast(r.duplicate ? "Lead já existia, informação adicionada." : "Lead cadastrado."); history.back(); setTimeout(() => openLead(r.lead_id), 80); refreshPending(); }
    catch (err) { toast(err.message); }
  });
}
function importSheet() {
  openSheet(`<h1>Importar planilha</h1>
    <p class="small">No Excel ou Google Sheets, deixe na primeira linha os títulos <b>nome</b>, <b>telefone</b> e, se tiver, <b>email</b>, <b>consentimento</b> (sim/não) e <b>observacoes</b>. Depois use <i>Arquivo → Salvar como / Fazer download → CSV</i>.</p>
    <form id="impForm" class="stack"><input type="file" name="file" accept=".csv,text/csv" required>
    <select name="source"><option value="base_propria">Clientes antigos da corretora</option><option value="indicacao">Indicações</option><option value="importacao_manual">Outra origem</option></select>
    <label class="check"><input type="checkbox" name="consent_all"> <span>Todos desta planilha autorizaram contato</span></label>
    <button class="primary big">Importar</button></form>
    <p class="small muted">A importação só cadastra: nenhuma mensagem é enviada. Quem não tem consentimento registrado só recebe contato depois da sua aprovação.</p>`);
  $("#impForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = new FormData(e.target); const file = f.get("file");
    if (!file || !file.size) return;
    const text = await file.text();
    try { const r = await api("/leads/import", { method: "POST", body: { csv: text, source: f.get("source"), consent_all: !!f.get("consent_all") } }); toast(`${r.created} novo(s), ${r.duplicates} já existiam, ${r.rejected} sem contato válido.`); history.back(); loadLeads(); }
    catch (err) { toast(err.message); }
  });
}
function newPropSheet() {
  openSheet(`<h1>Novo imóvel</h1><form id="npForm" class="stack">
    <input name="title" placeholder="Título (ex.: Apartamento 3 quartos com vista)" required>
    <select name="neighborhood" required>${NBS.map((n) => `<option>${n}</option>`).join("")}</select>
    <select name="property_type"><option value="apartamento">Apartamento</option><option value="casa">Casa</option><option value="cobertura">Cobertura</option><option value="terreno">Terreno</option><option value="sala">Sala comercial</option></select>
    <div class="actions-row" style="margin:0"><input name="bedrooms" type="number" min="0" placeholder="Quartos" required inputmode="numeric"><input name="parking" type="number" min="0" placeholder="Vagas" inputmode="numeric"></div>
    <div class="actions-row" style="margin:0"><input name="area_m2" type="number" min="1" placeholder="Área m²" required inputmode="decimal"><input name="price" type="number" min="1" step="1000" placeholder="Preço R$" required inputmode="numeric"></div>
    <div class="actions-row" style="margin:0"><input name="condo_fee" type="number" min="0" placeholder="Condomínio R$" inputmode="numeric"><input name="iptu_year" type="number" min="0" placeholder="IPTU/ano R$" inputmode="numeric"></div>
    <select name="condition"><option value="bom">Bom estado</option><option value="reformado">Reformado</option><option value="novo">Novo</option><option value="precisa_reforma">Precisa de reforma</option></select>
    <input name="features" placeholder="Características, separadas por vírgula (varanda, piscina, aceita pet…)">
    <textarea name="description" placeholder="Descrição para o anúncio (aparece na vitrine)"></textarea>
    <button class="primary big">Salvar imóvel</button></form>
    <p class="small muted">Ao salvar, o agente procura compradores compatíveis na sua base e prepara as mensagens para você aprovar.</p>`);
  $("#npForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = new FormData(e.target); const num = (k) => (f.get(k) === "" ? null : Number(f.get(k)));
    const body = { title: f.get("title"), neighborhood: f.get("neighborhood"), property_type: f.get("property_type"), bedrooms: num("bedrooms") || 0, parking: num("parking") || 0, area_m2: num("area_m2"), price: num("price"), condo_fee: num("condo_fee"), iptu_year: num("iptu_year"), condition: f.get("condition"), description: f.get("description") || null, features: (f.get("features") || "").split(",").map((s) => s.trim()).filter(Boolean) };
    try { const r = await api("/properties", { method: "POST", body }); toast(`Imóvel ${r.property.code} salvo. ${r.buyer_scan.actions_proposed} comprador(es) compatível(is) com mensagem pronta.`); history.back(); loadProps(); refreshPending(); }
    catch (err) { toast(err.message); }
  });
}
function loadLinks() {
  const o = location.origin;
  const links = [
    ["📸 Instagram (link na bio)", `${o}/f?origem=instagram`, "Coloque na bio do Instagram e nos stories."],
    ["🟢 Status do WhatsApp", `${o}/f?origem=status`, "Poste no status com uma foto de imóvel."],
    ["📣 Anúncios (Meta/Google)", `${o}/f?origem=anuncio`, "Use como destino dos anúncios pagos."],
    ["🤝 Indicação", `${o}/f?origem=indicacao`, "Mande para clientes satisfeitos indicarem amigos."],
    ["🏠 Vitrine de imóveis", `${o}/imoveis`, "Catálogo com os imóveis publicados; cada um tem botão “Tenho interesse”."],
    ["🏷️ Quero vender meu imóvel", `${o}/vender`, "Para captar imóveis: proprietários pedem avaliação."],
  ];
  $("#linksBody").innerHTML = `<p class="small">Cada link registra de onde o cliente veio. Em <b>Início</b> você vê quais canais trazem mais leads.</p>` +
    links.map(([t, u, d], i) => `<div class="item"><b>${t}</b><div class="small muted">${d}</div><div class="msg small" style="word-break:break-all">${esc(u)}</div><div class="actions-row"><a class="btn" href="${esc(u)}" target="_blank" rel="noopener">Abrir</a><button class="primary" data-link="${i}">Compartilhar</button></div></div>`).join("") +
    `<div class="note">Dica: a vitrine só mostra imóveis que você publicar (em Imóveis → “Publicar na vitrine”).</div>`;
  $$("[data-link]").forEach((b) => b.addEventListener("click", () => shareLink(links[b.dataset.link][1], links[b.dataset.link][0])));
  return Promise.resolve();
}


// ---------------------------------------------------------------- CRM: gestão do lead, visitas, negociação, imóvel, mercado
const LOST = ["Preço acima do orçamento", "Comprou com outra imobiliária", "Financiamento negado", "Desistiu da compra", "Sem imóvel compatível na carteira", "Não respondeu", "Outro"];
const localInput = (iso) => { const d = iso ? new Date(iso + (/[Z+]/.test(iso.slice(-6)) ? "" : "Z")) : new Date(Date.now() + 864e5); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
async function renderLeadManage(l) {
  const props = await api("/properties?status=disponivel").catch(() => []);
  const pref = new Set([...(l.interested_property_ids || []), ...l.matches.map((m) => m.property_id)]);
  const sorted = [...props].sort((a, b) => (pref.has(b.id) - pref.has(a.id)));
  const propOpts = sorted.map((p) => `<option value="${p.id}">${esc(p.code)} · ${esc(p.neighborhood)} · ${brl(p.price)}${pref.has(p.id) ? " ★" : ""}</option>`).join("");
  const stageOpts = Object.entries(STAGES).map(([k, v]) => `<option value="${k}" ${k === l.stage ? "selected" : ""}>${v}</option>`).join("");
  $("#leadManage").innerHTML = `<h3>Gerenciar</h3>
  <details class="card"><summary><b>✏️ Mudar etapa / registrar venda ou perda</b></summary><form id="stForm" class="stack">
    <select name="stage">${stageOpts}</select>
    <select name="lost_reason" class="hidden"><option value="">Motivo da perda…</option>${LOST.map((x) => `<option>${x}</option>`).join("")}</select>
    <input name="deal_value" type="number" min="0" step="1000" placeholder="Valor da venda (R$)" class="hidden" inputmode="numeric">
    <input name="evidence" placeholder="O que aconteceu? (ex.: assinou a proposta)" required>
    <button class="primary">Salvar etapa</button></form></details>
  <details class="card"><summary><b>📅 Agendar visita</b></summary><form id="visForm" class="stack">
    <select name="property_id" required>${propOpts}</select>
    <input name="when_local" type="datetime-local" value="${localInput()}" required>
    <input name="note" placeholder="Observação (opcional)">
    <button class="primary">Agendar</button></form><p class="small muted">★ = imóveis de interesse ou recomendados para este cliente.</p></details>
  <details class="card"><summary><b>🤝 Negociação e proposta</b></summary><form id="negForm" class="stack">
    <select name="property_id" required>${propOpts}</select>
    <input name="offer" type="number" min="0" step="1000" placeholder="Valor oferecido pelo cliente (R$)" inputmode="numeric">
    <input name="conditions" placeholder="Condições (ex.: 30% entrada + financiamento Caixa)">
    <label class="check"><input type="checkbox" name="draft"> <span>Gerar rascunho de proposta (vai para sua aprovação)</span></label>
    <button class="primary">Analisar</button></form><div id="negOut"></div></details>
  <details class="card"><summary><b>📝 Anotação e próxima ação</b></summary>
    <form id="noteForm" class="stack"><textarea name="text" placeholder="Anotação interna (ex.: ligou, prefere andar alto)" required></textarea><button>Salvar anotação</button></form>
    <form id="naForm" class="stack" style="margin-top:12px"><input name="next_action" placeholder="Próxima ação (ex.: enviar opções em Icaraí)" value="${esc(l.next_action || "")}"><input name="next_action_due" type="datetime-local" value="${l.next_action_due ? localInput(l.next_action_due) : ""}"><button>Salvar próxima ação</button></form></details>
  <details class="card"><summary><b>👤 Dados de contato</b></summary><form id="ctForm" class="stack">
    <input name="name" value="${esc(l.name)}" placeholder="Nome">
    <input name="phone" placeholder="Novo WhatsApp (deixe vazio para manter)" inputmode="tel">
    <input name="email" type="email" placeholder="Novo e-mail (deixe vazio para manter)">
    <label class="check"><input type="checkbox" name="consent" ${l.consent ? "checked disabled" : ""}> <span>Cliente autorizou contato (LGPD)</span></label>
    <button>Salvar</button></form></details>
  <details class="card danger"><summary><b>🗑️ Excluir dados (pedido do cliente, LGPD)</b></summary><p class="small">Cria um pedido de anonimização que precisa ser aprovado em “Aprovar”. O histórico de números é mantido sem dados pessoais.</p><button class="danger" id="delBtn">Solicitar exclusão</button></details>`;
  const st = $("#stForm");
  const sync = () => { st.lost_reason.classList.toggle("hidden", st.stage.value !== "oportunidade_perdida"); st.deal_value.classList.toggle("hidden", st.stage.value !== "venda_concluida"); };
  st.stage.addEventListener("change", sync); sync();
  const reopen = () => { history.back(); setTimeout(() => openLead(l.id), 80); };
  st.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (st.stage.value === "oportunidade_perdida" && !st.lost_reason.value) return toast("Escolha o motivo da perda");
    if (st.stage.value === "venda_concluida" && !st.deal_value.value) return toast("Informe o valor da venda");
    try { await api(`/leads/${l.id}/stage`, { method: "POST", body: { stage: st.stage.value, evidence: st.evidence.value, lost_reason: st.lost_reason.value || null, deal_value: st.deal_value.value ? Number(st.deal_value.value) : null } }); toast("Etapa atualizada"); reopen(); } catch (err) { toast(err.message); }
  });
  $("#visForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = e.target;
    try { await api("/visits", { method: "POST", body: { lead_id: l.id, property_id: f.property_id.value, when_local: f.when_local.value, note: f.note.value || null } }); toast("Visita agendada"); reopen(); } catch (err) { toast(err.message); }
  });
  $("#negForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = e.target;
    try {
      const r = await api("/negotiation/analyze", { method: "POST", body: { lead_id: l.id, property_id: f.property_id.value, offer: f.offer.value ? Number(f.offer.value) : null, conditions: f.conditions.value || null, draft_proposal: f.draft.checked && !!f.offer.value } });
      const args = Object.entries(r.suggested_arguments || {}).map(([o, a]) => `<b>${esc(o.replace(/_/g, " "))}</b><ul>${a.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`).join("") || '<p class="small muted">Nenhuma objeção registrada para este cliente.</p>';
      const m = r.market_reference || {};
      $("#negOut").innerHTML = `<div class="msg small">Pedido: <b>${brl(r.asking_price)}</b>${r.offer ? ` · oferta ${brl(r.offer)} · diferença ${r.gap_pct}%<br><b>${esc(r.assessment)}</b>` : ""}<br>R$/m² do imóvel: ${brl(m.preco_m2_imovel)} · média da carteira no bairro: ${m.preco_m2_medio_carteira_bairro ? brl(m.preco_m2_medio_carteira_bairro) + " (n=" + m.amostra + ")" : "sem dados"}<br><span class="muted">${esc(m.aviso || "")}</span></div><h3>Argumentos sugeridos</h3>${args}<div class="risk small">${(r.guardrails || []).map(esc).join("<br>")}</div>${r.proposal_action ? `<button class="primary block" data-go="approvals" style="width:100%;margin-top:8px">Rascunho criado: revisar em Aprovar</button>` : ""}`;
      if (r.proposal_action) refreshPending();
    } catch (err) { toast(err.message); }
  });
  $("#noteForm").addEventListener("submit", async (e) => { e.preventDefault(); try { await api(`/leads/${l.id}/note`, { method: "POST", body: { text: e.target.text.value } }); toast("Anotação salva"); reopen(); } catch (err) { toast(err.message); } });
  $("#naForm").addEventListener("submit", async (e) => { e.preventDefault(); const f = e.target; try { await api(`/leads/${l.id}`, { method: "PATCH", body: { next_action: f.next_action.value || null, next_action_due: f.next_action_due.value ? new Date(f.next_action_due.value).toISOString() : null } }); toast("Próxima ação salva"); reopen(); } catch (err) { toast(err.message); } });
  $("#ctForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = e.target; const body = {};
    if (f.name.value && f.name.value !== l.name) body.name = f.name.value;
    if (f.phone.value) body.phone = f.phone.value;
    if (f.email.value) body.email = f.email.value;
    if (!l.consent && f.consent.checked) body.consent = true;
    if (!Object.keys(body).length) return toast("Nada para alterar");
    try { await api(`/leads/${l.id}`, { method: "PATCH", body }); toast("Dados atualizados"); reopen(); } catch (err) { toast(err.message); }
  });
  $("#delBtn").addEventListener("click", async () => { if (!confirm("Criar pedido de exclusão dos dados deste cliente?")) return; try { await api(`/leads/${l.id}/delete-request`, { method: "POST" }); toast("Pedido criado: aprove em “Aprovar”."); refreshPending(); } catch (err) { toast(err.message); } });
}
function editPropSheet(p) {
  if (!p) return;
  openSheet(`<h1>Editar ${esc(p.code)}</h1>
  <div class="card"><h3>Fotos</h3><div id="phGrid" class="ph-grid"></div>
    <label class="btn primary block">📷 Adicionar fotos<input type="file" id="phInput" accept="image/*" multiple hidden></label>
    <p class="small muted">A primeira foto é a capa do anúncio. As fotos são reduzidas no celular antes de enviar (rápido e leve).</p></div>
  <div class="card"><h3>Preço</h3><form id="prForm" class="stack"><input name="new_price" type="number" min="1" step="1000" value="${p.price}" inputmode="numeric" required><input name="reason" placeholder="Motivo (ex.: proprietário aceitou reduzir)"><button class="primary">Alterar preço</button></form><p class="small muted">Fica no histórico. Se baixar, o agente avisa os clientes interessados (com sua aprovação).</p></div>
  <div class="card"><h3>Status</h3><form id="psForm" class="stack"><select name="status">${["disponivel", "reservado", "vendido", "suspenso"].map((s) => `<option ${s === p.status ? "selected" : ""}>${s}</option>`).join("")}</select><button>Salvar status</button></form>
    <button id="avBtn" style="margin-top:8px;width:100%">✔ Confirmar que continua disponível</button><p class="small muted">Disponibilidade confirmada em: ${dt(p.availability_confirmed_at)}</p></div>
  <div class="card"><h3>Dados do anúncio</h3><form id="pdForm" class="stack">
    <input name="title" value="${esc(p.title)}">
    <div class="actions-row" style="margin:0"><input name="bedrooms" type="number" min="0" value="${p.bedrooms}" placeholder="Quartos"><input name="parking" type="number" min="0" value="${p.parking}" placeholder="Vagas"></div>
    <div class="actions-row" style="margin:0"><input name="area_m2" type="number" min="1" value="${p.area_m2}" placeholder="Área m²"><input name="condo_fee" type="number" min="0" value="${p.condo_fee ?? ""}" placeholder="Condomínio R$"></div>
    <input name="iptu_year" type="number" min="0" value="${p.iptu_year ?? ""}" placeholder="IPTU/ano R$">
    <input name="features" value="${esc((p.features || []).join(", "))}" placeholder="Características, separadas por vírgula">
    <textarea name="description" placeholder="Descrição do anúncio">${esc(p.description || "")}</textarea>
    <button class="primary">Salvar dados</button></form></div>`);
  const back = () => { history.back(); setTimeout(loadProps, 80); };
  renderPhotos(p);
  $("#prForm").addEventListener("submit", async (e) => { e.preventDefault(); try { const r = await api(`/properties/${p.id}/price-change`, { method: "POST", body: { new_price: Number(e.target.new_price.value), reason: e.target.reason.value } }); toast(r.action?.status === "executed" ? "Preço alterado" : `Pedido de alteração: ${st(r.action?.status)}`); back(); } catch (err) { toast(err.message); } });
  $("#psForm").addEventListener("submit", async (e) => { e.preventDefault(); try { await api(`/properties/${p.id}`, { method: "PATCH", body: { status: e.target.status.value } }); toast("Status salvo"); back(); } catch (err) { toast(err.message); } });
  $("#avBtn").addEventListener("click", async () => { try { await api(`/properties/${p.id}/confirm-availability`, { method: "POST" }); toast("Disponibilidade confirmada"); back(); } catch (err) { toast(err.message); } });
  $("#pdForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = e.target; const n = (v) => (v === "" ? null : Number(v));
    const body = { title: f.title.value, bedrooms: n(f.bedrooms.value) ?? 0, parking: n(f.parking.value) ?? 0, area_m2: n(f.area_m2.value), condo_fee: n(f.condo_fee.value), iptu_year: n(f.iptu_year.value), description: f.description.value || null, features: f.features.value.split(",").map((s) => s.trim()).filter(Boolean) };
    try { await api(`/properties/${p.id}`, { method: "PATCH", body }); toast("Dados salvos"); back(); } catch (err) { toast(err.message); }
  });
}
function renderMarketForm() {
  if (!canOperate() || $("#mktForm")) return;
  $("#market").insertAdjacentHTML("beforeend", `<div class="card" id="mktForm"><h3>➕ Adicionar dado de mercado</h3><p class="small muted">Só entra com fonte. Ex.: preço médio do m² do índice FipeZAP, valor de ITBI, laudo de avaliação.</p><form class="stack">
    <select name="neighborhood">${NBS.map((n) => `<option>${n}</option>`).join("")}</select>
    <select name="topic"><option value="preco_m2">Preço médio do m² (R$)</option><option value="valorizacao_12m">Valorização em 12 meses (%)</option><option value="condominio_medio">Condomínio médio (R$)</option><option value="perfil">Perfil do bairro (texto)</option><option value="lancamento">Lançamento imobiliário (texto)</option></select>
    <input name="value" placeholder="Valor (número ou texto)" required>
    <input name="source" placeholder="Fonte (obrigatória), ex.: Índice FipeZAP" required>
    <input name="source_url" type="url" placeholder="Link da fonte (opcional)">
    <input name="reference_date" type="date">
    <select name="confidence"><option value="alta">Confiabilidade alta</option><option value="media" selected>Confiabilidade média</option><option value="baixa">Confiabilidade baixa</option></select>
    <button class="primary">Salvar</button></form></div>`);
  $("#mktForm form").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = e.target; const v = f.value.value.trim(); const num = Number(v.replace(/\./g, "").replace(",", "."));
    const row = { neighborhood: f.neighborhood.value, topic: f.topic.value, source: f.source.value, source_url: f.source_url.value || null, reference_date: f.reference_date.value || null, confidence: f.confidence.value };
    if (["perfil", "lancamento"].includes(f.topic.value) || Number.isNaN(num)) row.value_text = v; else row.value_num = num;
    try { const r = await api("/market/import", { method: "POST", body: { rows: [row] } }); if (r.errors.length) throw new Error(r.errors[0].error); toast("Dado de mercado salvo"); f.reset(); loadMarket(); } catch (err) { toast(err.message); }
  });
}


// ---------------------------------------------------------------- modo simples / avançado
function advOn() { try { return localStorage.getItem("imob_adv") === "1"; } catch { return false; } }
function applyAdv() {
  const adv = advOn();
  document.body.classList.toggle("simple", !adv);
  const t = $("#advToggle"); if (t) t.checked = adv;
  const n = $("#numbers"); if (n) n.open = adv;
}
$("#advToggle")?.addEventListener("change", (e) => { try { localStorage.setItem("imob_adv", e.target.checked ? "1" : "0"); } catch {} applyAdv(); });

// ---------------------------------------------------------------- primeiros passos
async function loadOnboarding() {
  if (!canOperate()) { $("#onboard").innerHTML = ""; return; }
  const { steps } = await api("/onboarding");
  let shared = false; try { shared = localStorage.getItem("imob_links_shared") === "1"; } catch {}
  steps.forEach((s) => { if (s.done === null) s.done = shared; });
  const done = steps.filter((s) => s.done).length;
  if (done === steps.length) { $("#onboard").innerHTML = ""; return; }
  $("#onboard").innerHTML = `<div class="card onboard"><h3>🚀 Primeiros passos <span class="small muted">${done}/${steps.length}</span></h3>
    <div class="progress"><i style="width:${(100 * done) / steps.length}%"></i></div>
    ${steps.map((s) => `<button class="step ${s.done ? "done" : ""}" data-go="${s.go}"><span>${s.done ? "✅" : "⬜"}</span> ${esc(s.label)}</button>`).join("")}</div>`;
}

// ---------------------------------------------------------------- fotos
async function compressImage(file) {
  let bmp;
  try { bmp = await createImageBitmap(file, { imageOrientation: "from-image" }); }
  catch { bmp = await new Promise((ok, err) => { const i = new Image(); i.onload = () => ok(i); i.onerror = err; i.src = URL.createObjectURL(file); }); }
  const max = 1600, scale = Math.min(1, max / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas"); c.width = Math.round(bmp.width * scale); c.height = Math.round(bmp.height * scale);
  c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
  let q = 0.82, url = c.toDataURL("image/jpeg", q);
  while (url.length * 0.75 > 650000 && q > 0.45) { q -= 0.08; url = c.toDataURL("image/jpeg", q); }
  return url;
}
function renderPhotos(p) {
  const grid = $("#phGrid"); if (!grid) return;
  grid.innerHTML = (p.photos || []).map((id, i) => `<div class="ph"><img src="/api/public/photos/${id}" alt="">${i === 0 ? '<span class="cover">capa</span>' : `<button data-cover="${id}">Tornar capa</button>`}<button data-del="${id}" class="del" aria-label="Remover">✕</button></div>`).join("") || '<p class="small muted">Nenhuma foto ainda.</p>';
  $$("[data-cover]", grid).forEach((b) => b.addEventListener("click", async () => { try { Object.assign(p, await api(`/properties/${p.id}/photos/${b.dataset.cover}/cover`, { method: "POST" })); renderPhotos(p); } catch (e) { toast(e.message); } }));
  $$("[data-del]", grid).forEach((b) => b.addEventListener("click", async () => { if (!confirm("Remover esta foto?")) return; try { Object.assign(p, await api(`/properties/${p.id}/photos/${b.dataset.del}`, { method: "DELETE" })); renderPhotos(p); } catch (e) { toast(e.message); } }));
  const input = $("#phInput");
  if (input && !input._b) {
    input._b = 1;
    input.addEventListener("change", async () => {
      const files = [...input.files]; input.value = "";
      for (const [i, f] of files.entries()) {
        toast(`Enviando foto ${i + 1} de ${files.length}…`);
        try { Object.assign(p, await api(`/properties/${p.id}/photos`, { method: "POST", body: { data_url: await compressImage(f) } })); renderPhotos(p); }
        catch (e) { toast(e.message); break; }
      }
      toast("Fotos salvas");
    });
  }
}

// ---------------------------------------------------------------- divulgar
let BRAND = null;
async function brand() { if (!BRAND) BRAND = await fetch("/api/public/info").then((r) => r.json()).catch(() => ({ brokerage: "" })); return BRAND; }
function captionFor(p, b, link, social) {
  const feats = (p.features || []).slice(0, 5).join(", ");
  const desc = (p.description || "").trim();
  const short = desc.length > 160 ? desc.slice(0, 157) + "…" : desc;
  const sign = [b.brokerage, b.creci ? "CRECI " + b.creci : ""].filter(Boolean).join(" · ");
  if (social) return [`🏡 ${p.title}`, `📍 ${p.neighborhood}, Niterói`,
    `🛏 ${p.bedrooms} quarto(s)${p.suites ? ` (${p.suites} suíte${p.suites > 1 ? "s" : ""})` : ""} · 🚗 ${p.parking} vaga(s) · 📐 ${p.area_m2} m²`,
    `💰 ${brl(p.price)}${p.condo_fee ? ` · cond. ${brl(p.condo_fee)}` : ""}`, feats ? `✨ ${feats}` : "", short,
    `👉 Fotos, detalhes e visita: ${link}`, sign].filter(Boolean).join("\n");
  return [`Olá! Tenho um imóvel que pode te interessar:`, `${p.title}, em ${p.neighborhood}: ${p.bedrooms} quarto(s), ${p.parking} vaga(s), ${p.area_m2} m², por ${brl(p.price)}.`,
    feats ? `Destaques: ${feats}.` : "", `Veja fotos e detalhes: ${link}`, `Quer agendar uma visita?`].filter(Boolean).join("\n");
}
async function divulgarSheet(p) {
  if (!p) return;
  const b = await brand();
  const linkIg = `${location.origin}/imoveis?c=${encodeURIComponent(p.code)}&origem=instagram`;
  const linkSt = `${location.origin}/imoveis?c=${encodeURIComponent(p.code)}&origem=status`;
  const linkWa = `${location.origin}/imoveis?c=${encodeURIComponent(p.code)}&origem=whatsapp`;
  openSheet(`<h1>Divulgar ${esc(p.code)}</h1>
    ${p.published ? "" : `<div class="note">Este imóvel ainda não está na vitrine, então o link não abre para o público. <button class="primary" id="pubNow" style="margin-top:8px;width:100%">Publicar agora</button></div>`}
    ${p.photos?.length ? "" : `<div class="note">Sem foto, o anúncio chama muito menos atenção. Adicione em ✏️ Editar.</div>`}
    <div id="artBox"></div>
    <div class="card"><h3>📸 Instagram (feed/stories)</h3><textarea id="capIg">${esc(captionFor(p, b, linkIg, true))}</textarea>
      <div class="actions-row"><button data-copy="capIg">Copiar texto</button><button class="primary" data-share="capIg">Compartilhar${p.photos?.length ? " com foto" : ""}</button></div></div>
    <div class="card"><h3>🟢 Status do WhatsApp</h3><textarea id="capSt">${esc(captionFor(p, b, linkSt, true))}</textarea>
      <div class="actions-row"><button data-copy="capSt">Copiar texto</button><button class="primary" data-share="capSt">Compartilhar${p.photos?.length ? " com foto" : ""}</button></div></div>
    <div class="card"><h3>💬 Mensagem para um cliente</h3><textarea id="capWa">${esc(captionFor(p, b, linkWa, false))}</textarea>
      <div class="actions-row"><button data-copy="capWa">Copiar texto</button><button class="primary" data-go-buyers="1">Avisar compatíveis</button></div>
      <p class="small muted">“Avisar compatíveis” prepara uma mensagem para cada cliente da sua base que combina com este imóvel (você aprova em Aprovar).</p></div>`);
  renderArtBox(p, b);
  $("#pubNow")?.addEventListener("click", async () => { try { await api(`/properties/${p.id}/publish`, { method: "POST", body: { published: true } }); p.published = true; toast("Publicado na vitrine"); divulgarSheetReopen(p); } catch (e) { toast(e.message); } });
  $$("[data-copy]").forEach((x) => x.addEventListener("click", async () => { try { await navigator.clipboard.writeText($("#" + x.dataset.copy).value); toast("Texto copiado"); } catch { toast("Selecione o texto e copie"); } }));
  $$("[data-share]").forEach((x) => x.addEventListener("click", async () => {
    const text = $("#" + x.dataset.share).value;
    try { localStorage.setItem("imob_links_shared", "1"); } catch {}
    try {
      if (p.photos?.length && navigator.canShare) {
        const blob = await fetch(`/api/public/photos/${p.photos[0]}`).then((r) => r.blob());
        const file = new File([blob], `${p.code}.jpg`, { type: blob.type || "image/jpeg" });
        if (navigator.canShare({ files: [file] })) {
          try { await navigator.clipboard.writeText(text); } catch {}
          await navigator.share({ files: [file], text });
          toast("O texto também foi copiado: cole na legenda se o app não preencher.");
          return;
        }
      }
      if (navigator.share) { await navigator.share({ text }); return; }
      await navigator.clipboard.writeText(text); toast("Texto copiado: cole no Instagram ou WhatsApp");
    } catch (e) { if (e.name !== "AbortError") toast("Não foi possível compartilhar; use Copiar texto."); }
  }));
  $("[data-go-buyers]").addEventListener("click", async () => { try { const r = await api(`/properties/${p.id}/notify-buyers`, { method: "POST" }); toast(r.created ? `${r.created} mensagem(ns) prontas em “Aprovar”.` : "Nenhum cliente novo para avisar agora."); refreshPending(); } catch (e) { toast(e.message); } });
}
function divulgarSheetReopen(p) { history.back(); setTimeout(() => divulgarSheet(p), 80); }


// ---------------------------------------------------------------- CRM C2S
async function loadC2S() {
  const c = await api("/integrations/c2s");
  const r = c.last_result || {};
  $("#c2sBox").innerHTML = !c.configured
    ? `<p class="small">Ainda não conectado. Para receber automaticamente os leads que a imobiliária distribui no C2S:</p>
       <ol class="small"><li>Peça à imobiliária um <b>token da API do C2S</b> (gerado numa conta master do C2S).</li>
       <li>No Render → serviço → <b>Environment</b>, adicione <code>C2S_TOKEN</code> com esse token.</li>
       <li>Opcional: <code>C2S_SELLER_EMAIL</code> com o seu e-mail no C2S, para trazer só os leads distribuídos para você.</li></ol>
       <p class="small muted">O app só <b>lê</b> os leads; não altera nada no C2S nem mexe nas integrações da imobiliária.</p>`
    : `<p class="small">✅ Conectado${c.seller_filter ? ` · só leads de <b>${esc(c.seller_filter)}</b>` : " · todos os leads do token"}.</p>
       <p class="small muted">Última leitura: ${c.last_run ? dt(c.last_run) : "ainda não"}${r.read != null ? ` · ${r.created || 0} novo(s), ${r.linked || 0} já existente(s)` : ""}${r.error ? `<br><span class="err">${esc(r.error)}</span>` : ""}</p>
       <p class="small muted">Lê sozinho a cada ciclo do agente. Leads novos (até 48h) chegam com a resposta pronta em “Aprovar”; os antigos entram só como cadastro.</p>
       ${canOperate() ? '<button class="primary block" id="c2sSync" style="width:100%">🔄 Buscar leads agora</button>' : ""}`;
  $("#c2sSync")?.addEventListener("click", async (e) => {
    e.target.disabled = true; e.target.textContent = "Buscando…";
    try { const s = await api("/integrations/c2s/sync", { method: "POST" }); toast(s.error ? s.error : `${s.read} lido(s): ${s.created} novo(s), ${s.linked} já existiam.`); refreshPending(); loadC2S(); }
    catch (err) { toast(err.message); e.target.disabled = false; }
  });
}


// ---------------------------------------------------------------- Instagram
async function loadInstagram() {
  const c = await api("/integrations/instagram");
  const props = canOperate() ? await api("/properties?status=disponivel").catch(() => []) : [];
  const rules = c.rules?.rules || [];
  const hook = c.webhook_url && c.webhook_url.startsWith("http") ? c.webhook_url : location.origin + "/api/webhooks/instagram";
  const setup = `<details class="small"><summary>Como conectar (feito uma vez, com a conta da corretora)</summary><ol>
    <li>Instagram da corretora como conta <b>profissional</b> (Comercial ou Criador).</li>
    <li>Em <b>developers.facebook.com</b>, criar um app → produto <b>Instagram</b> → “API do Instagram com login do Instagram”.</li>
    <li>Gerar o <b>token de acesso</b> da conta e anotar o <b>ID da conta</b>; copiar a <b>chave secreta do app do Instagram</b>.</li>
    <li>Em Webhooks, usar a URL <code>${esc(hook)}</code> e o token de verificação <code>IG_VERIFY_TOKEN</code> (está no Render → Environment); assinar os campos <b>comments</b> e <b>messages</b>.</li>
    <li>No Render → Environment: <code>IG_ACCESS_TOKEN</code>, <code>IG_ACCOUNT_ID</code>, <code>IG_APP_SECRET</code> e <code>PUBLIC_URL</code> (o endereço do app).</li>
    <li>Pedir à Meta o acesso <b>avançado</b> às permissões <code>instagram_business_manage_comments</code> e <code>instagram_business_manage_messages</code> (análise do app + verificação da empresa).</li></ol>
    <p class="muted">Enquanto a Meta não aprova, funciona só com contas que têm função no app (bom para testar).</p></details>`;
  const status = !c.configured ? `<p class="small">Ainda não conectado.</p>`
    : `<p class="small">✅ Conectado${c.signature_ready ? "" : ' · <span class="err">falta IG_APP_SECRET (webhooks serão recusados)</span>'}${c.refresh_error ? ` · <span class="err">renovação do token falhou (${esc(c.refresh_error)})</span>` : ""}</p>
       ${canOperate() ? '<button id="igTest" class="block" style="width:100%;margin-bottom:8px">Testar conexão</button>' : ""}`;
  const propOpts = (sel) => `<option value="">Qualquer post (vai para a vitrine)</option>` + props.map((p) => `<option value="${esc(p.code)}" ${p.code === sel ? "selected" : ""}>${esc(p.code)} · ${esc(p.neighborhood)}${p.published ? "" : " (não publicado)"}</option>`).join("");
  const ruleRow = (r) => `<div class="item rule">
      <input name="keyword" value="${esc(r.keyword || "")}" placeholder="Palavra (ex.: QUERO)" maxlength="30">
      <select name="property_code" style="margin-top:6px">${propOpts(r.property_code)}</select>
      <textarea name="message" style="margin-top:6px" placeholder="Mensagem do direct; use {nome} e {link}">${esc(r.message || "")}</textarea>
      <button class="del-rule" style="margin-top:6px;width:100%">Tirar esta palavra</button></div>`;
  $("#igBox").innerHTML = `${status}
    <p class="small">Quem comentar a palavra num post recebe <b>na hora</b> uma mensagem no direct com o link, e vira cliente no app. É o único tipo de mensagem automática que o Instagram permite: só para quem comentou, 1 por comentário, até 7 dias.</p>
    ${canOperate() ? `<label class="check" style="margin-bottom:8px"><input type="checkbox" id="igAutoDm" ${c.rules?.auto_reply_dm ? "checked" : ""}> <span><b>Responder directs sozinho</b>: o agente responde na hora quem mandar mensagem, faz as perguntas de qualificação e envia os imóveis compatíveis com link (grátis, dentro das 24 h do Instagram). Visitas e propostas continuam esperando você.</span></label>
    <label class="check"><input type="checkbox" id="igOn" ${c.rules?.enabled !== false ? "checked" : ""}> <span>Respostas automáticas a comentários ligadas</span></label>
    <div id="igRules">${rules.map(ruleRow).join("")}</div>
    <div class="actions-row"><button id="igAdd">＋ Palavra</button><button class="primary" id="igSave">Salvar</button></div>
    <p class="small muted">Dica de post: “Comente <b>QUERO</b> que te mando fotos e valor no direct.” Ao salvar, você aprova o texto das mensagens automáticas.</p>` : ""}
    ${setup}`;
  if (!canOperate()) return;
  const collect = () => $$("#igRules .rule").map((el) => ({ keyword: el.querySelector('[name="keyword"]').value.trim(), property_code: el.querySelector('[name="property_code"]').value || null, message: el.querySelector('[name="message"]').value }));
  const bindDel = () => $$(".del-rule").forEach((b) => (b.onclick = () => { const row = b.closest(".rule"); row.parentNode.removeChild(row); }));
  bindDel();
  $("#igAdd").addEventListener("click", () => { $("#igRules").insertAdjacentHTML("beforeend", ruleRow({ keyword: "", message: "Oi, {nome}! Aqui estão os detalhes: {link}" })); bindDel(); });
  $("#igSave").addEventListener("click", async () => {
    const rs = collect().filter((r) => r.keyword);
    try { await api("/integrations/instagram/rules", { method: "PUT", body: { enabled: $("#igOn").checked, auto_reply_dm: $("#igAutoDm").checked, rules: rs } }); toast("Respostas do Instagram salvas"); loadInstagram(); } catch (e) { toast(e.message); }
  });
  $("#igTest")?.addEventListener("click", async () => { try { const r = await api("/integrations/instagram/test", { method: "POST" }); toast(`Conectado como @${r.account.username}`); } catch (e) { toast(e.message); } });
}


// ---------------------------------------------------------------- importar imóveis por planilha
const PROP_TEMPLATE = "codigo;titulo;bairro;tipo;quartos;suites;vagas;area;preco;condominio;iptu;estado;caracteristicas;descricao\n" +
  "AP-101;Apartamento 3 quartos com varanda;Icaraí;apartamento;3;1;1;95;850000;1200;3000;bom;varanda, elevador, portaria 24h;Sol da manhã, perto da praia\n" +
  ";Casa em condomínio;Itaipu;casa;4;2;2;220;1.200.000,00;550;;reformado;piscina, quintal;\n";
function importPropSheet() {
  openSheet(`<h1>Importar imóveis</h1>
    <ol class="small">
      <li>Toque em <b>Baixar modelo</b> e abra no Excel ou no Google Sheets.</li>
      <li>Apague os 2 exemplos e preencha uma linha por imóvel. <b>Obrigatórios: bairro e preço.</b> O resto é opcional (sem código, o app cria um).</li>
      <li>Salve como <b>CSV</b>: Excel → <i>Salvar como → CSV</i>; Google Sheets → <i>Arquivo → Fazer download → CSV</i>.</li>
      <li>Escolha o arquivo abaixo e toque em <b>Importar</b>.</li>
    </ol>
    <button class="block" id="dlTemplate" style="width:100%;margin-bottom:12px">⬇ Baixar modelo</button>
    <form id="ipForm" class="stack"><input type="file" name="file" accept=".csv,text/csv" required>
      <label class="check"><input type="checkbox" name="publish_all" checked> <span>Já publicar todos na vitrine</span></label>
      <button class="primary big">Importar</button></form>
    <p class="small muted">Preço pode estar como 850000, 850.000,00, R$ 850 mil ou 1,2 milhão. Fotos você coloca depois, em ✏️ Editar. Imóveis com código já cadastrado são ignorados.</p>
    <div id="ipResult"></div>`);
  $("#dlTemplate").addEventListener("click", () => {
    const blob = new Blob(["﻿" + PROP_TEMPLATE], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "modelo-imoveis.csv";
    document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.parentNode.removeChild(a); }, 500);
  });
  $("#ipForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = new FormData(e.target); const file = f.get("file");
    if (!file || !file.size) return;
    let text = await file.text();
    if (text.includes("�")) { // planilha salva em ANSI/Windows-1252 (Excel antigo)
      text = new TextDecoder("windows-1252").decode(await file.arrayBuffer());
    }
    const btn = e.target.querySelector("button"); btn.disabled = true;
    try {
      const r = await api("/properties/import", { method: "POST", body: { csv: text, publish_all: !!f.get("publish_all") } });
      $("#ipResult").innerHTML = `<div class="card"><b>✅ ${r.created} imóvel(is) importado(s)</b>${r.duplicates ? `<br>${r.duplicates} já existiam (ignorados)` : ""}${r.buyers_messages ? `<br>💬 ${r.buyers_messages} mensagem(ns) para clientes compatíveis em “Aprovar”` : ""}${r.errors.length ? `<br><span class="err">${r.errors.map((x) => `Linha ${x.linha}: ${esc(x.erro)}`).join("<br>")}</span>` : ""}</div>`;
      toast(`${r.created} imóvel(is) importado(s)`); refreshPending();
    } catch (err) { toast(err.message); }
    btn.disabled = false;
  });
}


// ---------------------------------------------------------------- artes para posts (geradas no próprio aparelho, grátis)
const ART_COLORS = [["#b08d57", "Dourado"], ["#0f6e6e", "Verde-azulado"], ["#1e3a5f", "Azul-marinho"], ["#7a1f3d", "Vinho"], ["#1d1d1f", "Preto"]];
const ART_TPLS = [["luxo", "Luxo"], ["elegante", "Elegante"], ["galeria", "Galeria"], ["impacto", "Impacto"]];
const ART = { format: "carrossel", tpl: "luxo", color: "#b08d57", photo: 0, showPrice: false, hooks: {} };
const FF = 'Montserrat, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
const DARK = "#17191e", GRAY = "#6b7280";
let artFontsReady = null;
function artFonts() {
  if (!artFontsReady) artFontsReady = document.fonts ? Promise.all([...[500, 600, 700, 800].map((w) => `${w} 40px Montserrat`), '500 40px "Playfair Display"', '700 40px "Playfair Display"', 'italic 500 40px "Playfair Display"'].map((f) => document.fonts.load(f))).catch(() => {}) : Promise.resolve();
  return artFontsReady;
}
async function igKeyword(p) {
  try {
    const c = await api("/integrations/instagram");
    const rules = c.rules?.rules || [];
    return (rules.find((r) => r.property_code === p.code) || rules.find((r) => !r.property_code) || {}).keyword || "QUERO";
  } catch { return "QUERO"; }
}
function loadImg(src) { return new Promise((ok, err) => { const i = new Image(); i.onload = () => ok(i); i.onerror = err; i.src = src; }); }
const artImgCache = new Map();
function artImg(id) { if (!artImgCache.has(id)) artImgCache.set(id, loadImg(`/api/public/photos/${id}`).catch(() => null)); return artImgCache.get(id); }
function coverDraw(ctx, img, x, y, w, h) { const r = Math.max(w / img.width, h / img.height), iw = img.width * r, ih = img.height * r; ctx.save(); ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip(); ctx.drawImage(img, x + (w - iw) / 2, y + (h - ih) / 2, iw, ih); ctx.restore(); }
function wrapLines(ctx, text, maxW, maxLines) {
  const words = String(text || "").split(/\s+/), lines = []; let cur = "";
  for (const w of words) { const t = cur ? cur + " " + w : w; if (ctx.measureText(t).width <= maxW) cur = t; else { if (cur) lines.push(cur); cur = w; } if (lines.length === maxLines) break; }
  if (cur && lines.length < maxLines) lines.push(cur);
  if (lines.length === maxLines && words.join(" ").length > lines.join(" ").length) { let l = lines[maxLines - 1]; while (ctx.measureText(l + "…").width > maxW && l.length) l = l.slice(0, -1); lines[maxLines - 1] = l.trim() + "…"; }
  return lines;
}
function rrect(ctx, x, y, w, h, r) { ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }
function specsLine(p) { return [`${p.bedrooms} quarto${p.bedrooms === 1 ? "" : "s"}`, p.suites ? `${p.suites} suíte${p.suites > 1 ? "s" : ""}` : "", p.parking ? `${p.parking} vaga${p.parking > 1 ? "s" : ""}` : "", p.area_m2 ? `${Math.round(p.area_m2)} m²` : ""].filter(Boolean).join("  •  "); }
function specItems(p) { return [[p.bedrooms, p.bedrooms === 1 ? "quarto" : "quartos"], [p.suites, p.suites === 1 ? "suíte" : "suítes"], [p.parking, p.parking === 1 ? "vaga" : "vagas"], [p.area_m2 ? Math.round(p.area_m2) : 0, "m²"]].filter(([n]) => n > 0); }
function cleanTitle(p) { return String(p.title || "").replace(/\s*\(FICT[IÍ]CIO\)/i, "").trim(); }
function shade(hex, f) { const n = parseInt(hex.slice(1), 16), m = (c) => Math.round(f < 0 ? c * (1 + f) : c + (255 - c) * f); return `rgb(${m(n >> 16)},${m((n >> 8) & 255)},${m(n & 255)})`; }
function setFont(ctx, w, size, ls = 0) { ctx.font = `${w} ${size}px ${FF}`; if ("letterSpacing" in ctx) ctx.letterSpacing = `${ls}px`; }
function txt(ctx, s, x, y, { w = 700, size = 32, color = "#fff", align = "left", ls = 0, shadow = 0 } = {}) {
  setFont(ctx, w, size, ls); ctx.fillStyle = color; ctx.textAlign = align;
  if (shadow) { ctx.shadowColor = "rgba(0,0,0,.5)"; ctx.shadowBlur = shadow; ctx.shadowOffsetY = 2; }
  ctx.fillText(s, x, y);
  ctx.shadowColor = "transparent"; ctx.shadowBlur = 0; ctx.shadowOffsetY = 0; ctx.textAlign = "left"; setFont(ctx, w, size, 0);
}
function fitSize(ctx, s, w, size, maxW, min = 18, ls = 0) { let sz = size; setFont(ctx, w, sz, ls); while (ctx.measureText(s).width > maxW && sz > min) { sz -= 2; setFont(ctx, w, sz, ls); } setFont(ctx, w, sz, 0); return sz; }
function brandSign(b) { return { name: b.brokerage || "", creci: b.creci ? `CRECI ${b.creci}` : "" }; }
function photoOr(A, img, x, y, w, h) {
  const { ctx } = A;
  if (img) return coverDraw(ctx, img, x, y, w, h);
  const g = ctx.createLinearGradient(x, y, x + w, y + h); g.addColorStop(0, shade(A.accent, 0.15)); g.addColorStop(1, shade(A.accent, -0.7)); ctx.fillStyle = g; ctx.fillRect(x, y, w, h);
}
// faixa "Comente QUERO e receba ... no direct", com a palavra-chave em destaque
function ctaBar(ctx, x, y, w, h, kw, bg, fg, r) {
  ctx.fillStyle = bg; rrect(ctx, x, y, w, h, r); ctx.fill();
  const tails = ["e receba fotos e valores no direct", "e receba tudo no direct", "e receba no direct"];
  let size = 31, tail = tails[0], m;
  const measure = () => { setFont(ctx, 600, size); const a = ctx.measureText("Comente ").width, c = ctx.measureText(" " + tail).width; setFont(ctx, 800, size, 1); const k = ctx.measureText(kw).width + size * 0.9; return [a, k, c]; };
  for (const t of tails) { tail = t; size = 31; m = measure(); while (m[0] + m[1] + m[2] > w - 56 && size > 24) { size -= 1; m = measure(); } if (m[0] + m[1] + m[2] <= w - 56) break; }
  let cx = x + (w - (m[0] + m[1] + m[2])) / 2; const mid = y + h / 2, base = mid + size * 0.36;
  txt(ctx, "Comente", cx, base, { w: 600, size, color: fg }); cx += m[0];
  ctx.fillStyle = fg; rrect(ctx, cx, mid - size * 0.88, m[1], size * 1.76, size * 0.88); ctx.fill();
  txt(ctx, kw, cx + m[1] / 2, base, { w: 800, size, color: bg, align: "center", ls: 1 }); cx += m[1];
  txt(ctx, " " + tail, cx, base, { w: 600, size, color: fg });
}
function pill(ctx, s, x, y, { bg, fg, size = 22, align = "left" }) {
  setFont(ctx, 800, size, 3); const w = ctx.measureText(s).width + size * 2, h = size * 2.3; setFont(ctx, 800, size);
  const px = align === "right" ? x - w : x;
  ctx.fillStyle = bg; rrect(ctx, px, y, w, h, h / 2); ctx.fill();
  txt(ctx, s, px + w / 2, y + h / 2 + size * 0.36, { w: 800, size, color: fg, align: "center", ls: 3 });
  return h;
}

// 1) Elegante: foto inteira + cartão branco com os dados
function tplElegante(A) {
  const { ctx, W, H, story, accent, p, b, kw } = A;
  photoOr(A, A.imgs[0], 0, 0, W, H);
  const tg = ctx.createLinearGradient(0, 0, 0, story ? 420 : 280); tg.addColorStop(0, "rgba(0,0,0,.55)"); tg.addColorStop(1, "rgba(0,0,0,0)"); ctx.fillStyle = tg; ctx.fillRect(0, 0, W, story ? 420 : 280);
  const pad = 56, top = story ? 200 : 52, s = brandSign(b);
  if (s.name) txt(ctx, s.name, pad, top + 36, { w: 700, size: fitSize(ctx, s.name, 700, 30, W * 0.55), shadow: 12 });
  pill(ctx, "À VENDA", W - pad, top, { bg: "#fff", fg: accent, size: 20, align: "right" });

  const cx = 40, cw = W - 80, ip = 48, inner = cw - 2 * ip, specs = specItems(p);
  setFont(ctx, 800, 48); const lines = wrapLines(ctx, A.title, inner, 2);
  const specH = specs.length ? 150 : 0, ctaH = 104;
  const h = 68 + 66 + (lines.length - 1) * 58 + 34 + specH + 112 + 34 + ctaH;
  const y0 = H - (story ? 290 : 40) - h;
  ctx.save(); ctx.shadowColor = "rgba(0,0,0,.28)"; ctx.shadowBlur = 48; ctx.shadowOffsetY = 12; ctx.fillStyle = "#fff"; rrect(ctx, cx, y0, cw, h, 30); ctx.fill(); ctx.restore();
  const L = cx + ip;
  txt(ctx, `${p.neighborhood} · Niterói`.toUpperCase(), L, y0 + 68, { w: 700, size: 22, color: accent, ls: 4 });
  let y = y0 + 68 + 66;
  for (const l of lines) { txt(ctx, l, L, y, { w: 800, size: 48, color: DARK }); y += 58; }
  y += -58 + 34;
  const rule = (yy) => { ctx.fillStyle = "#e7e9ee"; ctx.fillRect(L, yy, inner, 2); };
  rule(y);
  if (specs.length) {
    const colW = inner / specs.length;
    specs.forEach(([n, lab], i) => {
      const mx = L + colW * i + colW / 2;
      txt(ctx, String(n), mx, y + 74, { w: 800, size: 46, color: DARK, align: "center" });
      txt(ctx, lab.toUpperCase(), mx, y + 112, { w: 600, size: 18, color: GRAY, align: "center", ls: 3 });
      if (i) { ctx.fillStyle = "#e7e9ee"; ctx.fillRect(L + colW * i, y + 34, 2, 84); }
    });
    y += specH; rule(y);
  }
  txt(ctx, "VALOR DE VENDA", L, y + 46, { w: 700, size: 18, color: GRAY, ls: 3 });
  txt(ctx, A.price, L, y + 112, { w: 800, size: fitSize(ctx, A.price, 800, 60, inner * 0.6), color: accent });
  if (s.name) txt(ctx, s.name, L + inner, y + 74, { w: 700, size: fitSize(ctx, s.name, 700, 24, inner * 0.38), color: DARK, align: "right" });
  if (s.creci) txt(ctx, s.creci, L + inner, y + 106, { w: 500, size: 20, color: GRAY, align: "right" });
  const cy = y0 + h - ctaH;
  ctx.save(); rrect(ctx, cx, y0, cw, h, 30); ctx.clip(); ctaBar(ctx, cx, cy, cw, ctaH, kw, accent, "#fff", 0); ctx.restore();
}

// 2) Galeria: mosaico de fotos + painel claro
function tplGaleria(A) {
  const { ctx, W, H, story, accent, p, b, kw, imgs } = A;
  ctx.fillStyle = "#f7f5f0"; ctx.fillRect(0, 0, W, H);
  const ph = story ? 1160 : 700, gap = 8;
  if (imgs.length >= 3) { const bw = Math.round((W - gap) * 0.62), sh = (ph - gap) / 2; photoOr(A, imgs[0], 0, 0, bw, ph); photoOr(A, imgs[1], bw + gap, 0, W - bw - gap, sh); photoOr(A, imgs[2], bw + gap, sh + gap, W - bw - gap, sh); }
  else if (imgs.length === 2) { const hw = (W - gap) / 2; photoOr(A, imgs[0], 0, 0, hw, ph); photoOr(A, imgs[1], hw + gap, 0, hw, ph); }
  else photoOr(A, imgs[0], 0, 0, W, ph);
  const pad = 64, s = brandSign(b);
  pill(ctx, "À VENDA", pad, story ? 200 : 48, { bg: accent, fg: "#fff", size: 20 });
  let y = ph;
  ctx.fillStyle = accent; ctx.fillRect(pad, y + 52, 72, 6);
  txt(ctx, `${p.neighborhood} · Niterói`.toUpperCase(), pad, y + 108, { w: 700, size: 24, color: accent, ls: 4 });
  setFont(ctx, 800, 50); const lines = wrapLines(ctx, A.title, W - 2 * pad, 2);
  y += 108 + 66; for (const l of lines) { txt(ctx, l, pad, y, { w: 800, size: 50, color: DARK }); y += 60; } y -= 60;
  const sl = specItems(p).map(([n, l]) => `${n} ${l}`).join("   ·   ");
  if (sl) { y += 54; txt(ctx, sl, pad, y, { w: 600, size: fitSize(ctx, sl, 600, 28, W - 2 * pad), color: "#4b5160" }); }
  y += 92; txt(ctx, A.price, pad, y, { w: 800, size: fitSize(ctx, A.price, 800, 66, W - 2 * pad), color: accent });
  const signY = H - (story ? 270 : 50), ctaY = signY - 44 - 96;
  ctaBar(ctx, pad, ctaY, W - 2 * pad, 96, kw, accent, "#fff", 48);
  const sg = [s.name, s.creci].filter(Boolean).join("  ·  ");
  if (sg) txt(ctx, sg, W / 2, signY, { w: 600, size: fitSize(ctx, sg, 600, 22, W - 2 * pad), color: GRAY, align: "center", ls: 1 });
}

// 3) Impacto: foto inteira escura, bairro e preço grandes
function tplImpacto(A) {
  const { ctx, W, H, story, accent, p, b, kw } = A;
  photoOr(A, A.imgs[0], 0, 0, W, H);
  const g = ctx.createLinearGradient(0, H * 0.3, 0, H); g.addColorStop(0, "rgba(8,9,12,0)"); g.addColorStop(0.45, "rgba(8,9,12,.62)"); g.addColorStop(1, "rgba(8,9,12,.94)"); ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  const tg = ctx.createLinearGradient(0, 0, 0, 300); tg.addColorStop(0, "rgba(0,0,0,.45)"); tg.addColorStop(1, "rgba(0,0,0,0)"); ctx.fillStyle = tg; ctx.fillRect(0, 0, W, 300);
  const pad = 64, top = story ? 200 : 56, s = brandSign(b);
  txt(ctx, "À VENDA", pad, top + 30, { w: 800, size: 26, ls: 8, shadow: 10 });
  ctx.fillStyle = accent; ctx.fillRect(pad, top + 50, 64, 6);
  if (s.name) txt(ctx, s.name, W - pad, top + 30, { w: 600, size: fitSize(ctx, s.name, 600, 24, W * 0.45), align: "right", shadow: 10 });
  const signY = H - (story ? 270 : 56), ctaY = signY - 46 - 96;
  ctaBar(ctx, pad, ctaY, W - 2 * pad, 96, kw, "#fff", accent, 48);
  const sg = [s.name, s.creci].filter(Boolean).join("  ·  ");
  if (sg) txt(ctx, sg, W / 2, signY, { w: 500, size: fitSize(ctx, sg, 500, 22, W - 2 * pad), color: "rgba(255,255,255,.75)", align: "center", ls: 1 });
  const psz = fitSize(ctx, A.price, 800, 76, W - 2 * pad - 60); setFont(ctx, 800, psz); const pw = ctx.measureText(A.price).width;
  const pTop = ctaY - 56 - psz * 1.3;
  ctx.fillStyle = accent; rrect(ctx, pad, pTop, pw + 56, psz * 1.3, 16); ctx.fill();
  txt(ctx, A.price, pad + 28, pTop + psz * 1.3 / 2 + psz * 0.36, { w: 800, size: psz });
  let y = pTop - 34;
  const sl = specItems(p).map(([n, l]) => `${n} ${l}`).join("  |  ");
  if (sl) { txt(ctx, sl, pad, y, { w: 600, size: fitSize(ctx, sl, 600, 30, W - 2 * pad), color: "rgba(255,255,255,.92)", shadow: 8 }); y -= 56; }
  txt(ctx, A.title, pad, y, { w: 500, size: fitSize(ctx, A.title, 500, 32, W - 2 * pad), color: "rgba(255,255,255,.85)", shadow: 8 }); y -= 50;
  const bairro = p.neighborhood.toUpperCase();
  txt(ctx, bairro, pad - 4, y, { w: 800, size: fitSize(ctx, bairro, 800, 104, W - 2 * pad, 40, 2), ls: 2, shadow: 16 });
}

function briefingFor(p, b, kw) {
  const pub = p.published ? `${location.origin}/imoveis?c=${encodeURIComponent(p.code)}` : "";
  return [`Crie uma arte para Instagram divulgando este imóvel à venda. Quero duas versões: feed (1080×1350) e story (1080×1920), em formato que eu consiga baixar como imagem.`,
    ``, `Dados (use só estes, não invente nada):`,
    `- Imóvel: ${p.title.replace(/\s*\(FICT[IÍ]CIO\)/i, "")}`, `- Bairro: ${p.neighborhood}, Niterói (RJ)`, `- ${specsLine(p).replace(/  •  /g, ", ")}`,
    `- Preço: ${brl(p.price)}${p.condo_fee ? ` · condomínio ${brl(p.condo_fee)}` : ""}${p.iptu_year ? ` · IPTU ${brl(p.iptu_year)}/ano` : ""}`,
    (p.features || []).length ? `- Destaques: ${p.features.join(", ")}` : "", p.description ? `- Descrição: ${p.description}` : "",
    `- Chamada para ação: "Comente ${kw} e receba fotos e valores no direct"`,
    `- Assinatura: ${[b.brokerage, b.creci ? "CRECI " + b.creci : ""].filter(Boolean).join(" · ")}`, pub ? `- Link do anúncio: ${pub}` : "",
    `- Frase de impacto para a capa: "${hookLines(p).join(" ")}"`, ``, `Formato: carrossel de 5 a 10 imagens 1080×1350 (capa com a frase de impacto, fotos com legendas curtas que despertem desejo, ficha do imóvel e chamada final "Comente ${kw}").`, `Estilo: editorial de alto padrão, sofisticado e sedutor: foto como protagonista, fonte serifada elegante nos títulos, pouco texto, cor de destaque ${ART.color}. Use as fotos anexadas; a primeira é a capa.`].filter((x) => x !== "").join("\n");
}
// ---- estilo "Luxo": editorial, fonte serifada, frase de desejo na capa, pouco texto
const SERIF = '"Playfair Display", Georgia, "Times New Roman", serif';
const HOOKS = [
  [/vista (para o |pro )?mar|frente (para o )?mar|beira[- ]mar/, "Acorde todos os dias / com vista para o mar"],
  [/piscina/, "Seu verão / começa em casa"],
  [/gourmet|churrasqueira/, "Receber bem / nunca foi tão fácil"],
  [/quintal|jardim/, "Espaço para viver / do seu jeito"],
  [/reformad/, "Pronto para morar, / é só trazer as malas"],
  [/varanda/, "Uma varanda / para chamar de sua"],
];
const PHOTO_LINES = ["Imagine-se aqui", "Ambientes que acolhem", "Feito para viver bem", "Detalhes que encantam", "Cada canto, uma história", "Seu próximo capítulo"];
function defaultHook(p) {
  const t = [...(p.features || []), p.condition || ""].join(" ").toLowerCase();
  for (const [re, h] of HOOKS) if (re.test(t)) return h;
  return `Seu novo endereço / em ${p.neighborhood}`;
}
function hookLines(p) { return String(ART.hooks[p.code] ?? defaultHook(p)).split("/").map((x) => x.trim()).filter(Boolean).slice(0, 3); }
function serif(ctx, s, x, y, { w = 500, size = 80, color = "#fff", align = "left", italic = false, shadow = 0 } = {}) {
  ctx.font = `${italic ? "italic " : ""}${w} ${size}px ${SERIF}`; if ("letterSpacing" in ctx) ctx.letterSpacing = "0px";
  ctx.fillStyle = color; ctx.textAlign = align;
  if (shadow) { ctx.shadowColor = "rgba(0,0,0,.45)"; ctx.shadowBlur = shadow; ctx.shadowOffsetY = 2; }
  ctx.fillText(s, x, y); ctx.shadowColor = "transparent"; ctx.shadowBlur = 0; ctx.shadowOffsetY = 0; ctx.textAlign = "left";
}
function serifFit(ctx, s, size, maxW, italic = false, w = 500) { let sz = size; do { ctx.font = `${italic ? "italic " : ""}${w} ${sz}px ${SERIF}`; if (ctx.measureText(s).width <= maxW) break; sz -= 2; } while (sz > 30); return sz; }
function gold(A) { return shade(A.accent, 0.45); }
function specCaps(p) { return specItems(p).map(([n, l]) => `${n} ${l}`.toUpperCase()).join("   ·   "); }
function lineRule(ctx, x, y, w, color) { ctx.fillStyle = color; ctx.fillRect(x, y, w, 2); }
function vignette(A, from = 0.38, top = true) {
  const { ctx, W, H } = A;
  const g = ctx.createLinearGradient(0, H * from, 0, H); g.addColorStop(0, "rgba(8,8,10,0)"); g.addColorStop(0.5, "rgba(8,8,10,.62)"); g.addColorStop(1, "rgba(8,8,10,.92)"); ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  if (top) { const t = ctx.createLinearGradient(0, 0, 0, 320); t.addColorStop(0, "rgba(8,8,10,.55)"); t.addColorStop(1, "rgba(8,8,10,0)"); ctx.fillStyle = t; ctx.fillRect(0, 0, W, 320); }
}
function brandTop(A, y) {
  const { ctx, W, b } = A; const s = brandSign(b); if (!s.name) return;
  const name = s.name.toUpperCase(); setFont(ctx, 600, 22, 8); const tw = ctx.measureText(name).width;
  txt(ctx, name, W / 2, y, { w: 600, size: 22, align: "center", ls: 8, shadow: 10 });
  lineRule(ctx, W / 2 - tw / 2 - 70, y - 8, 46, "rgba(255,255,255,.7)"); lineRule(ctx, W / 2 + tw / 2 + 24, y - 8, 46, "rgba(255,255,255,.7)");
}
// capa
function tplLuxo(A) {
  const { ctx, W, H, story, p, kw } = A, pad = 72, G = gold(A);
  photoOr(A, A.imgs[0], 0, 0, W, H); vignette(A, story ? 0.4 : 0.32);
  brandTop(A, story ? 230 : 84);
  const bottom = H - (story ? 300 : 70);
  // chamada
  const ctaH = 92, ctaY = bottom - ctaH;
  ctaLuxo(ctx, pad, ctaY, W - 2 * pad, ctaH, kw, A, ART.showPrice ? "e receba fotos e detalhes no direct" : "e receba o valor no direct");
  let y = ctaY - 56;
  if (ART.showPrice) { serif(ctx, A.price, pad, y, { w: 700, size: serifFit(ctx, A.price, 64, W - 2 * pad, false, 700), color: "#fff", shadow: 10 }); y -= 92; }
  const sc = specCaps(p); if (sc) { txt(ctx, sc, pad, y, { w: 600, size: fitSize(ctx, sc, 600, 22, W - 2 * pad, 16, 3), color: "rgba(255,255,255,.88)", ls: 3, shadow: 8 }); y -= 44; }
  lineRule(ctx, pad, y, 90, G);
  const lines = hookLines(p), hs = Math.min(...lines.map((l, i) => serifFit(ctx, l, story ? 96 : 88, W - 2 * pad, i === lines.length - 1 && lines.length > 1))); y -= 26 + hs * 0.32;
  for (let i = lines.length - 1; i >= 0; i--) { const it = i === lines.length - 1 && lines.length > 1; serif(ctx, lines[i], pad, y, { size: hs, italic: it, color: it ? G : "#fff", shadow: 16 }); y -= hs * 1.12; }
  y -= 6; txt(ctx, `${p.neighborhood} · Niterói`.toUpperCase(), pad, y, { w: 700, size: 22, color: "rgba(255,255,255,.92)", ls: 6, shadow: 8 });
}
function ctaLuxo(ctx, x, y, w, h, kw, A, tail) {
  const G = gold(A);
  ctx.strokeStyle = "rgba(255,255,255,.55)"; ctx.lineWidth = 2; rrect(ctx, x, y, w, h, h / 2); ctx.stroke();
  let size = 28; const m = () => { setFont(ctx, 500, size); const a = ctx.measureText("Comente ").width, c = ctx.measureText(" " + tail).width; setFont(ctx, 800, size, 3); return [a, ctx.measureText(kw).width + size * 1.1, c]; };
  let mm = m(); while (mm[0] + mm[1] + mm[2] > w - 60 && size > 18) { size -= 1; mm = m(); }
  let cx = x + (w - mm[0] - mm[1] - mm[2]) / 2; const mid = y + h / 2, base = mid + size * 0.36;
  txt(ctx, "Comente", cx, base, { w: 500, size }); cx += mm[0];
  ctx.fillStyle = G; rrect(ctx, cx, mid - size * 0.95, mm[1], size * 1.9, size * 0.95); ctx.fill();
  txt(ctx, kw, cx + mm[1] / 2, base, { w: 800, size, color: "#111", align: "center", ls: 3 }); cx += mm[1];
  txt(ctx, " " + tail, cx, base, { w: 500, size });
}
function slideFotoLuxo(A, idx, i, n) {
  const { ctx, W, H, story } = A, pad = 72;
  photoOr(A, A.imgs[idx], 0, 0, W, H); vignette(A, 0.55, false);
  const t = ctx.createLinearGradient(0, 0, 0, 200); t.addColorStop(0, "rgba(0,0,0,.35)"); t.addColorStop(1, "rgba(0,0,0,0)"); ctx.fillStyle = t; ctx.fillRect(0, 0, W, 200);
  txt(ctx, `${String(i).padStart(2, "0")} — ${String(n).padStart(2, "0")}`, W - pad, story ? 230 : 84, { w: 600, size: 20, align: "right", ls: 4, color: "rgba(255,255,255,.9)", shadow: 8 });
  const line = PHOTO_LINES[(i - 2) % PHOTO_LINES.length], yb = H - (story ? 300 : 96);
  serif(ctx, line, pad, yb - 40, { size: serifFit(ctx, line, 64, W - 2 * pad - 60, true), italic: true, shadow: 14 });
  lineRule(ctx, pad, yb, 70, gold(A));
  txt(ctx, `${A.p.neighborhood} · Niterói`.toUpperCase(), pad + 90, yb + 8, { w: 600, size: 18, ls: 5, color: "rgba(255,255,255,.85)" });
  swipeHint(ctx, W, H);
}
function slideFichaLuxo(A) {
  const { ctx, W, H, p } = A, pad = 72, G = gold(A), BG = "#111113";
  ctx.fillStyle = BG; ctx.fillRect(0, 0, W, H);
  const nf = Math.min((p.features || []).length, 6), band = 560 + (A.story ? 570 : 0) + 54 * (3 - Math.ceil(nf / 2)) + (specItems(p).length ? 0 : 170);
  photoOr(A, A.imgs[1] || A.imgs[0], 0, 0, W, band);
  const fg = ctx.createLinearGradient(0, band * 0.35, 0, band); fg.addColorStop(0, "rgba(17,17,19,0)"); fg.addColorStop(1, BG); ctx.fillStyle = fg; ctx.fillRect(0, 0, W, band);
  let y = band + 40;
  txt(ctx, "O IMÓVEL", pad, y, { w: 700, size: 20, color: G, ls: 7 });
  y += 74; const tl = A.title; serif(ctx, tl, pad, y, { size: serifFit(ctx, tl, 58, W - 2 * pad) });
  const specs = specItems(p);
  if (specs.length) {
    y += 60; lineRule(ctx, pad, y, W - 2 * pad, "rgba(255,255,255,.14)");
    const cw = (W - 2 * pad) / specs.length;
    specs.forEach(([n, l], k) => {
      const mx = pad + cw * k + cw / 2;
      serif(ctx, String(n), mx, y + 100, { w: 500, size: 72, color: G, align: "center" });
      txt(ctx, l.toUpperCase(), mx, y + 140, { w: 600, size: 17, color: "rgba(255,255,255,.7)", align: "center", ls: 4 });
      if (k) { ctx.fillStyle = "rgba(255,255,255,.14)"; ctx.fillRect(pad + cw * k, y + 34, 2, 116); }
    });
    y += 180; lineRule(ctx, pad, y, W - 2 * pad, "rgba(255,255,255,.14)");
  }
  const feats = (p.features || []).slice(0, 6);
  if (feats.length) {
    y += 26; const colW = (W - 2 * pad) / 2;
    feats.forEach((f, k) => {
      const x = pad + (k % 2) * colW, yy = y + 46 + Math.floor(k / 2) * 54, t = f.charAt(0).toUpperCase() + f.slice(1);
      lineRule(ctx, x, yy - 10, 22, G);
      txt(ctx, t, x + 38, yy, { w: 500, size: fitSize(ctx, t, 500, 28, colW - 50), color: "rgba(255,255,255,.92)" });
    });
    y += 54 * Math.ceil(feats.length / 2);
  }
  const yb = H - 70;
  if (ART.showPrice) {
    txt(ctx, "VALOR", pad, yb - 80, { w: 700, size: 18, color: G, ls: 6 });
    serif(ctx, A.price, pad, yb, { w: 700, size: serifFit(ctx, A.price, 62, (W - 2 * pad) * 0.6, false, 700) });
  } else {
    txt(ctx, "VALOR", pad, yb - 80, { w: 700, size: 18, color: G, ls: 6 });
    serif(ctx, "Sob consulta no direct", pad, yb, { size: serifFit(ctx, "Sob consulta no direct", 48, (W - 2 * pad) * 0.62, true), italic: true });
  }
  const extra = ART.showPrice ? [p.condo_fee ? `Condomínio ${brl(p.condo_fee)}` : "", p.iptu_year ? `IPTU ${brl(p.iptu_year)}/ano` : ""].filter(Boolean) : [];
  extra.forEach((e, k) => txt(ctx, e, W - pad, yb - 34 + k * 36 - (extra.length - 1) * 36, { w: 500, size: 22, color: "rgba(255,255,255,.7)", align: "right" }));
  swipeHint(ctx, W, band);
}
function slideCtaLuxo(A) {
  const { ctx, W, H, kw, b, story } = A, G = gold(A), cx = W / 2;
  photoOr(A, A.imgs[0], 0, 0, W, H);
  ctx.fillStyle = "rgba(10,10,12,.78)"; ctx.fillRect(0, 0, W, H);
  let y = H * (story ? 0.36 : 0.3);
  serif(ctx, "Gostou?", cx, y, { size: 110, align: "center" });
  y += 86; serif(ctx, "Ele pode ser seu.", cx, y, { size: 58, italic: true, color: G, align: "center" });
  y += 120; txt(ctx, "COMENTE", cx, y, { w: 700, size: 22, align: "center", ls: 10, color: "rgba(255,255,255,.85)" });
  const ks = fitSize(ctx, kw, 800, 96, W - 300, 40, 8); setFont(ctx, 800, ks, 8); const kwW = ctx.measureText(kw).width + 120;
  y += 34; ctx.fillStyle = G; rrect(ctx, cx - kwW / 2, y, kwW, ks * 1.7, ks * 0.85); ctx.fill();
  txt(ctx, kw, cx, y + ks * 0.85 + ks * 0.36, { w: 800, size: ks, color: "#111", align: "center", ls: 8 });
  y += ks * 1.7 + 80;
  txt(ctx, ART.showPrice ? "e receba fotos, detalhes e horários de visita" : "e receba o valor e todos os detalhes", cx, y, { w: 500, size: 30, align: "center", color: "rgba(255,255,255,.9)" });
  txt(ctx, "no seu direct", cx, y + 44, { w: 500, size: 30, align: "center", color: "rgba(255,255,255,.9)" });
  const s = brandSign(b), by = H - (story ? 300 : 120);
  lineRule(ctx, cx - 40, by - 86, 80, G);
  if (s.name) serif(ctx, s.name, cx, by - 20, { size: serifFit(ctx, s.name, 44, W - 200), align: "center" });
  txt(ctx, [s.creci, "Niterói · RJ"].filter(Boolean).join("   ·   ").toUpperCase(), cx, by + 26, { w: 600, size: 18, align: "center", ls: 4, color: "rgba(255,255,255,.7)" });
}

// ---- carrossel (formato principal): capa → fotos → ficha do imóvel → chamada final
function carouselSlides(p) {
  const n = Math.min((p.photos || []).length, 7);
  return [{ k: "capa" }, ...Array.from({ length: Math.max(n - 1, 0) }, (_, i) => ({ k: "foto", i: i + 1 })), { k: "ficha" }, { k: "cta" }];
}
function swipeHint(ctx, W, H) {
  const r = 30, x = W - 34 - r, y = H / 2;
  ctx.fillStyle = "rgba(0,0,0,.22)"; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,.9)"; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.stroke();
  ctx.lineWidth = 3.5; ctx.lineCap = "round"; ctx.lineJoin = "round";
  ctx.beginPath(); ctx.moveTo(x - 5, y - 11); ctx.lineTo(x + 7, y); ctx.lineTo(x - 5, y + 11); ctx.stroke();
}
function counter(ctx, W, i, n) {
  const s = `${i}/${n}`; setFont(ctx, 700, 22, 1); const w = ctx.measureText(s).width + 36;
  ctx.fillStyle = "rgba(0,0,0,.45)"; rrect(ctx, W - 48 - w, 48, w, 48, 24); ctx.fill();
  txt(ctx, s, W - 48 - w / 2, 80, { w: 700, size: 22, align: "center", ls: 1 });
}
function slideFoto(A, idx, i, n) {
  const { ctx, W, H, b } = A;
  photoOr(A, A.imgs[idx], 0, 0, W, H);
  const g = ctx.createLinearGradient(0, H - 260, 0, H); g.addColorStop(0, "rgba(0,0,0,0)"); g.addColorStop(1, "rgba(0,0,0,.55)"); ctx.fillStyle = g; ctx.fillRect(0, H - 260, W, 260);
  counter(ctx, W, i, n);
  const s = brandSign(b), sg = [s.name, s.creci].filter(Boolean).join("  ·  ");
  if (sg) txt(ctx, sg, 56, H - 56, { w: 600, size: 22, color: "rgba(255,255,255,.9)", ls: 1, shadow: 8 });
  txt(ctx, `${A.p.neighborhood} · Niterói`.toUpperCase(), W - 56, H - 56, { w: 700, size: 20, color: "rgba(255,255,255,.9)", ls: 3, align: "right", shadow: 8 });
  swipeHint(ctx, W, H);
}
function slideFicha(A) {
  const { ctx, W, H, accent, p } = A, pad = 72;
  ctx.fillStyle = "#f7f5f0"; ctx.fillRect(0, 0, W, H);
  const nf = Math.min((p.features || []).length, 6), band = 300 + 52 * (3 - Math.ceil(nf / 2)) + (specItems(p).length ? 0 : 190) + (nf ? 0 : 92);
  photoOr(A, A.imgs[1] || A.imgs[0], 0, 0, W, band);
  let y = band + 80;
  txt(ctx, "FICHA DO IMÓVEL", pad, y, { w: 700, size: 24, color: accent, ls: 5 });
  setFont(ctx, 800, 46); const tl = wrapLines(ctx, A.title, W - 2 * pad, 2);
  y += 66; for (const l of tl) { txt(ctx, l, pad, y, { w: 800, size: 46, color: DARK }); y += 56; } y -= 56;
  const specs = specItems(p);
  if (specs.length) {
    y += 40; const gap = 16, bw = (W - 2 * pad - gap * (specs.length - 1)) / specs.length;
    specs.forEach(([nn, lab], k) => {
      const x = pad + k * (bw + gap); ctx.fillStyle = "#fff"; rrect(ctx, x, y, bw, 150, 20); ctx.fill();
      txt(ctx, String(nn), x + bw / 2, y + 78, { w: 800, size: 50, color: accent, align: "center" });
      txt(ctx, lab.toUpperCase(), x + bw / 2, y + 118, { w: 600, size: 18, color: GRAY, align: "center", ls: 3 });
    });
    y += 150;
  }
  const feats = (p.features || []).slice(0, 6);
  if (feats.length) {
    y += 70; txt(ctx, "DESTAQUES", pad, y, { w: 700, size: 22, color: GRAY, ls: 4 }); y += 22;
    const colW = (W - 2 * pad) / 2;
    feats.forEach((f, k) => {
      const x = pad + (k % 2) * colW, yy = y + 52 + Math.floor(k / 2) * 52;
      ctx.fillStyle = accent; ctx.beginPath(); ctx.arc(x + 8, yy - 10, 7, 0, Math.PI * 2); ctx.fill();
      const t = f.charAt(0).toUpperCase() + f.slice(1);
      txt(ctx, t, x + 30, yy, { w: 600, size: fitSize(ctx, t, 600, 28, colW - 44), color: DARK });
    });
    y += 52 * Math.ceil(feats.length / 2);
  }
  const yb = H - 72 - 150;
  ctx.fillStyle = "#fff"; rrect(ctx, pad, yb, W - 2 * pad, 150, 24); ctx.fill();
  txt(ctx, "VALOR", pad + 40, yb + 56, { w: 700, size: 18, color: GRAY, ls: 4 });
  txt(ctx, A.price, pad + 40, yb + 118, { w: 800, size: fitSize(ctx, A.price, 800, 56, (W - 2 * pad) * 0.55), color: accent });
  const extra = [p.condo_fee ? `Condomínio ${brl(p.condo_fee)}` : "", p.iptu_year ? `IPTU ${brl(p.iptu_year)}/ano` : ""].filter(Boolean);
  extra.forEach((e, k) => txt(ctx, e, W - pad - 40, yb + 66 + k * 40, { w: 600, size: 24, color: "#4b5160", align: "right" }));
  swipeHint(ctx, W, band);
}
function slideCta(A) {
  const { ctx, W, H, accent, kw, b } = A;
  photoOr(A, A.imgs[0], 0, 0, W, H);
  ctx.fillStyle = shade(accent, -0.35); ctx.globalAlpha = 0.9; ctx.fillRect(0, 0, W, H); ctx.globalAlpha = 1;
  const cx = W / 2; let y = 430;
  txt(ctx, "GOSTOU DESTE IMÓVEL?", cx, y, { w: 700, size: 26, color: "rgba(255,255,255,.85)", align: "center", ls: 6 });
  y += 130; txt(ctx, "Comente", cx, y, { w: 800, size: 84, align: "center" });
  const ks = fitSize(ctx, kw, 800, 120, W - 260, 50, 4); setFont(ctx, 800, ks, 4); const kwW = ctx.measureText(kw).width + 110;
  y += 50; ctx.fillStyle = "#fff"; rrect(ctx, cx - kwW / 2, y, kwW, ks * 1.6, ks * 0.8); ctx.fill();
  txt(ctx, kw, cx, y + ks * 0.8 + ks * 0.36, { w: 800, size: ks, color: shade(accent, -0.35), align: "center", ls: 4 });
  y += ks * 1.6 + 100;
  txt(ctx, "e receba fotos e valores", cx, y, { w: 600, size: 40, color: "#fff", align: "center" });
  txt(ctx, "no seu direct", cx, y + 54, { w: 600, size: 40, color: "#fff", align: "center" });
  const s = brandSign(b);
  ctx.fillStyle = "rgba(255,255,255,.35)"; ctx.fillRect(cx - 60, H - 250, 120, 3);
  if (s.name) txt(ctx, s.name, cx, H - 170, { w: 800, size: fitSize(ctx, s.name, 800, 40, W - 160), align: "center" });
  txt(ctx, [s.creci, "Niterói · RJ"].filter(Boolean).join("  ·  "), cx, H - 118, { w: 500, size: 24, color: "rgba(255,255,255,.8)", align: "center", ls: 2 });
}

async function drawArt(canvas, p, b, kw, slide = { k: "capa" }, pos = [1, 1]) {
  await artFonts();
  const W = 1080, story = ART.format === "story", H = story ? 1920 : 1350;
  canvas.width = W; canvas.height = H;
  const ctx = canvas.getContext("2d"); ctx.textBaseline = "alphabetic";
  const ids = p.photos || [], main = Math.min(ART.photo, Math.max(ids.length - 1, 0));
  const order = ids.length ? [ids[main], ...ids.filter((_, i) => i !== main)] : [];
  const imgs = (await Promise.all(order.slice(0, 7).map(artImg))).filter(Boolean);
  const A = { ctx, W, H, story, accent: ART.color, p, b, kw, imgs, title: cleanTitle(p), price: brl(p.price) };
  const lux = ART.tpl === "luxo";
  if (slide.k === "foto") return lux ? slideFotoLuxo(A, slide.i, pos[0], pos[1]) : slideFoto(A, slide.i, pos[0], pos[1]);
  if (slide.k === "ficha") return lux ? slideFichaLuxo(A) : slideFicha(A);
  if (slide.k === "cta") return lux ? slideCtaLuxo(A) : slideCta(A);
  ({ luxo: tplLuxo, elegante: tplElegante, galeria: tplGaleria, impacto: tplImpacto }[ART.tpl] || tplLuxo)(A);
  if (ART.format === "carrossel") swipeHint(ctx, W, ART.tpl === "galeria" ? 700 : H * 0.66);
}
async function renderArtBox(p, b) {
  const box = $("#artBox"); if (!box) return;
  const kw = await igKeyword(p);
  const carousel = () => ART.format === "carrossel";
  box.innerHTML = `<div class="card art"><h3>🎨 Arte para o post</h3>
    <div class="seg" id="artFmt">${[["carrossel", "Carrossel"], ["feed", "Post único"], ["story", "Story"]].map(([v, n]) => `<button data-v="${v}" class="${ART.format === v ? "on" : ""}">${n}</button>`).join("")}</div>
    <div class="seg" id="artTpl">${ART_TPLS.map(([v, n]) => `<button data-v="${v}" class="${ART.tpl === v ? "on" : ""}">${n}</button>`).join("")}</div>
    <div class="swatches">${ART_COLORS.map(([c, n]) => `<button data-c="${c}" title="${n}" aria-label="${n}" style="background:${c}" class="${ART.color === c ? "on" : ""}"></button>`).join("")}</div>
    <label class="small" style="display:block;margin-top:8px">Frase da capa <span class="muted">(use / para quebrar a linha)</span><input id="artHook" value="${esc(hookLines(p).join(" / "))}"></label>
    <label class="check"><input type="checkbox" id="artPrice" ${ART.showPrice ? "checked" : ""}> <span>Mostrar o preço na arte <span class="muted">(desligado: o cliente comenta para saber o valor, e isso gera mais contatos)</span></span></label>
    ${p.photos?.length > 1 ? `<p class="small muted" style="margin:6px 0 2px">Foto da capa:</p><div class="seg" id="artPhoto">${p.photos.map((_, i) => `<button data-v="${i}" class="${ART.photo === i ? "on" : ""}">Foto ${i + 1}</button>`).join("")}</div>` : ""}
    <div id="artStrip" class="art-strip"></div>
    <p class="small muted" id="artHint"></p>
    ${p.photos?.length ? "" : '<p class="small muted">Sem foto: a arte usa um fundo de cor. Coloque fotos em ✏️ Editar para ficar bem melhor.</p>'}
    <div class="actions-row"><button id="artDl">⬇ Baixar</button><button class="primary" id="artShare">Compartilhar</button></div>
    <details style="margin-top:10px"><summary><b>✨ Arte personalizada com o Claude</b></summary>
      <p class="small">Para posts especiais: copie o briefing, abra o Claude, cole o texto e anexe as fotos.</p>
      <textarea id="artBrief" style="min-height:160px">${esc(briefingFor(p, b, kw))}</textarea>
      <div class="actions-row"><button id="briefCopy">Copiar briefing</button><a class="btn primary" href="https://claude.ai/new" target="_blank" rel="noopener">Abrir o Claude</a></div>
      ${p.photos?.length ? '<button id="photosDl" style="width:100%;margin-top:8px">⬇ Baixar fotos originais</button>' : ""}
    </details></div>`;
  const strip = $("#artStrip");
  let busy = 0;
  const redraw = async () => {
    const my = ++busy;
    const slides = carousel() ? carouselSlides(p) : [{ k: "capa" }];
    strip.classList.toggle("multi", slides.length > 1);
    strip.innerHTML = slides.map(() => '<canvas class="art-canvas"></canvas>').join("");
    const cvs = $$("#artStrip canvas");
    for (const [i, s] of slides.entries()) { if (my !== busy) return; await drawArt(cvs[i], p, b, kw, s, [i + 1, slides.length]); }
    $("#artHint").textContent = slides.length > 1 ? `${slides.length} imagens: arraste para o lado para ver todas. No Instagram, selecione todas de uma vez, nesta ordem.` : "";
    $("#artDl").textContent = slides.length > 1 ? `⬇ Baixar as ${slides.length}` : "⬇ Baixar arte";
    $("#artShare").textContent = slides.length > 1 ? "Compartilhar carrossel" : "Compartilhar arte";
    $("#artBrief").value = briefingFor(p, b, kw);
  };
  const seg = (id, key, num) => $$(`#${id} button`).forEach((x) => x.addEventListener("click", () => { ART[key] = num ? Number(x.dataset.v) : x.dataset.v; $$(`#${id} button`).forEach((y) => y.classList.toggle("on", y === x)); redraw(); }));
  seg("artFmt", "format"); seg("artTpl", "tpl"); if ($("#artPhoto")) seg("artPhoto", "photo", true);
  $$(".swatches button").forEach((x) => x.addEventListener("click", () => { ART.color = x.dataset.c; $$(".swatches button").forEach((y) => y.classList.toggle("on", y === x)); redraw(); }));
  let hookT; $("#artHook").addEventListener("input", (e) => { ART.hooks[p.code] = e.target.value; clearTimeout(hookT); hookT = setTimeout(redraw, 350); });
  $("#artPrice").addEventListener("change", (e) => { ART.showPrice = e.target.checked; redraw(); });
  await redraw();
  const files = async () => {
    const cvs = $$("#artStrip canvas"), many = cvs.length > 1;
    return Promise.all(cvs.map((cv, i) => new Promise((ok) => cv.toBlob((bl) => ok(new File([bl], `${p.code}-${many ? String(i + 1).padStart(2, "0") : ART.format}.jpg`, { type: "image/jpeg" })), "image/jpeg", 0.92))));
  };
  const download = (bl, name) => { const a = document.createElement("a"); a.href = URL.createObjectURL(bl); a.download = name; document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.parentNode.removeChild(a); }, 800); };
  const downloadAll = async (fs) => { for (const f of fs) { download(f, f.name); await new Promise((r) => setTimeout(r, 400)); } };
  $("#artDl").addEventListener("click", async () => { const fs = await files(); await downloadAll(fs); toast(fs.length > 1 ? `${fs.length} imagens baixadas, na ordem do carrossel` : "Arte baixada"); });
  $("#artShare").addEventListener("click", async () => {
    const fs = await files(), text = $("#capIg")?.value || "";
    try {
      if (navigator.canShare && navigator.canShare({ files: fs })) { try { await navigator.clipboard.writeText(text); } catch {} await navigator.share({ files: fs, text }); toast("Legenda copiada: cole no post."); }
      else { await downloadAll(fs); toast("Imagens baixadas (este aparelho não compartilha direto)."); }
    } catch (e) { if (e.name !== "AbortError") toast("Não foi possível compartilhar; use Baixar."); }
  });
  $("#briefCopy").addEventListener("click", async () => { try { await navigator.clipboard.writeText($("#artBrief").value); toast("Briefing copiado: cole no Claude"); } catch { toast("Selecione o texto e copie"); } });
  $("#photosDl")?.addEventListener("click", async () => {
    for (const [i, id] of p.photos.entries()) { const bl = await fetch(`/api/public/photos/${id}`).then((r) => r.blob()); download(bl, `${p.code}-foto-${i + 1}.jpg`); await new Promise((r) => setTimeout(r, 400)); }
    toast("Fotos baixadas: anexe no Claude");
  });
}
