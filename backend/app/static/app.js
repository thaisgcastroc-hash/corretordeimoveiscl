"use strict";
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const brl = (v) => (v == null ? "—" : v.toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 }));
const dt = (s) => (s ? new Date(s + (s.endsWith("Z") ? "" : "Z")).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—");
let STAGES = {};
const STATUS = { pending_approval: "aguardando aprovação", approved: "aprovada", executed: "executada", blocked: "bloqueada", rejected: "rejeitada", failed: "falhou", recorded: "recomendação", proposed: "proposta", done: "concluído", done_with_errors: "concluído com erros", aborted: "abortado", running: "em execução" };
const PARTS = { intencao: "Intenção", financeiro: "Compat. financeira", urgencia: "Urgência", engajamento: "Engajamento", carteira: "Compat. com a carteira" };
const st = (s) => STATUS[s] || s;
const TEMP = { prioritario: "Prioritário", quente: "Quente", morno: "Morno", frio: "Frio" };
const MODES = { 1: ["Observador", "Pesquisa, analisa e recomenda. Nenhuma ação externa."], 2: ["Copiloto (padrão)", "Prepara mensagens e tarefas para sua aprovação."], 3: ["Semiautônomo", "Executa apenas tipos de ação pré-autorizados; o resto vai para aprovação."], 4: ["Autonomia supervisionada", "Executa rotinas autorizadas continuamente, com auditoria. Ações críticas sempre exigem aprovação."] };

function token() { try { return localStorage.getItem("adminToken") || ""; } catch { return ""; } }
async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json" };
  if (token()) headers["X-Admin-Token"] = token();
  const r = await fetch("/api" + path, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (!r.ok) { const t = await r.text(); throw new Error(`${r.status}: ${t.slice(0, 200)}`); }
  return r.json();
}
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.remove("hidden"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.add("hidden"), 3500); }

// ---------- tabs
document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => openTab(b.dataset.tab)));
function openTab(name) {
  document.querySelectorAll("#tabs button").forEach((x) => x.classList.toggle("active", x.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.id === name));
  try { localStorage.setItem("tab", name); } catch {}
  ({ overview: loadOverview, approvals: loadActions, leads: loadLeads, properties: loadProps, market: loadMarket, runs: loadRuns, settings: loadSettings, command: () => {} })[name]();
}

// ---------- status
async function loadStatus() {
  const h = await api("/health");
  const ks = h.kill_switch.active;
  $("#status").innerHTML = `<span class="badge">Modo ${h.mode}: ${MODES[h.mode][0]}</span>` +
    (ks ? `<span class="badge danger">Interrupção emergencial ATIVA</span>` : "") +
    `<span class="badge ${h.llm === "mock" ? "warn" : "ok"}">IA: ${h.llm === "mock" ? "templates (sem chave)" : "Claude API"}</span>` +
    Object.entries(h.integrations).map(([k, v]) => `<span class="badge ${v === "mock" ? "warn" : "ok"}">${k}: ${v}</span>`).join("");
  return h;
}

// ---------- overview
function bars(el, rows, label, value, max, fmt = (v) => v) {
  const m = max ?? Math.max(1, ...rows.map(value));
  el.innerHTML = rows.length ? rows.map((r) => `<div class="bar-row"><span>${esc(label(r))}</span><div class="bar"><i style="width:${(100 * value(r)) / m}%"></i></div><span class="num">${fmt(value(r), r)}</span></div>`).join("") : '<p class="muted">Sem dados.</p>';
}
async function loadOverview() {
  const [d, b] = await Promise.all([api("/dashboard"), api("/analysis/bottlenecks")]);
  $("#fict").classList.toggle("hidden", !d.has_fictitious_data);
  const k = d.kpis;
  const items = [["Leads captados", k.leads_captados], ["Qualificados", k.leads_qualificados], ["Prioritários", k.leads_prioritarios], ["Quentes", k.leads_quentes], ["Visitas agendadas", k.visitas_agendadas], ["Visitas realizadas", k.visitas_realizadas], ["Propostas enviadas", k.propostas_enviadas], ["Vendas concluídas", k.vendas_concluidas], ["VGV", brl(k.vgv)], ["Comissões previstas", brl(k.comissoes_previstas)], ["Tempo médio 1ª resposta", k.tempo_medio_resposta_min == null ? "—" : k.tempo_medio_resposta_min + " min"], ["Custo por lead", k.custo_por_lead == null ? "—" : brl(k.custo_por_lead)], ["Custo por oport. qualificada", k.custo_por_oportunidade_qualificada == null ? "—" : brl(k.custo_por_oportunidade_qualificada)], ["Ações pendentes", k.acoes_pendentes]];
  $("#kpis").innerHTML = items.map(([l, v]) => `<div class="kpi"><div class="l">${l}</div><div class="v">${esc(v)}</div></div>`).join("");
  bars($("#funnel"), d.funnel, (r) => r.label, (r) => r.reached, d.funnel[0].reached || 1, (v, r) => `${v}${r.conversion_to_next != null ? " · " + r.conversion_to_next + "%" : ""}`);
  bars($("#sources"), d.sources, (r) => r.source.replace(/_/g, " "), (r) => r.qualified, null, (v, r) => `${v}/${r.leads}`);
  bars($("#losses"), d.loss_reasons, (r) => r.reason, (r) => r.count);
  bars($("#topProps"), d.top_properties, (r) => `${r.code} · ${r.neighborhood}`, (r) => r.interested_leads);
  $("#reactivation").innerHTML = d.reactivation.length ? `<p class="small muted">${d.reactivation_count} lead(s) com consentimento e +60 dias sem contato.</p>` + d.reactivation.map((r) => `<div class="small">${esc(r.name)} — ${esc(STAGES[r.stage] || r.stage)} · ${r.last_contact_days} dias</div>`).join("") : '<p class="muted">Nenhum.</p>';
  $("#bottlenecks").innerHTML = `<b>Constatações</b><ul>${b.findings.map((f) => `<li>${esc(f)}</li>`).join("")}</ul><b>Recomendações</b><ul>${b.recommendations.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>`;
  $("#pendingCount").textContent = k.acoes_pendentes;
}
$("#runCycle").addEventListener("click", async (e) => {
  e.target.disabled = true;
  try { const r = await api("/agent/cycle", { method: "POST" }); toast(`Ciclo ${r.status}: ${r.summary?.acoes_criadas ?? 0} ação(ões) criadas; ${r.summary?.pendentes_aprovacao ?? 0} pendentes.`); await loadOverview(); await loadStatus(); }
  catch (err) { toast(err.message); } finally { e.target.disabled = false; }
});

// ---------- actions
$("#actionFilter").addEventListener("change", loadActions);
async function loadActions() {
  const st = $("#actionFilter").value;
  const rows = await api(`/actions?status=${st}&limit=200`);
  if (st === "pending_approval") $("#pendingCount").textContent = rows.length;
  $("#actionsList").innerHTML = rows.length ? rows.map(actionCard).join("") : '<p class="muted">Nenhuma ação neste status.</p>';
  rows.forEach((a) => {
    const el = document.getElementById("a-" + a.id); if (!el) return;
    el.querySelector(".approve")?.addEventListener("click", () => decide(a.id, "approve", el));
    el.querySelector(".reject")?.addEventListener("click", () => decide(a.id, "reject", el));
    el.querySelector(".lead-link")?.addEventListener("click", () => openLead(a.lead_id));
  });
}
function actionCard(a) {
  const msg = a.payload?.message, draft = a.payload?.draft;
  const editable = a.status === "pending_approval" || a.status === "recorded";
  return `<div class="item" id="a-${a.id}">
    <div class="row between" style="margin:0"><b>${esc(a.type_label)}</b><span class="badge">${esc(st(a.status))}</span></div>
    <div class="meta"><span>Agente: ${esc(a.agent)}</span><span>Prioridade ${a.priority}</span><span>Permissão: ${esc(a.permission_required)}</span>${a.lead_name ? `<a href="#" class="lead-link">Lead: ${esc(a.lead_name)}</a>` : ""}<span>${dt(a.created_at)}</span>${a.payload?.generated_by ? `<span>Texto: ${esc(a.payload.generated_by)}</span>` : ""}</div>
    <div><b>Objetivo:</b> ${esc(a.objective)}</div>
    ${a.decision_note ? `<div class="small muted">${esc(a.decision_note)}</div>` : ""}
    ${(a.risk_notes || []).map((r) => `<div class="risk">⚠ ${esc(r)}</div>`).join("")}
    ${a.error ? `<div class="err">${esc(a.error)}</div>` : ""}
    ${msg != null ? (editable ? `<textarea class="edit">${esc(msg)}</textarea>` : `<div class="msg">${esc(msg)}</div>`) : ""}
    ${draft ? `<div class="msg">${esc(draft)}</div>` : ""}
    ${a.payload?.items ? `<details><summary>${a.payload.items.length} mensagem(ns) na campanha</summary>${a.payload.items.map((i) => `<div class="msg">${esc(i.message)}</div>`).join("")}</details>` : ""}
    ${a.data_used && Object.keys(a.data_used).length ? `<details><summary class="small">Dados utilizados</summary><pre class="small">${esc(JSON.stringify(a.data_used, null, 2))}</pre></details>` : ""}
    ${a.result && Object.keys(a.result).length ? `<details><summary class="small">Resultado</summary><pre class="small">${esc(JSON.stringify(a.result, null, 2))}</pre></details>` : ""}
    ${editable ? `<div class="row" style="margin-top:8px"><button class="primary approve">Aprovar${msg != null ? " e enviar" : ""}</button><button class="reject">Rejeitar</button></div>` : ""}
  </div>`;
}
async function decide(id, decision, el) {
  const ta = el.querySelector("textarea.edit");
  const body = { decision };
  if (ta && decision === "approve" && ta.value !== ta.defaultValue) body.edited_message = ta.value;
  if (decision === "reject") body.note = prompt("Motivo da rejeição (opcional):") || null;
  try { const r = await api(`/actions/${id}/decision`, { method: "POST", body }); toast(`Ação ${st(r.status)}${r.error ? ": " + r.error : ""}`); loadActions(); }
  catch (e) { toast(e.message); }
}

// ---------- leads
["#leadSearch", "#leadStage", "#leadTemp"].forEach((s) => $(s).addEventListener("input", debounce(loadLeads, 250)));
function debounce(f, ms) { let t; return () => { clearTimeout(t); t = setTimeout(f, ms); }; }
async function loadLeads() {
  const p = new URLSearchParams();
  if ($("#leadSearch").value) p.set("q", $("#leadSearch").value);
  if ($("#leadStage").value) p.set("stage", $("#leadStage").value);
  if ($("#leadTemp").value) p.set("temperature", $("#leadTemp").value);
  const rows = await api("/leads?" + p);
  $("#leadsTable tbody").innerHTML = rows.map((l) => `<tr data-id="${l.id}"><td>${esc(l.name)}${l.opted_out ? ' <span class="badge danger">opt-out</span>' : ""}</td><td class="score t-${l.temperature}">${l.score} <span class="small">${TEMP[l.temperature]}</span></td><td>${esc(STAGES[l.stage] || l.stage)}</td><td>${esc(l.source)}</td><td class="small">${esc(prefSummary(l.preferences))}</td><td class="small">${dt(l.last_contact_at)}</td></tr>`).join("");
  document.querySelectorAll("#leadsTable tbody tr").forEach((tr) => tr.addEventListener("click", () => openLead(tr.dataset.id)));
}
function prefSummary(p = {}) {
  const b = [];
  if (p.neighborhoods?.length) b.push(p.neighborhoods.join(", "));
  if (p.bedrooms) b.push(p.bedrooms + "q");
  if (p.budget_max) b.push("até " + brl(p.budget_max));
  if (p.financing) b.push(p.financing.replace(/_/g, " "));
  if (p.timeline_months) b.push(p.timeline_months + " meses");
  return b.join(" · ") || "—";
}
async function openLead(id) {
  const l = await api("/leads/" + id);
  const parts = l.score_breakdown?.parts || {};
  $("#drawerBody").innerHTML = `
    <h2>${esc(l.name)} ${l.is_fictitious ? '<span class="badge warn">fictício</span>' : ""}</h2>
    <div class="meta muted small">${esc(l.phone)} · ${esc(l.email)} · origem ${esc(l.source)} · consentimento: ${l.consent ? "sim (" + esc(l.consent_source || "") + ")" : "não registrado"}</div>
    <p><span class="score t-${l.temperature}">${l.score}/100 — ${esc(l.score_breakdown?.label || "")}</span> · Etapa: <b>${esc(STAGES[l.stage] || l.stage)}</b></p>
    <div class="parts">${Object.entries(parts).map(([k, v]) => `<div class="part"><b>${esc(PARTS[k] || k)}</b> ${v.points}/${v.max}<br>${v.why.map(esc).join("<br>")}</div>`).join("")}</div>
    <p class="small muted">${esc(l.score_breakdown?.policy || "")}</p>
    <h3>Preferências (memória)</h3><pre class="small">${esc(JSON.stringify(l.preferences, null, 2))}</pre>
    ${l.objections?.length ? `<p><b>Objeções:</b> ${l.objections.map(esc).join(", ")}</p>` : ""}
    <h3>Imóveis recomendados</h3>
    ${l.matches.length ? l.matches.map((m) => `<div class="item"><b>${esc(m.code)} · ${m.compatibility}%</b> — ${esc(m.title)}, ${esc(m.neighborhood)} — ${esc(m.price_fmt)}<div class="small">${m.reasons.map((r) => "✓ " + esc(r)).join("<br>")}</div>${m.attention.length ? `<div class="risk small">${m.attention.map((r) => "⚠ " + esc(r)).join("<br>")}</div>` : ""}${m.differences.length ? `<div class="small muted">${m.differences.map((r) => "≠ " + esc(r)).join("<br>")}</div>` : ""}<div class="small muted">Custos: ${m.extra_costs.map(esc).join("; ")}</div><div class="small"><b>Próxima ação:</b> ${esc(m.next_action)}</div></div>`).join("") : '<p class="muted">Sem imóveis compatíveis (≥40%).</p>'}
    <h3>Conversa</h3><div class="conv">${l.interactions.map((i) => `<div class="bubble ${i.direction}">${esc(i.content)}${i.flagged_injection ? '<br><span class="risk">⚠ possível instrução maliciosa — tratada como dado</span>' : ""}<small>${esc(i.author)} · ${dt(i.created_at)}</small></div>`).join("")}</div>
    <h3>Simular mensagem recebida</h3>
    <form id="simForm" class="row"><input id="simText" style="flex:1" placeholder="Ex.: Quero 3 quartos em Icaraí até 900 mil, financiamento, 3 meses"><button class="primary">Enviar ao SDR</button></form>
    <h3>Ações do agente</h3>${l.actions.map((a) => `<div class="small">${dt(a.created_at)} · <b>${esc(a.type_label)}</b> · ${esc(st(a.status))} — ${esc(a.objective)}</div>`).join("") || '<p class="muted">Nenhuma.</p>'}`;
  $("#drawer").classList.remove("hidden");
  $("#simForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { const r = await api(`/leads/${id}/inbound`, { method: "POST", body: { text: $("#simText").value } }); toast(r.opt_out ? "Opt-out registrado." : `Score ${r.score?.old}→${r.score?.new}; ${r.actions.length} ação(ões) propostas.`); openLead(id); }
    catch (err) { toast(err.message); }
  });
}
$("#drawerClose").addEventListener("click", () => $("#drawer").classList.add("hidden"));
$("#drawer").addEventListener("click", (e) => { if (e.target.id === "drawer") $("#drawer").classList.add("hidden"); });

// ---------- properties
async function loadProps() {
  const rows = await api("/properties");
  $("#propsTable tbody").innerHTML = rows.map((p) => `<tr><td>${esc(p.code)}</td><td>${esc(p.title)}<div class="small muted">${p.bedrooms}q · ${p.parking}v · ${p.area_m2} m² · ${esc(p.condition)}</div></td><td>${esc(p.neighborhood)}</td><td>${brl(p.price)}${p.price_history.length > 1 ? ' <span class="badge ok">preço reduzido</span>' : ""}</td><td>${brl(p.price_per_m2)}</td><td>${esc(p.status)}</td><td><button data-code="${esc(p.code)}" class="buyers">Compradores</button></td></tr>`).join("");
  document.querySelectorAll("button.buyers").forEach((b) => b.addEventListener("click", async (e) => {
    e.stopPropagation();
    const list = await api(`/properties/${b.dataset.code}/buyers`);
    $("#drawerBody").innerHTML = `<h2>Compradores compatíveis — ${esc(b.dataset.code)}</h2>` + (list.length ? list.map((x) => `<div class="item"><b>${esc(x.lead_name)}</b> · ${x.compatibility}% · score ${x.score} · ${esc(STAGES[x.stage] || x.stage)}<div class="small">${x.reasons.map((r) => "✓ " + esc(r)).join("<br>")}</div><div class="small muted">${x.differences.map((r) => "≠ " + esc(r)).join("<br>")}</div></div>`).join("") : '<p class="muted">Nenhum comprador com compatibilidade ≥60%.</p>');
    $("#drawer").classList.remove("hidden");
  }));
}

// ---------- market
async function loadMarket() {
  const [m, o] = await Promise.all([api("/market"), api("/opportunities")]);
  $("#marketHealth").textContent = (m.health.alerta || "") + ` (${m.health.pendentes_de_fonte} registro(s) pendentes de fonte; ${m.health.desatualizados} desatualizado(s)). Toda informação exibe fonte, data e confiabilidade.`;
  $("#opps").innerHTML = o.map((x) => `<div class="item"><b>${esc(x.title)}</b> — ${esc(x.neighborhood)} · score ${x.score} · ${esc(x.status)} ${x.injection_flags ? '<span class="badge danger">conteúdo suspeito</span>' : ""}<div class="small">${Object.entries(x.breakdown || {}).map(([k, v]) => `${k}: ${v.points}/${v.max} — ${esc(v.why)}`).join("<br>")}</div><div class="small muted">Fonte: ${esc(x.source)}</div></div>`).join("") || '<p class="muted">Nenhuma.</p>';
  $("#internal").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Bairro</th><th>Disp.</th><th>Demanda</th><th>R$/m² (carteira)</th><th>Conf.</th></tr></thead><tbody>${Object.entries(m.internal).map(([n, s]) => `<tr><td>${esc(n)}</td><td>${s.carteira_disponivel}</td><td>${s.demanda_compradores}</td><td>${s.preco_m2_medio_carteira ? brl(s.preco_m2_medio_carteira) + ` <span class="small muted">n=${s.amostra_preco_m2}</span>` : "—"}</td><td>${esc(s.confiabilidade)}</td></tr>`).join("")}</tbody></table></div><p class="small muted">Fonte: referência interna calculada sobre a carteira cadastrada — não é dado de mercado.</p>`;
}

// ---------- command
const EXAMPLES = ["Quais clientes estão mais próximos de comprar?", "Encontre compradores compatíveis com NIT-001", "Quais leads precisam de follow-up hoje?", "Prepare mensagens para reativar clientes antigos", "Analise as oportunidades de captação em Icaraí", "Compare NIT-001, NIT-005 e NIT-030", "Organize minhas visitas da semana", "Identifique por que estou perdendo vendas", "Prepare um relatório comercial mensal", "Quais imóveis devo priorizar na divulgação?"];
$("#chips").innerHTML = EXAMPLES.map((e) => `<button type="button">${esc(e)}</button>`).join("");
$("#chips").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { $("#cmdInput").value = b.textContent; sendCmd(); }));
$("#cmdForm").addEventListener("submit", (e) => { e.preventDefault(); sendCmd(); });
async function sendCmd() {
  const text = $("#cmdInput").value.trim(); if (!text) return;
  const chat = $("#chat");
  chat.insertAdjacentHTML("beforeend", `<div class="q">› ${esc(text)}</div>`);
  $("#cmdInput").value = "";
  try {
    const r = await api("/command", { method: "POST", body: { text } });
    let html = `<div>${esc(r.answer)} <span class="small muted">[intenção: ${esc(r.intent)}]</span></div>`;
    if (r.warning) html += `<div class="risk">${esc(r.warning)}</div>`;
    if (r.findings) html += `<ul>${r.findings.map((f) => `<li>${esc(f)}</li>`).join("")}</ul><b>Recomendações</b><ul>${r.recommendations.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>`;
    if (r.items?.length) html += `<pre>${esc(JSON.stringify(r.items.slice(0, 12), null, 2))}</pre>`;
    if (r.kpis) html += `<pre>${esc(JSON.stringify(r.kpis, null, 2))}</pre>`;
    if (r.action_id) html += `<div class="small">Ação criada: ${esc(r.action_id)} — veja em “Ações pendentes”.</div>`;
    chat.insertAdjacentHTML("beforeend", html);
  } catch (e) { chat.insertAdjacentHTML("beforeend", `<div class="err">${esc(e.message)}</div>`); }
  chat.scrollTop = chat.scrollHeight;
}

// ---------- runs
async function loadRuns() {
  const [runs, audit] = await Promise.all([api("/agent/runs"), api("/audit?limit=80")]);
  $("#runsList").innerHTML = runs.map((r) => `<div class="item"><div class="row between" style="margin:0"><b>Ciclo ${esc(r.id)}</b><span class="badge">${esc(st(r.status))}</span></div><div class="meta"><span>${dt(r.started_at)}</span><span>gatilho: ${esc(r.trigger)}</span><span>modo ${r.mode}</span></div>${Object.entries(r.phases || {}).map(([k, v]) => `<details><summary><b>${k.toUpperCase()}</b> — ${esc(v.objective)}</summary><pre class="small">${esc(JSON.stringify(v.result ?? v.data_used ?? v, null, 2))}</pre></details>`).join("")}${r.errors?.length ? `<div class="err">${r.errors.map(esc).join("<br>")}</div>` : ""}</div>`).join("") || '<p class="muted">Nenhuma execução ainda.</p>';
  $("#auditTable tbody").innerHTML = audit.map((a) => `<tr><td class="small">${dt(a.ts)}</td><td>${esc(a.actor)}</td><td>${esc(a.event)}</td><td class="small">${esc(a.entity || "")} ${esc(a.entity_id || "")}</td><td class="small">${esc(JSON.stringify(a.details))}</td></tr>`).join("");
}

// ---------- settings
async function loadSettings() {
  const h = await loadStatus();
  $("#modes").innerHTML = `<div class="modes">${Object.entries(MODES).map(([k, [n, d]]) => `<label><input type="radio" name="mode" value="${k}" ${+k === h.mode ? "checked" : ""}> <b>Modo ${k} — ${n}</b><br><span class="small muted">${d}</span></label>`).join("")}</div><p class="small muted">Sempre exigem aprovação: primeiro contato de prospecção, campanhas, preços, descontos, compromissos financeiros, propostas vinculantes, anúncios, contratos e exclusão de dados.</p>`;
  document.querySelectorAll('input[name="mode"]').forEach((r) => r.addEventListener("change", async () => { try { await api("/settings/mode", { method: "POST", body: { mode: +r.value } }); toast("Modo alterado"); loadStatus(); } catch (e) { toast(e.message); } }));
  const ks = h.kill_switch.active;
  $("#kill").innerHTML = ks ? `<p class="err">ATIVA${h.kill_switch.reason ? ": " + esc(h.kill_switch.reason) : ""}</p><button class="primary" id="ksBtn">Desativar interrupção</button>` : `<button class="danger" id="ksBtn">Interromper agora</button>`;
  $("#ksBtn").addEventListener("click", async () => { const reason = ks ? null : prompt("Motivo (opcional):"); try { await api("/settings/kill-switch", { method: "POST", body: { active: !ks, reason } }); toast(ks ? "Interrupção desativada" : "Interrupção ativada"); loadSettings(); } catch (e) { toast(e.message); } });
  $("#integrations").innerHTML = Object.entries(h.integrations).map(([k, v]) => `<div>${k}: <b>${v}</b>${v === "mock" ? ' <span class="small muted">(sem credenciais — nada é enviado para fora)</span>' : ""}</div>`).join("") + `<div>IA: <b>${h.llm}</b></div>`;
  $("#adminToken").value = token();
}
$("#adminToken").addEventListener("change", (e) => { try { localStorage.setItem("adminToken", e.target.value); } catch {} toast("Token salvo neste navegador"); });

// ---------- init
(async function init() {
  try {
    const st = await api("/stages");
    st.forEach((s) => (STAGES[s.key] = s.label));
    $("#leadStage").insertAdjacentHTML("beforeend", st.map((s) => `<option value="${s.key}">${s.label}</option>`).join(""));
    await loadStatus();
    let tab = "overview"; try { tab = localStorage.getItem("tab") || "overview"; } catch {}
    openTab(tab);
    const pend = await api("/actions?status=pending_approval&limit=500"); $("#pendingCount").textContent = pend.length;
  } catch (e) { toast("Erro ao carregar: " + e.message); }
})();
