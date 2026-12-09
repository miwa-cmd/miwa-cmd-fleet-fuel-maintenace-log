"use strict";
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const page = document.body.dataset.page;
const role = document.body.dataset.role;
const peso = n => n == null ? "—" : "₱" + Number(n).toLocaleString("en-PH", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const num = (n, d = 0) => n == null ? "—" : Number(n).toLocaleString("en-PH", {maximumFractionDigits: d});
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const badge = s => s ? `<span class="badge ${esc(s)}">${esc(String(s).replace("_", " "))}</span>` : "—";

async function api(path, options = {}) {
  const init = {method: options.method || "GET", headers: {"Content-Type": "application/json"}, credentials: "same-origin"};
  if (options.body !== undefined) init.body = JSON.stringify(options.body);
  let res;
  try { res = await fetch(path, init); }
  catch (e) { throw new Error("Cannot reach the server. Check your connection."); }
  let data = null;
  if (res.status !== 204) { try { data = await res.json(); } catch (e) { data = null; } }
  if (res.status === 401 && page !== "login" && page !== "register") { location.href = "/login"; }
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status})`);
  return data;
}

function say(root, text, kind = "error") {
  const box = $(".msg", root) || $(".msg");
  if (!box) return;
  box.textContent = text || "";
  box.className = "msg" + (text ? " show " + kind : "");
}

function table(el, rows, columns, actions) {
  if (!rows.length) { el.className = "empty"; el.textContent = "Nothing here yet."; return; }
  el.className = "";
  const head = columns.map(c => `<th>${esc(c.label)}</th>`).join("") + (actions ? "<th></th>" : "");
  const body = rows.map((r, i) => "<tr>" + columns.map(c => `<td>${c.html ? c.html(r) : esc(c.get(r))}</td>`).join("")
    + (actions ? `<td>${actions(r, i)}</td>` : "") + "</tr>").join("");
  el.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

const alertColumns = [
  {label: "Vehicle", get: a => a.plate}, {label: "Task", get: a => a.task},
  {label: "Status", html: a => badge(a.state)},
  {label: "Km left", get: a => a.remaining_km == null ? "—" : num(a.remaining_km)},
  {label: "Due date", get: a => a.due_date || "—"},
  {label: "Est. days (km)", get: a => a.est_days_to_due ?? "—"},
];

// ---------- auth ----------
$("#logout")?.addEventListener("click", async () => { await api("/api/logout", {method: "POST"}); location.href = "/login"; });
for (const [id, url] of [["login-form", "/api/login"], ["register-form", "/api/register"]]) {
  $("#" + id)?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const form = ev.target, btn = $("button[type=submit]", form);
    btn.disabled = true; say(form.parentElement, "");
    try { await api(url, {method: "POST", body: Object.fromEntries(new FormData(form))}); location.href = "/"; }
    catch (e) { say(form.parentElement, e.message); }
    finally { btn.disabled = false; }
  });
}

// ---------- generic create / edit form ----------
function wireForm(form, {onSaved, toBody, afterEdit}) {
  const card = form.closest(".card") || form.parentElement;
  const title = $("#form-title"), cancel = $("#cancel-edit", form);
  const reset = () => { form.reset(); delete form.dataset.editId; if (cancel) cancel.hidden = true; if (title) title.textContent = title.dataset.add; };
  if (title) title.dataset.add = title.textContent;
  cancel?.addEventListener("click", () => { reset(); say(card, ""); });
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    const btn = $("button[type=submit]", form);
    btn.disabled = true; say(card, "");
    try {
      const editId = form.dataset.editId;
      let body = Object.fromEntries(new FormData(form));
      if (toBody) body = toBody(body);
      await api(editId ? `${form.dataset.endpoint}/${editId}` : form.dataset.endpoint, {method: editId ? "PUT" : "POST", body});
      say(card, editId ? "Saved changes." : "Saved.", "ok");
      reset(); await onSaved();
    } catch (e) { say(card, e.message); }
    finally { btn.disabled = false; }
  });
  form.startEdit = (id, values) => {
    form.dataset.editId = id;
    for (const [k, v] of Object.entries(values)) { if (form.elements[k]) form.elements[k].value = v ?? ""; }
    if (cancel) cancel.hidden = false;
    if (title) title.textContent = "Edit record";
    if (afterEdit) afterEdit();
    form.scrollIntoView({behavior: "smooth", block: "center"});
  };
  return form;
}

// ---------- dashboard ----------
async function loadDashboard() {
  const [vehicles, alerts] = await Promise.all([api("/api/vehicles"), api("/api/maintenance/alerts?state=attention")]);
  const km = vehicles.reduce((s, v) => s + v.total_km, 0);
  const liters = vehicles.reduce((s, v) => s + v.total_liters, 0);
  const cost = vehicles.reduce((s, v) => s + v.fuel_cost, 0);
  const overdue = alerts.filter(a => a.state === "overdue").length;
  $("#stats").innerHTML = [
    [vehicles.length, "vehicles"], [km && liters ? num(km / liters, 2) : "—", "fleet km per liter"],
    [km ? peso(cost / km) : "—", "fuel cost per km"], [overdue, "overdue jobs"], [alerts.length - overdue, "due soon"],
  ].map(([v, l]) => `<div class="card stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
  table($("#alerts-table"), alerts.slice(0, 15), alertColumns);
  table($("#vehicle-table"), vehicles, [
    {label: "Plate", get: v => v.plate}, {label: "Type", get: v => v.kind_label},
    {label: "Odometer", get: v => num(v.odometer_km) + " km"},
    {label: "km/L", get: v => num(v.avg_km_per_liter, 2)}, {label: "Target", get: v => v.benchmark_kmpl},
    {label: "Rating", html: v => badge(v.rating)}, {label: "Fuel cost/km", get: v => peso(v.avg_cost_per_km)},
  ]);
}

// ---------- vehicles ----------
async function loadVehicles() {
  const canEdit = role === "owner";
  if (!canEdit) $("#vehicle-form-card").hidden = true;
  const vehicles = await api("/api/vehicles");
  const form = $("#vehicle-form");
  table($("#vehicle-table"), vehicles, [
    {label: "Plate", get: v => v.plate}, {label: "Type", get: v => v.kind_label}, {label: "Model", get: v => v.make_model},
    {label: "Year", get: v => v.year}, {label: "Odometer", get: v => num(v.odometer_km) + " km"},
    {label: "km/L", get: v => num(v.avg_km_per_liter, 2)}, {label: "Fuel cost/km", get: v => peso(v.avg_cost_per_km)},
  ], canEdit ? v => `<button class="small ghost" data-edit="${v.id}">Edit</button> <button class="small ghost" data-del="${v.id}">Delete</button>` : null);
  $$("[data-edit]").forEach(b => b.onclick = () => form.startEdit(b.dataset.edit, vehicles.find(v => v.id == b.dataset.edit)));
  $$("[data-del]").forEach(b => b.onclick = async () => {
    if (!confirm("Delete this vehicle and all its logs?")) return;
    try { await api(`/api/vehicles/${b.dataset.del}`, {method: "DELETE"}); await loadVehicles(); }
    catch (e) { say($("#vehicle-form-card"), e.message); }
  });
}

// ---------- fuel ----------
let fuelVehicle = null;
async function loadFuel() {
  const canWrite = role === "owner" || role === "driver";
  if (!canWrite) $("#fuel-form-card").hidden = true;
  const select = $("#vehicle-select");
  if (!select.options.length) {
    const vehicles = await api("/api/vehicles");
    select.innerHTML = vehicles.map(v => `<option value="${v.id}">${esc(v.plate)} · ${esc(v.kind_label)}</option>`).join("");
    select.onchange = loadFuel;
  }
  fuelVehicle = select.value;
  if (!fuelVehicle) { $("#fuel-table").textContent = "No vehicles yet."; return; }
  const [logs, eff] = await Promise.all([api(`/api/fuel-logs?vehicle_id=${fuelVehicle}&limit=50`), api(`/api/vehicles/${fuelVehicle}/efficiency`)]);
  const s = eff.summary;
  $("#efficiency-summary").innerHTML = [
    [num(s.avg_km_per_liter, 2), `km per liter (target ${eff.benchmark_kmpl})`], [peso(s.avg_cost_per_km), "fuel cost per km"],
    [num(s.total_km) + " km", "measured distance"], [eff.rating ? eff.rating : "—", "rating"],
  ].map(([v, l]) => `<div class="card stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
  const form = $("#fuel-form");
  table($("#fuel-table"), logs, [
    {label: "Date", get: l => l.log_date}, {label: "Odometer", get: l => num(l.odometer_km)},
    {label: "Liters", get: l => num(l.liters, 2)}, {label: "₱/L", get: l => num(l.price_per_liter, 2)},
    {label: "Total", get: l => peso(l.total_cost)}, {label: "Full", get: l => l.full_tank ? "Yes" : "No"},
  ], l => (canWrite ? `<button class="small ghost" data-edit="${l.id}">Edit</button> ` : "") +
          (role === "owner" ? `<button class="small ghost" data-del="${l.id}">Delete</button>` : ""));
  $$("[data-edit]").forEach(b => b.onclick = () => {
    const l = logs.find(x => x.id == b.dataset.edit);
    form.startEdit(l.id, {...l, full_tank: l.full_tank ? "true" : "false"});
  });
  $$("[data-del]").forEach(b => b.onclick = async () => {
    if (!confirm("Delete this fuel log?")) return;
    try { await api(`/api/fuel-logs/${b.dataset.del}`, {method: "DELETE"}); await loadFuel(); }
    catch (e) { say($("#fuel-form-card"), e.message); }
  });
}

// ---------- maintenance ----------
async function loadMaintenance() {
  if (role === "driver") $("#mechanic-forms").hidden = true;
  const [alerts, records, vehicles, tasks] = await Promise.all([
    api("/api/maintenance/alerts"), api("/api/maintenance/records?limit=40"), api("/api/vehicles"), api("/api/maintenance/tasks")]);
  table($("#alerts-table"), alerts.slice(0, 60), alertColumns);
  table($("#records-table"), records, [
    {label: "Date", get: r => r.service_date}, {label: "Vehicle", get: r => r.plate}, {label: "Service", get: r => r.description},
    {label: "Category", get: r => r.category}, {label: "Odometer", get: r => num(r.odometer_km)}, {label: "Cost", get: r => peso(r.cost)},
  ], role === "owner" ? r => `<button class="small ghost" data-del="${r.id}">Delete</button>` : null);
  $$("[data-del]").forEach(b => b.onclick = async () => {
    if (!confirm("Delete this service record?")) return;
    try { await api(`/api/maintenance/records/${b.dataset.del}`, {method: "DELETE"}); await loadMaintenance(); }
    catch (e) { say(document, e.message); }
  });
  $$(".vehicle-select").forEach(sel => { if (!sel.options.length) sel.innerHTML = vehicles.map(v => `<option value="${v.id}">${esc(v.plate)}</option>`).join(""); });
  const taskSelect = $("#task-select");
  const fillTasks = () => {
    const vid = $("#record-form").elements.vehicle_id.value;
    taskSelect.innerHTML = '<option value="">None</option>' + tasks.filter(t => t.vehicle_id == vid)
      .map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("");
  };
  $("#record-form").elements.vehicle_id.onchange = fillTasks; fillTasks();
}

// ---------- report ----------
async function loadReport() {
  const input = $("#month-input");
  if (!input.value) input.value = new Date().toISOString().slice(0, 7);
  const m = input.value;
  try {
    say(document, "");
    const r = await api(`/api/reports/monthly?month=${encodeURIComponent(m)}`);
    const t = r.totals;
    $("#report-stats").innerHTML = [
      [peso(t.total_cost), "total expenses"], [peso(t.fuel_cost), "fuel"], [peso(t.maintenance_cost), "maintenance"],
      [num(t.km) + " km", "measured distance"], [t.km_per_liter ?? "—", "km per liter"],
      [peso(t.fuel_cost_per_km), "fuel cost per km"], [peso(t.all_in_cost_per_km), "all-in cost per km"],
    ].map(([v, l]) => `<div class="card stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
    $("#report-chart").src = `/api/reports/monthly.png?month=${encodeURIComponent(m)}&t=${Date.now()}`;
    table($("#report-table"), r.vehicles, [
      {label: "Vehicle", get: v => v.plate}, {label: "Fuel", get: v => peso(v.fuel_cost)}, {label: "Maintenance", get: v => peso(v.maintenance_cost)},
      {label: "Total", get: v => peso(v.total_cost)}, {label: "km", get: v => num(v.km)}, {label: "km/L", get: v => num(v.km_per_liter, 2)},
      {label: "Fuel ₱/km", get: v => peso(v.cost_per_km)},
    ]);
    const node = n => `<li>${esc(n.name)}: <b>${peso(n.total)}</b>${n.children.length ? `<ul class="tree">${n.children.map(node).join("")}</ul>` : ""}</li>`;
    $("#category-tree").innerHTML = `<ul class="tree root">${node(r.categories)}</ul>`;
  } catch (e) { say(document, e.message); }
}

// ---------- pipeline ----------
function showRun(run) {
  const el = $("#last-run");
  if (!run.stages.length) { el.className = "empty"; el.textContent = "The pipeline has not run yet."; return; }
  el.className = "table-wrap";
  const rows = run.stages.map(s => `<tr><td>${esc(s.stage)}</td><td>${badge(s.status)}</td><td>${s.records_in}</td><td>${s.records_out}</td><td>${s.rejected}</td><td>${s.seconds}s</td></tr>` +
    s.errors.map(e => `<tr><td></td><td colspan="5" class="muted">row ${esc(e.row)}: ${esc(e.reason)}</td></tr>`).join("")).join("");
  el.innerHTML = `<p>Run <b>${esc(run.run_id)}</b> at ${esc(run.run_at || "")}: ${badge(run.status)}</p>
    <table><thead><tr><th>Stage</th><th>Status</th><th>In</th><th>Out</th><th>Rejected</th><th>Time</th></tr></thead><tbody>${rows}</tbody></table>`;
}
async function loadPipeline() {
  showRun(await api("/api/pipeline/last"));
  const btn = $("#run-pipeline");
  if (role !== "owner") btn.disabled = true;
  btn.onclick = async () => {
    btn.disabled = true; say(document, "");
    try { showRun(await api("/api/pipeline/run", {method: "POST"})); }
    catch (e) { say(document, e.message); }
    finally { btn.disabled = role !== "owner"; }
  };
}

// ---------- team ----------
async function loadTeam() {
  const users = await api("/api/users");
  table($("#team-table"), users, [
    {label: "ID", get: u => u.id}, {label: "Name", get: u => u.full_name},
    {label: "Username", get: u => u.username}, {label: "Role", html: u => badge(u.role)},
  ]);
}

// ---------- boot ----------
(async function () {
  try {
    if (page === "dashboard") await loadDashboard();
    if (page === "vehicles") {
      wireForm($("#vehicle-form"), {onSaved: loadVehicles, toBody: b => ({...b, driver_id: b.driver_id || null})});
      await loadVehicles();
    }
    if (page === "fuel") {
      wireForm($("#fuel-form"), {onSaved: loadFuel, toBody: b => ({...b, vehicle_id: fuelVehicle, full_tank: b.full_tank === "true"})});
      $("#route-form").addEventListener("submit", async ev => {
        ev.preventDefault();
        const card = ev.target.parentElement, q = new URLSearchParams(new FormData(ev.target));
        try { const r = await api("/api/route-distance?" + q); say(card, `Road distance: ${r.distance_km} km`, "ok"); }
        catch (e) { say(card, e.message); }
      });
      await loadFuel();
    }
    if (page === "maintenance") {
      const toBody = b => Object.fromEntries(Object.entries(b).filter(([, v]) => v !== ""));
      wireForm($("#record-form"), {onSaved: loadMaintenance, toBody});
      wireForm($("#task-form"), {onSaved: loadMaintenance, toBody});
      await loadMaintenance();
    }
    if (page === "reports") { $("#month-input").addEventListener("change", loadReport); await loadReport(); }
    if (page === "pipeline") await loadPipeline();
    if (page === "team") { wireForm($("#team-form"), {onSaved: loadTeam}); await loadTeam(); }
  } catch (e) { const box = $(".msg"); if (box) say(document, e.message); else console.error(e); }
})();
