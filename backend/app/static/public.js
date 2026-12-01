"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const brl = (v) => (v == null ? "" : Number(v).toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 }));
const qs = new URLSearchParams(location.search);
const page = document.body.dataset.page;

fetch("/api/public/info").then((r) => r.json()).then((i) => {
  document.querySelectorAll(".brand-name").forEach((el) => (el.textContent = i.brokerage));
  if (i.creci) $("#creci").textContent = "CRECI " + i.creci;
  document.title = document.title + " | " + i.brokerage;
}).catch(() => {});

function propCard(p, full) {
  const feats = (p.features || []).map((f) => `<span class="tag">${esc(f)}</span>`).join("");
  const photos = p.photos || [];
  const media = full && photos.length ? `<div class="gallery">${photos.map((id) => `<img src="/api/public/photos/${id}" alt="Foto do imóvel" loading="lazy">`).join("")}</div>${photos.length > 1 ? `<div class="small muted center">◀ deslize para ver as ${photos.length} fotos ▶</div>` : ""}`
    : photos.length ? `<img class="cover-img" src="/api/public/photos/${photos[0]}" alt="" loading="lazy">` : "";
  return `<div class="item ${full ? "" : "tap"}" ${full ? "" : `data-code="${esc(p.code)}"`}>${media}
    <div class="head"><b>${esc(p.title)}</b>${p.is_demo ? '<span class="demo">demonstração</span>' : ""}</div>
    <div class="meta"><span>${esc(p.neighborhood)}</span><span>${p.bedrooms} quarto(s)</span><span>${p.parking} vaga(s)</span><span>${p.area_m2} m²</span></div>
    <div class="prop-price">${brl(p.price)}</div>
    ${p.condo_fee ? `<div class="small muted">Condomínio ${brl(p.condo_fee)}${p.iptu_year ? ` · IPTU ${brl(p.iptu_year)}/ano` : ""}</div>` : ""}
    <div class="pref">${feats}</div>
    ${full && p.description ? `<p>${esc(p.description)}</p>` : ""}
    ${full ? `<a class="btn primary block" href="/f?imovel=${encodeURIComponent(p.code)}&origem=${encodeURIComponent(qs.get("origem") || "vitrine")}">Tenho interesse</a>` : `<div class="small" style="color:var(--accent)">Ver detalhes ›</div>`}
    <div class="small muted" style="margin-top:6px">Ref. ${esc(p.code)}</div></div>`;
}

async function showcase() {
  const code = qs.get("c");
  if (code) {
    const r = await fetch("/api/public/properties/" + encodeURIComponent(code));
    $("#listView").classList.add("hidden"); $("#detail").classList.remove("hidden");
    if (!r.ok) { $("#detail").innerHTML = `<div class="card center"><p>Este imóvel não está mais disponível.</p><a class="btn primary" href="/imoveis">Ver outros imóveis</a></div>`; return; }
    const p = await r.json();
    $("#detail").innerHTML = `<p><a href="/imoveis">‹ Todos os imóveis</a></p>` + propCard(p, true);
    return;
  }
  const list = await (await fetch("/api/public/properties")).json();
  const nbs = [...new Set(list.map((p) => p.neighborhood))].sort();
  $("#nbFilter").insertAdjacentHTML("beforeend", nbs.map((n) => `<option>${esc(n)}</option>`).join(""));
  const render = () => {
    const nb = $("#nbFilter").value;
    const rows = list.filter((p) => !nb || p.neighborhood === nb);
    $("#grid").innerHTML = rows.length ? rows.map((p) => propCard(p, false)).join("") : '<div class="card center muted">Nenhum imóvel publicado no momento.</div>';
    document.querySelectorAll("[data-code]").forEach((el) => el.addEventListener("click", () => { location.href = "/imoveis?c=" + encodeURIComponent(el.dataset.code) + (qs.get("origem") ? "&origem=" + encodeURIComponent(qs.get("origem")) : ""); }));
  };
  $("#nbFilter").addEventListener("change", render); render();
}

async function buyerSetup() {
  if (qs.get("origem") === "indicacao") $("#refBox").classList.remove("hidden");
  const code = qs.get("imovel");
  if (code) {
    try {
      const r = await fetch("/api/public/properties/" + encodeURIComponent(code));
      if (r.ok) {
        const p = await r.json();
        $("#propBox").innerHTML = propCard(p, false).replace("Ver detalhes ›", "");
        $("#propBox").classList.remove("hidden");
        $("#formTitle").textContent = "Quero saber mais sobre este imóvel";
        $("#formSub").textContent = "Deixe seu contato e a corretora fala com você pelo WhatsApp.";
        document.querySelector('[name="interest"]').placeholder = "Alguma dúvida ou horário preferido para visita? (opcional)";
      }
    } catch {}
  }
}

const form = $("#pubForm");
if (form) form.addEventListener("submit", async (e) => {
  e.preventDefault(); $("#err").textContent = "";
  const fd = new FormData(form); const body = {};
  for (const [k, v] of fd.entries()) if (v !== "") body[k] = v;
  body.consent = !!form.querySelector('[name="consent"]').checked;
  for (const k of ["bedrooms", "parking"]) if (body[k] != null) body[k] = parseInt(body[k], 10);
  for (const k of ["area_m2", "price"]) if (body[k] != null) body[k] = parseFloat(body[k]);
  if (qs.get("origem")) body.origin = qs.get("origem");
  if (qs.get("imovel")) body.property_code = qs.get("imovel");
  const btn = form.querySelector("button"); btn.disabled = true;
  try {
    const r = await fetch(page === "seller" ? "/api/public/seller" : "/api/public/lead", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Confira os campos e tente novamente.");
    form.classList.add("hidden"); $("#propBox")?.classList.add("hidden");
    $("#doneMsg").textContent = d.message; $("#done").classList.remove("hidden"); window.scrollTo(0, 0);
  } catch (err) { $("#err").textContent = err.message; btn.disabled = false; }
});

if (page === "showcase") showcase();
if (page === "buyer") buyerSetup();
