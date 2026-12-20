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
  if (kind === "ok") {  // good news is a toast, so it is seen even when the form is on another tab
    if (box) box.className = "msg";
    if (text) toast(text);
    return;
  }
  if (!box) return;
  box.textContent = text || "";
  box.className = "msg" + (text ? " show " + kind : "");
}

function toast(text, kind = "ok") {
  const host = $("#toasts");
  if (!host) return;
  const el = document.createElement("div");
  el.className = "toast" + (kind === "error" ? " error" : "");
  el.textContent = text;
  host.append(el);
  setTimeout(() => el.remove(), 4500);
}

const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

function table(el, rows, columns, actions, emptyText) {
  if (!rows.length) { el.className = "empty"; el.textContent = emptyText || "Nothing here yet."; return; }
  el.className = "";
  const head = columns.map(c => `<th>${esc(c.label)}</th>`).join("") + (actions ? "<th></th>" : "");
  // cells stay on one line (dates, plates, money); only columns marked wrap:true may break into lines
  const body = rows.map((r, i) => "<tr>" + columns.map(c => `<td${c.wrap ? ' class="wrap"' : ""}>${c.html ? c.html(r) : esc(c.get(r))}</td>`).join("")
    + (actions ? `<td><div class="acts">${actions(r, i)}</div></td>` : "") + "</tr>").join("");
  el.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

const alertColumns = [
  {label: "Vehicle", get: a => a.plate}, {label: "Task", wrap: true, get: a => a.task},
  {label: "Status", html: a => badge(a.state)},
  {label: "Km left", get: a => a.remaining_km == null ? "—" : num(a.remaining_km)},
  {label: "Due date", get: a => a.due_date || "—"},
  {label: "Est. days (km)", get: a => a.est_days_to_due ?? "—"},
];

const todayLocal = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const setToday = (form, ...names) => names.forEach(n => { if (form.elements[n] && !form.elements[n].value) form.elements[n].value = todayLocal(); });

// list endpoints send the full row count in X-Total-Count so pages can say "Page 2 of 5"
async function apiList(path) {
  let res;
  try { res = await fetch(path, {credentials: "same-origin"}); }
  catch (e) { throw new Error("Cannot reach the server. Check your connection."); }
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (res.status === 401) { location.href = "/login"; }
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status})`);
  return {items: data, total: Number(res.headers.get("X-Total-Count") ?? data.length)};
}

// Previous / Next control. load() reads pg.offset and pg.size, then calls pg.set(total).
function pager(el, size, load) {
  const pg = {offset: 0, size, total: 0};
  const draw = () => {
    const pages = Math.max(1, Math.ceil(pg.total / size)), cur = Math.floor(pg.offset / size) + 1;
    el.hidden = pg.total <= size;
    el.innerHTML = `<span>Showing ${pg.total ? pg.offset + 1 : 0} to ${Math.min(pg.offset + size, pg.total)} of ${pg.total}</span>
      <span class="pager-buttons"><button type="button" class="small ghost" data-step="-1" ${cur <= 1 ? "disabled" : ""}>Previous</button>
      <b>Page ${cur} of ${pages}</b>
      <button type="button" class="small ghost" data-step="1" ${cur >= pages ? "disabled" : ""}>Next</button></span>`;
  };
  el.addEventListener("click", ev => {
    const step = ev.target.closest("[data-step]");
    if (!step || step.disabled) return;
    pg.offset = Math.max(0, pg.offset + Number(step.dataset.step) * size);
    load();
  });
  pg.set = total => {
    pg.total = total;
    if (pg.offset >= total && pg.offset > 0) { pg.offset = Math.max(0, (Math.ceil(total / size) - 1) * size); load(); return; }
    draw();
  };
  pg.reset = () => { pg.offset = 0; };
  return pg;
}

// 'abc1234', 'ABC-1234' and 'abc 1234' all turn into 'ABC 1234' while typing
function formatPlate(value) {
  const text = value.toUpperCase().replace(/[^A-Z0-9]/g, "");
  const letters = text.match(/^[A-Z]{0,3}/)[0];
  const digits = text.slice(letters.length).replace(/\D/g, "").slice(0, 4);
  return digits ? `${letters} ${digits}` : letters;
}

// Tabs: every kind of content (list, add form, history, schedules) gets its own view. The # in the address picks the tab.
function showTab(name) {
  const tabs = $$(".tabs [data-tab]");
  if (!tabs.length) return;
  const target = tabs.some(t => t.dataset.tab === name) ? name : tabs[0].dataset.tab;
  tabs.forEach(t => { const on = t.dataset.tab === target; t.setAttribute("aria-selected", String(on)); t.tabIndex = on ? 0 : -1; });
  $$("[data-panel]").forEach(panel => { panel.hidden = panel.dataset.panel !== target; });
  if (location.hash.slice(1) !== target) history.replaceState(null, "", "#" + target);
  tabs.find(t => t.dataset.tab === target).scrollIntoView({inline: "nearest", block: "nearest"});
  if (page === "rent") $$("[data-tab-link]").forEach(a => { if (a.dataset.tabLink === target) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
}
function initTabs() {
  const bar = $(".tabs");
  if (!bar) return;
  bar.addEventListener("click", ev => { const tab = ev.target.closest("[data-tab]"); if (tab) showTab(tab.dataset.tab); });
  bar.addEventListener("keydown", ev => {
    if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
    const tabs = $$("[data-tab]", bar), i = tabs.findIndex(t => t.getAttribute("aria-selected") === "true");
    const next = tabs[(i + (ev.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    showTab(next.dataset.tab); next.focus();
  });
  window.addEventListener("hashchange", () => showTab(location.hash.slice(1)));
  showTab(location.hash.slice(1));
}

// live price while the person picks dates: days x rate, and whether the dates are free
function wireQuote(form, box) {
  let timer = null;
  const run = async () => {
    const q = new URLSearchParams({vehicle_id: form.elements.vehicle_id.value, start_date: form.elements.start_date.value, end_date: form.elements.end_date.value});
    if (![...q.values()].every(Boolean)) { box.textContent = ""; box.className = "quote"; return; }
    try {
      const r = await api("/api/rentals/quote?" + q);
      box.className = "quote " + (r.available ? "ok" : "bad");
      box.innerHTML = `<b>${peso(r.total)}</b> for ${r.days} day${r.days === 1 ? "" : "s"} at ${peso(r.daily_rate)} per day. ` +
        (r.available ? "These dates are free." : `Already booked from ${esc(r.conflict.start_date)} to ${esc(r.conflict.end_date)}.`);
    } catch (e) { box.className = "quote bad"; box.textContent = e.message; }
  };
  form.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 250); });
  [form.elements.start_date, form.elements.end_date].forEach(i => { i.min = todayLocal(); });
  return run;
}

// ---------- shell: phone drawer and the counts beside menu items ----------
function initShell() {
  const open = $("#nav-open"), close = $("#nav-close"), scrim = $("#scrim");
  if (!open) return;
  const set = on => { document.body.classList.toggle("nav-open", on); open.setAttribute("aria-expanded", String(on)); (on ? close : open).focus(); };
  open.onclick = () => set(true); close.onclick = () => set(false); scrim.onclick = () => set(false);
  document.addEventListener("keydown", ev => { if (ev.key === "Escape" && document.body.classList.contains("nav-open")) set(false); });
}
let summaryPromise = null;
const getSummary = () => (summaryPromise = summaryPromise || api("/api/summary"));
async function loadBadges() {
  if (document.body.dataset.signedIn !== "1") return;
  try {
    const s = await getSummary();
    const set = (slug, n) => { const el = $(`[data-badge="${slug}"]`); if (el) el.textContent = n > 0 ? n : ""; };
    if (s.role === "owner") { set("rentals", s.pending_rentals); set("maintenance", s.open_requests); }
    if (s.role === "mechanic") set("maintenance", s.open_requests);
    if (s.role === "driver") set("maintenance", s.overdue_jobs);
    if (s.role === "renter") set("bookings", s.to_pay);
  } catch (e) { /* the counts are a bonus, the page works without them */ }
}
function renderTodo(s) {
  const many = (n, one, more) => `${n} ${n === 1 ? one : more}`;
  const items = [], add = (n, text, href, sev, label) => { if (n > 0) items.push({text, href, sev, label}); };
  if (role === "owner") {
    add(s.pending_rentals, `${many(s.pending_rentals, "booking request", "booking requests")} waiting for your answer`, "/rentals", "warn", "Review");
    add(s.unpaid_rentals, `${many(s.unpaid_rentals, "confirmed booking", "confirmed bookings")} not paid yet`, "/rentals", "warn", "See bookings");
  }
  if (role === "owner" || role === "mechanic") {
    add(s.urgent_requests, `${many(s.urgent_requests, "urgent problem report", "urgent problem reports")} from drivers`, "/maintenance#requests", "bad", "Open");
    const rest = s.open_requests - s.urgent_requests, other = s.urgent_requests ? "other " : "";
    add(rest, `${many(rest, other + "open problem report", other + "open problem reports")}`, "/maintenance#requests", "warn", "Open");
  }
  if (role === "driver") add(s.open_requests, `${many(s.open_requests, "problem report", "problem reports")} you sent still waiting for the mechanic`, "/maintenance#requests", "", "See reports");
  add(s.overdue_jobs, `${many(s.overdue_jobs, "maintenance job", "maintenance jobs")} overdue`, "/maintenance", "bad", "See jobs");
  add(s.due_soon_jobs, `${many(s.due_soon_jobs, "maintenance job", "maintenance jobs")} due soon`, "/maintenance", "warn", "See jobs");
  const box = $("#todo");
  box.hidden = false;
  box.innerHTML = "<h2>To do</h2>" + (items.length
    ? "<ul>" + items.map(i => `<li><span class="sev ${i.sev}"></span><span>${esc(i.text)}</span><a class="button small ghost" href="${i.href}">${i.label}</a></li>`).join("") + "</ul>"
    : '<p class="done"><svg class="ico" aria-hidden="true"><use href="#i-check"/></svg>Nothing needs your attention right now.</p>');
}

// ---------- auth ----------
$("#logout")?.addEventListener("click", async () => { await api("/api/logout", {method: "POST"}); location.href = "/login"; });
for (const [id, url] of [["login-form", "/api/login"], ["register-form", "/api/register"]]) {
  $("#" + id)?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const form = ev.target, btn = $("button[type=submit]", form);
    btn.disabled = true; say(form.parentElement, "");
    try { await api(url, {method: "POST", body: Object.fromEntries(new FormData(form))}); location.href = form.dataset.next || "/"; }
    catch (e) { say(form.parentElement, e.message); }
    finally { btn.disabled = false; }
  });
}

// ---------- generic create / edit form ----------
// login page: choosing who you are fills in the test account and gives the page that role's colour
$$(".role").forEach(btn => btn.addEventListener("click", () => {
  $$(".role").forEach(b => b.setAttribute("aria-checked", String(b === btn)));
  document.body.dataset.role = btn.dataset.role;
  $("#login-user").value = btn.dataset.user; $("#login-pass").value = "demo12345";
}));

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
      const saved = await api(editId ? `${form.dataset.endpoint}/${editId}` : form.dataset.endpoint, {method: editId ? "PUT" : "POST", body});
      say(card, editId ? "Saved changes." : "Saved.", "ok");
      reset(); await onSaved(saved);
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
const requestColumns = [
  {label: "Vehicle", html: r => `${esc(r.plate)}<span class="sub">${esc(r.reporter_name || "Driver")}, ${esc((r.created_at || "").slice(0, 10))}</span>`},
  {label: "Problem", wrap: true, get: r => r.description}, {label: "Urgency", html: r => badge(r.urgency)},
  {label: "Status", html: r => badge(r.status)},
  {label: "Reply", wrap: true, html: r => r.response ? `<span class="reply">${esc(r.response)}</span>` : "—"},
];
// ---------- driver: home screen with one card per vehicle ----------
const carCard = (v, jobs) => {
  const worst = jobs.find(j => j.state === "overdue") || jobs[0];
  const more = jobs.length > 1 ? ` and ${jobs.length - 1} more` : "";
  const due = !worst ? '<p class="mycar-due">Nothing is due. This vehicle is up to date.</p>'
    : `<p class="mycar-due ${worst.state === "overdue" ? "bad" : "warn"}">${esc(worst.task)} ${worst.state === "overdue" ? "is overdue" : "is due soon"}${more}</p>`;
  return `<article class="mycar"><div class="plate">${esc(v.plate)}</div>
    <div class="mycar-meta"><span>${esc(v.make_model)}</span><span><b>${num(v.odometer_km)}</b> km</span><span>Fuel efficiency ${badge(v.rating)}</span></div>
    ${due}
    <div class="big-actions"><a class="button" href="/fuel?vehicle=${v.id}#add">Add fuel</a><a class="button ghost" href="/maintenance?vehicle=${v.id}#report">Report a problem</a></div>
    <a href="/q/${esc(v.qr_token)}">Open this vehicle's page</a></article>`;
};
async function loadDriverHome() {
  const [vehicles, alerts, requests] = await Promise.all([
    api("/api/vehicles"), api("/api/maintenance/alerts?state=attention"), apiList("/api/maintenance/requests?limit=5")]);
  $("#my-vehicles").innerHTML = vehicles.length ? vehicles.map(v => carCard(v, alerts.filter(a => a.vehicle_id === v.id))).join("")
    : '<div class="card empty">No vehicle is assigned to you yet. Ask the fleet owner.</div>';
  const km = vehicles.reduce((n, v) => n + v.total_km, 0), liters = vehicles.reduce((n, v) => n + v.total_liters, 0);
  const cost = vehicles.reduce((n, v) => n + v.fuel_cost, 0);
  $("#stats").innerHTML = [[vehicles.length, vehicles.length === 1 ? "vehicle" : "vehicles"], [km && liters ? num(km / liters, 2) : "—", "km per liter"],
    [km ? peso(cost / km) : "—", "fuel cost per km"]].map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
  table($("#requests-table"), requests.items, requestColumns, null, "You have not reported anything. Use Report a problem on a vehicle if you notice something wrong.");
}

// ---------- mechanic: job board ----------
const requestJob = r => {
  const tone = r.urgency === "urgent" ? "bad" : r.urgency === "low" ? "warn" : "";
  const moves = r.status === "open" ? [["in_progress", "Start", ""], ["done", "Mark done", "ghost"], ["declined", "Decline", "ghost"]]
                                    : [["done", "Mark done", ""], ["declined", "Decline", "ghost"]];
  return `<article class="job ${tone}"><div class="job-top"><span class="plate-mini">${esc(r.plate)}</span>${badge(r.urgency)}</div>
    <p><b>${esc(r.description)}</b></p><small>${esc(r.reporter_name || "Driver")}, ${esc((r.created_at || "").slice(0, 10))}</small>
    ${r.response ? `<small>Reply: ${esc(r.response)}</small>` : ""}
    <div class="job-actions">${moves.map(([to, label, cls]) => `<button class="${cls}" data-rq="${to}" data-id="${r.id}">${label}</button>`).join("")}</div></article>`;
};
const alertJob = a => `<article class="job ${a.state === "overdue" ? "bad" : "warn"}"><div class="job-top"><span class="plate-mini">${esc(a.plate)}</span>${badge(a.state)}</div>
  <p><b>${esc(a.task)}</b></p><small>${a.remaining_km == null ? "" : (a.remaining_km < 0 ? num(-a.remaining_km) + " km over" : num(a.remaining_km) + " km left")}${a.due_date ? ", due " + esc(a.due_date) : ""}</small>
  <div class="job-actions"><a class="button small ghost" href="/maintenance#log">Log this service</a></div></article>`;
async function loadBoard() {
  const [open, doing, overdue, soon] = await Promise.all([
    apiList("/api/maintenance/requests?status=open&limit=8"), apiList("/api/maintenance/requests?status=in_progress&limit=8"),
    apiList("/api/maintenance/alerts?state=overdue&limit=5"), apiList("/api/maintenance/alerts?state=due_soon&limit=5")]);
  const lane = (key, data, render, link, none) => {
    $("#count-" + key).textContent = data.total || "";
    $("#lane-" + key).innerHTML = data.items.length ? data.items.map(render).join("") + (data.total > data.items.length ? `<p class="none"><a href="${link}">See all ${data.total}</a></p>` : "") : `<p class="none">${none}</p>`;
  };
  lane("open", open, requestJob, "/maintenance#requests", "No new requests from drivers.");
  lane("doing", doing, requestJob, "/maintenance#requests", "Nothing in progress. Press Start on a request.");
  lane("overdue", overdue, alertJob, "/maintenance#due", "Nothing is overdue.");
  lane("soon", soon, alertJob, "/maintenance#due", "Nothing is due soon.");
  $$("#board [data-rq]").forEach(b => b.onclick = () => answerRequest(b, loadBoard, msg => say($("#board-msg").parentElement, msg)));
}

const pesoWhole = n => n == null ? "—" : "₱" + Math.round(n).toLocaleString("en-US");
const monthName = ym => new Date(ym + "-01T00:00:00").toLocaleString("en", {month: "long"});
async function loadDashboard() {
  if (role === "driver") return loadDriverHome();
  if (role === "mechanic") return loadBoard();
  const money = true, staff = true;
  const [alerts, vehicles, requests, sum] = await Promise.all([
    api("/api/maintenance/alerts?state=attention"),
    money ? api("/api/vehicles") : null,
    staff ? apiList("/api/maintenance/requests?status=open&limit=8") : null,
    getSummary()]);
  renderTodo(sum);
  $("#count-attention").textContent = alerts.length || "";
  table($("#alerts-table"), alerts.slice(0, 8), alertColumns, null, "Nothing is due. Every vehicle is up to date.");
  $("#alerts-more").innerHTML = alerts.length > 8 ? `<a href="/maintenance">See all ${alerts.length} in Maintenance</a>` : "";
  if (requests) {
    $("#count-requests").textContent = requests.total || "";
    table($("#requests-table"), requests.items, requestColumns, null, "No open problem reports. Drivers send them from their Maintenance page.");
  }
  if (!vehicles) return;
  const km = vehicles.reduce((s, v) => s + v.total_km, 0);
  const liters = vehicles.reduce((s, v) => s + v.total_liters, 0);
  const cost = vehicles.reduce((s, v) => s + v.fuel_cost, 0);
  const cells = [[vehicles.length, role === "driver" ? "your vehicles" : "vehicles"], [km && liters ? num(km / liters, 2) : "—", "km per liter"],
                 [km ? peso(cost / km) : "—", "fuel cost per km"]];
  if (role === "owner") cells.push([pesoWhole(sum.spent_month), `spent in ${monthName(sum.month)}`], [pesoWhole(sum.collected_month), `rent collected in ${monthName(sum.month)}`]);
  $("#stats").innerHTML = cells.map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
  table($("#vehicle-table"), vehicles.slice(0, 8), [
    {label: "Plate", get: v => v.plate}, {label: "Type", get: v => v.kind_label},
    {label: "Odometer", get: v => num(v.odometer_km) + " km"},
    {label: "km/L", get: v => num(v.avg_km_per_liter, 2)}, {label: "Target", get: v => v.benchmark_kmpl},
    {label: "Rating", html: v => badge(v.rating)}, {label: "Fuel cost/km", get: v => peso(v.avg_cost_per_km)},
  ]);
  $("#vehicles-more").innerHTML = vehicles.length > 8 ? `<a href="/vehicles">See all ${vehicles.length} vehicles</a>` : "";
}

// ---------- vehicles ----------
let vehiclePager = null;
const vehicleMsg = (text, kind) => say($("#vehicle-msg").parentElement, text, kind);
async function refreshRateCount() {
  if (!$("#no-rate-count")) return;
  const missing = (await api("/api/vehicles")).filter(v => !(v.daily_rate > 0)).length;
  $("#no-rate-count").textContent = missing ? `${missing} vehicle${missing === 1 ? "" : "s"}` : "No vehicles";
}
async function loadVehicles() {
  const canEdit = role === "owner", money = role !== "mechanic";
  const query = ($("#vehicle-search")?.value || "").trim();
  const {items: vehicles, total} = await apiList(`/api/vehicles?limit=${vehiclePager.size}&offset=${vehiclePager.offset}` + (query ? `&q=${encodeURIComponent(query)}` : ""));
  const columns = [
    {label: "Plate", get: v => v.plate},
    {label: "Model", wrap: true, html: v => `${esc(v.make_model)}<span class="sub">${esc(v.kind_label)}, ${esc(v.year)}</span>`},
    {label: "Odometer", get: v => num(v.odometer_km) + " km"},
    {label: "Rent per day", get: v => v.daily_rate > 0 ? pesoWhole(v.daily_rate) : "Not for rent"},
    {label: "km/L", get: v => num(v.avg_km_per_liter, 2)},
  ];
  if (money) columns.push({label: "Fuel cost/km", get: v => peso(v.avg_cost_per_km)});
  table($("#vehicle-table"), vehicles, columns, v => `<a class="button small ghost" href="/q/${esc(v.qr_token)}">Sheet</a>` + (canEdit
    ? ` <a class="button small ghost" href="/labels?vehicle_id=${v.id}">QR</a> <button class="small ghost" data-edit="${v.id}">Edit</button> <button class="small ghost" data-del="${v.id}">Delete</button>` : ""),
    query ? `No vehicle matches "${query}".` : role === "driver" ? "No vehicle is assigned to you yet. Ask the fleet owner." : "No vehicles yet. Add one in the Add or edit a vehicle tab.");
  vehiclePager.set(total);
  $$("[data-edit]").forEach(b => b.onclick = () => $("#vehicle-form").startEdit(b.dataset.edit, vehicles.find(v => v.id == b.dataset.edit)));
  $$("[data-del]").forEach(b => b.onclick = async () => {
    if (!confirm("Delete this vehicle and all its logs?")) return;
    try { await api(`/api/vehicles/${b.dataset.del}`, {method: "DELETE"}); await loadVehicles(); await refreshRateCount(); }
    catch (e) { vehicleMsg(e.message); }
  });
}

// ---------- fuel ----------
let fuelVehicle = null, fuelPager = null;
async function loadFuel() {
  const select = $("#vehicle-select");
  if (!select.options.length) {
    const vehicles = await api("/api/vehicles");
    select.innerHTML = vehicles.map(v => `<option value="${v.id}">${esc(v.plate)}, ${esc(v.kind_label)}</option>`).join("");
    const wanted = new URLSearchParams(location.search).get("vehicle");
    if (wanted && [...select.options].some(o => o.value === wanted)) select.value = wanted;
    select.onchange = () => { fuelPager.reset(); loadFuel(); };
  }
  fuelVehicle = select.value;
  if (!fuelVehicle) {
    $("#fuel-form-card").hidden = true; $("#route-card").hidden = true;
    $("#fuel-table").textContent = role === "driver" ? "No vehicle is assigned to you yet. Ask the fleet owner." : "No vehicles yet.";
    return;
  }
  const [{items: logs, total}, eff] = await Promise.all([
    apiList(`/api/fuel-logs?vehicle_id=${fuelVehicle}&limit=${fuelPager.size}&offset=${fuelPager.offset}`), api(`/api/vehicles/${fuelVehicle}/efficiency`)]);
  const s = eff.summary;
  $("#efficiency-summary").innerHTML = [
    [num(s.avg_km_per_liter, 2), `km per liter (target ${eff.benchmark_kmpl})`], [peso(s.avg_cost_per_km), "fuel cost per km"],
    [num(s.total_km) + " km", "measured distance"], [eff.rating ? eff.rating : "—", "rating"],
  ].map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
  const form = $("#fuel-form");
  table($("#fuel-table"), logs, [
    {label: "Date", get: l => l.log_date}, {label: "Odometer", get: l => num(l.odometer_km)},
    {label: "Liters", get: l => num(l.liters, 2)}, {label: "₱/L", get: l => num(l.price_per_liter, 2)},
    {label: "Total", get: l => peso(l.total_cost)}, {label: "Full", get: l => l.full_tank ? "Yes" : "No"},
  ], l => `<button class="small ghost" data-edit="${l.id}">Edit</button> ` +
          (role === "owner" ? `<button class="small ghost" data-del="${l.id}">Delete</button>` : ""));
  fuelPager.set(total);
  setToday(form, "log_date");
  $$("[data-edit]").forEach(b => b.onclick = () => {
    const l = logs.find(x => x.id == b.dataset.edit);
    form.startEdit(l.id, {...l, full_tank: l.full_tank ? "true" : "false"});
  });
  $$("[data-del]").forEach(b => b.onclick = async () => {
    if (!confirm("Delete this fuel log?")) return;
    try { await api(`/api/fuel-logs/${b.dataset.del}`, {method: "DELETE"}); await loadFuel(); }
    catch (e) { say($("#fuel-table").parentElement, e.message); }
  });
}

// ---------- maintenance: due alerts, requests, schedules, history, each on its own tab ----------
let alertPager = null, requestPager = null, taskPager = null, recordPager = null;
const isStaff = () => role === "owner" || role === "mechanic";
async function loadAlerts() {
  const {items, total} = await apiList(`/api/maintenance/alerts?limit=${alertPager.size}&offset=${alertPager.offset}`);
  table($("#alerts-table"), items, alertColumns, null, "Nothing is due. Every vehicle is up to date.");
  alertPager.set(total);
}
async function refreshRequestCount() {
  const open = await apiList("/api/maintenance/requests?status=open&limit=1");
  $("#count-requests").textContent = open.total || "";
}
async function loadRequests() {
  const status = $("#request-filter").value;
  const {items, total} = await apiList(`/api/maintenance/requests?limit=${requestPager.size}&offset=${requestPager.offset}` + (status ? `&status=${status}` : ""));
  const moves = {open: [["in_progress", "Start"], ["done", "Mark done"], ["declined", "Decline"]], in_progress: [["done", "Mark done"], ["declined", "Decline"]]};
  const staffActions = r => (moves[r.status] || []).map(([to, label]) => `<button class="small ghost" data-rq="${to}" data-id="${r.id}">${label}</button>`).join(" ");
  const driverActions = r => r.status === "open" ? `<button class="small ghost" data-rq="cancelled" data-id="${r.id}">Cancel request</button>` : "";
  table($("#requests-table"), items, requestColumns, isStaff() ? staffActions : driverActions,
    isStaff() ? "No problem reports yet. Drivers send them from their Maintenance page." : "You have not reported anything. Use Report a problem if you notice something wrong.");
  requestPager.set(total);
  $$("#requests-table [data-rq]").forEach(b => b.onclick = () => answerRequest(b, async () => {
    say($("#request-msg").parentElement, ""); await loadRequests(); await refreshRequestCount();
  }, msg => say($("#request-msg").parentElement, msg)));
}
// Start, Mark done, Decline or Cancel on a request card or row. Declining asks for a reason the driver will read.
async function answerRequest(btn, reload, fail) {
  const body = {status: btn.dataset.rq};
  if (body.status === "declined") {
    const reason = prompt("Why is this request declined? The driver will see your reason.");
    if (reason === null) return;
    body.response = reason;
  }
  try { await api(`/api/maintenance/requests/${btn.dataset.id}`, {method: "PATCH", body}); await reload(); }
  catch (e) { fail(e.message); }
}
async function loadTasks() {
  const {items, total} = await apiList(`/api/maintenance/tasks?limit=${taskPager.size}&offset=${taskPager.offset}`);
  table($("#tasks-table"), items, [
    {label: "Vehicle", get: t => t.plate}, {label: "Task", wrap: true, get: t => t.name}, {label: "Category", get: t => t.category},
    {label: "Every", get: t => [t.interval_km ? num(t.interval_km) + " km" : "", t.interval_days ? t.interval_days + " days" : ""].filter(Boolean).join(" or ") || "—"},
    {label: "Last done", get: t => [t.last_done_date, t.last_done_km != null ? num(t.last_done_km) + " km" : ""].filter(Boolean).join(", ") || "—"},
  ]);
  taskPager.set(total);
}
async function loadRecords() {
  const {items, total} = await apiList(`/api/maintenance/records?limit=${recordPager.size}&offset=${recordPager.offset}`);
  table($("#records-table"), items, [
    {label: "Date", get: r => r.service_date}, {label: "Vehicle", get: r => r.plate}, {label: "Service", wrap: true, get: r => r.description},
    {label: "Category", get: r => r.category}, {label: "Odometer", get: r => num(r.odometer_km)}, {label: "Cost", get: r => peso(r.cost)},
  ], role === "owner" ? r => `<button class="small ghost" data-del="${r.id}">Delete</button>` : null);
  recordPager.set(total);
  $$("#records-table [data-del]").forEach(b => b.onclick = async () => {
    if (!confirm("Delete this service record?")) return;
    try { await api(`/api/maintenance/records/${b.dataset.del}`, {method: "DELETE"}); await loadRecords(); }
    catch (e) { say($("#records-table").parentElement, e.message); }
  });
}

// ---------- bills: a mechanic bills the owner, the owner pays by QR ----------
let billPager = null, billStop = null, billPoll = null;
function closeBillQr() {
  if (billStop) billStop(); clearInterval(billPoll); billStop = billPoll = null;
  $("#bill-qr-card").hidden = true;
}
async function showBillQr(b, qrUrl) {
  closeBillQr();
  const msgBox = $("#bill-msg").parentElement;
  try {
    const url = qrUrl || (await api(`/api/bills/${b.id}/qr`, {method: "POST"})).qr_url;
    const fresh = await api(`/api/bills/${b.id}`);
    $("#bill-qr-amount").textContent = peso(b.amount); $("#bill-qr-for").textContent = `${b.plate}: ${b.description}`;
    $("#bill-qr-img").src = `/api/bills/${b.id}/qr.svg?t=${Date.now()}`; $("#bill-qr-open").href = url;
    $("#bill-qr-status").textContent = "Waiting for the payment…"; $("#bill-qr-card").hidden = false; say(msgBox, "");
    $("#bill-qr-card").scrollIntoView({behavior: "smooth", block: "center"});
    billStop = countdown($("#bill-countdown"), fresh.expires_at, () => { closeBillQr(); say(msgBox, "The QR code ran out of time. Press New QR on the bill."); loadBills(); });
    billPoll = setInterval(async () => {
      try {
        const now = await api(`/api/bills/${b.id}`);
        if (now.status === "paid") { closeBillQr(); toast(`Bill paid. Reference ${now.reference}. It is now in the service history.`); await Promise.all([loadBills(), loadRecords()]); }
        else if (now.status === "cancelled") { closeBillQr(); await loadBills(); }
        else if (!now.qr_active) { closeBillQr(); say(msgBox, "That QR code is no longer valid (declined or replaced). Press New QR on the bill."); await loadBills(); }
      } catch (e) { /* keep waiting */ }
    }, 2000);
  } catch (e) { say(msgBox, e.message); }
}
async function loadBills() {
  const status = $("#bill-filter").value;
  const {items, total} = await apiList(`/api/bills?limit=${billPager.size}&offset=${billPager.offset}` + (status ? `&status=${status}` : ""));
  $("#count-bills").textContent = items.filter(b => b.status === "pending").length || "";
  table($("#bills-table"), items, [
    {label: "Date", get: b => b.service_date}, {label: "Vehicle", get: b => b.plate}, {label: "Service", wrap: true, get: b => b.description},
    ...(role === "owner" ? [{label: "Mechanic", get: b => b.mechanic_name || "—"}] : []),
    {label: "Amount", get: b => peso(b.amount)},
    {label: "Status", html: b => badge(b.status === "pending" ? "waiting" : b.status) + (b.reference ? `<span class="sub">${esc(b.reference)}</span>` : "")},
  ], b => b.status !== "pending" ? "" : `<button class="small ghost" data-showqr="${b.id}">${b.qr_active ? "Show QR" : "New QR"}</button><button class="small ghost" data-cancelbill="${b.id}">Cancel</button>`,
  "No bills yet.");
  billPager.set(total);
  const byId = Object.fromEntries(items.map(b => [b.id, b]));
  $$("#bills-table [data-showqr]").forEach(btn => btn.onclick = () => { const b = byId[btn.dataset.showqr]; showBillQr(b, null); });
  $$("#bills-table [data-cancelbill]").forEach(btn => btn.onclick = async () => {
    if (!confirm("Cancel this bill? Its QR code stops working.")) return;
    try { await api(`/api/bills/${btn.dataset.cancelbill}/cancel`, {method: "POST"}); closeBillQr(); await loadBills(); }
    catch (e) { say($("#bill-msg").parentElement, e.message); }
  });
}
async function setupMaintenance() {
  alertPager = pager($("#alerts-pager"), 10, loadAlerts);
  requestPager = pager($("#requests-pager"), 10, loadRequests);
  $("#request-filter").onchange = () => { requestPager.reset(); loadRequests(); };
  const vehicles = await api("/api/vehicles");
  const options = vehicles.length ? vehicles.map(v => `<option value="${v.id}">${esc(v.plate)}</option>`).join("") : "";
  $$(".vehicle-select").forEach(sel => { sel.innerHTML = options; });
  const wanted = new URLSearchParams(location.search).get("vehicle");
  if (wanted) $$(".vehicle-select").forEach(sel => { if ([...sel.options].some(o => o.value === wanted)) sel.value = wanted; });
  const jobs = [loadAlerts(), loadRequests(), refreshRequestCount()];

  if (role === "driver") {
    if (!vehicles.length) say($("#request-form").closest(".card"), "No vehicle is assigned to you yet. Ask the fleet owner.");
    wireForm($("#request-form"), {onSaved: async () => {
      showTab("requests"); say($("#request-msg").parentElement, "Request sent. The mechanic can now see it.", "ok");
      await Promise.all([loadRequests(), refreshRequestCount()]);
    }});
  }
  if (isStaff()) {
    taskPager = pager($("#tasks-pager"), 10, loadTasks);
    recordPager = pager($("#records-pager"), 10, loadRecords);
    const toBody = b => Object.fromEntries(Object.entries(b).filter(([, v]) => v !== ""));
    const tasks = (await api("/api/maintenance/tasks"));
    const recordForm = $("#record-form"), taskSelect = $("#task-select");
    const fillTasks = () => {
      taskSelect.innerHTML = '<option value="">None</option>' + tasks.filter(t => t.vehicle_id == recordForm.elements.vehicle_id.value)
        .map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("");
    };
    recordForm.elements.vehicle_id.onchange = fillTasks; fillTasks(); setToday(recordForm, "service_date");
    wireForm(recordForm, {toBody, onSaved: async () => { setToday(recordForm, "service_date"); showTab("history"); await Promise.all([loadRecords(), loadAlerts()]); }});
    wireForm($("#task-form"), {toBody, onSaved: async () => { await Promise.all([loadTasks(), loadAlerts()]); }});
    jobs.push(loadTasks(), loadRecords());
    billPager = pager($("#bills-pager"), 10, loadBills);
    $("#bill-filter").onchange = () => { billPager.reset(); loadBills(); };
    $("#bill-qr-close").onclick = closeBillQr;
    if (role === "mechanic") {
      const billForm = $("#bill-form"); setToday(billForm, "service_date");
      wireForm(billForm, {toBody, onSaved: async (made) => {
        setToday(billForm, "service_date"); billForm.elements.description.value = ""; billForm.elements.cost.value = "";
        await loadBills(); await showBillQr(made, made.qr_url);
      }});
    }
    jobs.push(loadBills());
  }
  await Promise.all(jobs);
}

// ---------- rentals: owner ----------
const rentalColumns = (withCustomer) => [
  ...(withCustomer ? [{label: "Customer", get: r => r.customer_name}] : []),
  {label: "Vehicle", get: r => r.plate},
  {label: "Dates", html: r => `${esc(r.start_date)} to ${esc(r.end_date)}<span class="sub">${r.days} day${r.days === 1 ? "" : "s"}</span>`},
  {label: "Total", get: r => peso(r.total_price)}, {label: "Status", html: r => badge(r.status)},
  {label: "Payment", html: r => r.payment_status === "unpaid" && !["confirmed", "completed"].includes(r.status) ? "—"
    : badge(r.payment_status) + (r.payment_status === "partial" ? `<span class="sub">${pesoWhole(r.paid_amount)} of ${pesoWhole(r.total_price)}</span>` : "")
      + (r.status === "pending" && r.paid_amount > 0 ? '<span class="sub">held until you answer</span>' : "")},
];
const canPay = r => ["pending", "confirmed", "completed"].includes(r.status) && ["unpaid", "partial"].includes(r.payment_status);
const receiptLink = r => r.payment_id ? `<a class="button small ghost" href="/receipt/${r.payment_id}">Receipt</a>` : "";
let rentalPager = null;
async function changeRental(id, status, reload) {
  try { await api(`/api/rentals/${id}`, {method: "PATCH", body: {status}}); await reload(); }
  catch (e) { say($("#rental-msg").parentElement, e.message); }
}
async function loadRentals() {
  const status = $("#status-filter").value;
  const {items, total} = await apiList(`/api/rentals?limit=${rentalPager.size}&offset=${rentalPager.offset}` + (status ? `&status=${status}` : ""));
  const moves = {pending: [["confirmed", "Confirm"], ["rejected", "Reject"]], confirmed: [["completed", "Mark returned"], ["cancelled", "Cancel"]]};
  table($("#rental-table"), items, rentalColumns(true),
    r => [...(moves[r.status] || []).map(([to, label]) => `<button class="small ghost" data-move="${to}" data-id="${r.id}">${label}</button>`),
          canPay(r) ? `<button class="small ghost" data-qr="${r.id}" data-balance="${r.balance}" data-customer="${esc(r.customer_name)}">Collect by QR</button><button class="small ghost" data-cash="${r.id}" data-balance="${r.balance}">Record cash</button>` : "", receiptLink(r)].join(" "));
  $$("#rental-table [data-qr]").forEach(b => b.onclick = () => collectByQr(b.dataset.qr, b.dataset.balance, b.dataset.customer));
  rentalPager.set(total);
  $$("#rental-table [data-move]").forEach(b => b.onclick = () => changeRental(b.dataset.id, b.dataset.move, loadRentals));
  $$("#rental-table [data-cash]").forEach(b => b.onclick = async () => {
    const entered = prompt(`How much cash did you receive? The balance is ${pesoWhole(b.dataset.balance)}. Any amount up to the balance works.`, b.dataset.balance);
    if (entered === null) return;
    try { await api(`/api/rentals/${b.dataset.cash}/payments`, {method: "POST", body: {method: "cash", amount: entered}}); toast("Cash payment recorded."); await loadRentals(); }
    catch (e) { say($("#rental-msg").parentElement, e.message); }
  });
}


// owner: show a QR at the counter and let the customer pay it with their phone
let collectStop = null, collectPoll = null;
function closeCollect() {
  if (collectStop) collectStop(); clearInterval(collectPoll); collectStop = collectPoll = null;
  $("#collect-card").hidden = true;
}
async function collectByQr(rentalId, balance, customer) {
  const entered = prompt(`How much will ${customer} pay now? The balance is ${pesoWhole(balance)}. Leave it as is for the whole balance.`, balance);
  if (entered === null) return;
  const msgBox = $("#rental-msg").parentElement;
  try {
    closeCollect();
    const payment = await api(`/api/rentals/${rentalId}/payments`, {method: "POST", body: {method: "gcash", channel: "qr", amount: entered}});
    $("#collect-amount").textContent = peso(payment.amount); $("#collect-who").textContent = `For ${customer}. They scan this with their phone.`;
    $("#collect-img").src = `/api/payments/${payment.id}/qr.svg?t=${Date.now()}`; $("#collect-open").href = payment.qr_url;
    $("#collect-status").textContent = "Waiting for the customer to pay…"; $("#collect-card").hidden = false; say(msgBox, "");
    $("#collect-card").scrollIntoView({behavior: "smooth", block: "center"});
    collectStop = countdown($("#collect-countdown"), payment.expires_at, () => { closeCollect(); say(msgBox, "The QR code ran out of time. Press Collect by QR to make a new one."); });
    collectPoll = setInterval(async () => {
      try {
        const now = await api(`/api/payments/${payment.id}`);
        if (now.status === "paid") { closeCollect(); toast(`Paid ${peso(now.amount)}. Reference ${now.reference}.`); await loadRentals(); }
        else if (now.status === "failed") { closeCollect(); say(msgBox, "The payment did not go through. It was declined or the code ended. Press Collect by QR to try again."); }
      } catch (e) { /* keep waiting */ }
    }, 2000);
  } catch (e) { say(msgBox, e.message); }
}
$("#collect-close")?.addEventListener("click", closeCollect);

// ---------- rentals: renter ----------
let rentablePager = null, myRentalPager = null;
async function loadRentable() {
  const query = ($("#rentable-search")?.value || "").trim();
  const {items, total} = await apiList(`/api/rentable-vehicles?limit=${rentablePager.size}&offset=${rentablePager.offset}` + (query ? `&q=${encodeURIComponent(query)}` : ""));
  $("#rentable-grid").innerHTML = items.length ? items.map(v => `<article class="vcard"><span class="plate-mini">${esc(v.plate)}</span>
      <div><h3>${esc(v.make_model)}</h3><div class="vmeta">${esc(v.kind_label)}, ${esc(v.year)}</div></div>
      <div class="vprice"><b>${pesoWhole(v.daily_rate)}</b> <span>per day</span></div>
      <button data-book="${v.id}" data-plate="${esc(v.plate)}">Book this vehicle</button></article>`).join("")
    : `<p class="empty">${query ? `No vehicle matches "${esc(query)}".` : "No vehicle is open for rent right now. Please check again later."}</p>`;
  rentablePager.set(total);
  $$("[data-book]").forEach(b => b.onclick = () => {
    const form = $("#book-form");
    form.elements.vehicle_id.value = b.dataset.book;
    $("#book-title").textContent = `Request a booking for ${b.dataset.plate}`;
    $("#book-card").hidden = false; $("#quote-box").textContent = "";
    form.scrollIntoView({behavior: "smooth", block: "center"});
  });
}
const bookingNote = r => r.status === "pending" ? (r.paid_amount > 0 ? "Waiting for the owner. Your payment is held and goes back to you if the owner declines."
    : "Waiting for the owner to answer. You can already pay: the money is held and returned if declined.")
  : r.status === "rejected" ? (r.payment_status === "refunded" ? "The owner could not accept this booking. Your payment was refunded." : "The owner could not accept this booking.")
  : r.status === "cancelled" ? (r.payment_status === "refunded" ? "Cancelled. Your payments were refunded." : "Cancelled.")
  : r.payment_status === "paid" ? "Fully paid." : r.payment_status === "partial" ? `You still owe ${peso(r.balance)}.` : "Confirmed. Pay now to keep your booking.";
const bookingCard = r => {
  const closed = ["cancelled", "rejected"].includes(r.status);
  const reached = [true, ["confirmed", "completed"].includes(r.status), r.payment_status === "paid", r.status === "completed"];
  const steps = ["Requested", "Confirmed", "Paid", "Returned"].map((label, i) => `<li class="${reached[i] ? "done" : ""}">${label}</li>`).join("");
  const actions = (r.status === "pending" ? `<button class="ghost" data-cancel="${r.id}">Cancel request</button>` : "")
    + (canPay(r) ? `<a class="button" href="/pay/${r.id}">${r.payment_status === "partial" ? "Pay the balance" : "Pay now"}</a>` : "") + receiptLink(r);
  return `<article class="booking"><div class="booking-head"><span class="plate-mini">${esc(r.plate)}</span>${badge(r.status)}</div>
    <div class="booking-line"><span><b>${esc(r.start_date)}</b> to <b>${esc(r.end_date)}</b>, ${r.days} day${r.days === 1 ? "" : "s"}</span><span>Total <b>${peso(r.total_price)}</b></span>${r.paid_amount > 0 ? `<span>Paid <b>${peso(r.paid_amount)}</b></span>` : ""}</div>
    ${closed ? "" : `<ol class="steps" aria-label="Booking progress">${steps}</ol>`}
    <div class="booking-line">${esc(bookingNote(r))}</div>${actions ? `<div class="booking-actions">${actions}</div>` : ""}</article>`;
};
async function loadMyRentals() {
  const {items, total} = await apiList(`/api/rentals?limit=${myRentalPager.size}&offset=${myRentalPager.offset}`);
  $("#rental-list").innerHTML = items.length ? items.map(bookingCard).join("") : '<p class="empty">You have no bookings yet. Pick a vehicle in the Available vehicles tab.</p>';
  myRentalPager.set(total);
  $("#count-bookings").textContent = items.filter(r => canPay(r)).length || "";
  $$("[data-cancel]").forEach(b => b.onclick = () => changeRental(b.dataset.cancel, "cancelled", loadMyRentals));
}

// ---------- payments (owner list, demo GCash checkout, receipt) ----------
let paymentPager = null;
async function loadPayments() {
  const status = $("#pay-filter").value;
  const [{items, total}, sum] = await Promise.all([
    apiList(`/api/payments?limit=${paymentPager.size}&offset=${paymentPager.offset}` + (status ? `&status=${status}` : "")), api("/api/payments/summary")]);
  $("#pay-stats").innerHTML = [[peso(sum.collected), "collected"], [peso(sum.gcash), "by GCash (demo)"], [peso(sum.cash), "in cash"], [peso(sum.refunded), "refunded"]]
    .map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
  table($("#payment-table"), items, [
    {label: "Date", get: p => (p.paid_at || p.created_at).slice(0, 10)}, {label: "Reference", get: p => p.reference || "—"},
    {label: "Customer", get: p => p.customer_name}, {label: "Vehicle", get: p => p.plate},
    {label: "Method", get: p => p.method === "gcash" ? "GCash (demo)" : "Cash"}, {label: "Amount", get: p => peso(p.amount)},
    {label: "Status", html: p => badge(p.status)},
  ], p => p.status === "failed" ? "" : `<a class="button small ghost" href="/receipt/${p.id}">Receipt</a>`);
  paymentPager.set(total);
}
function loadPay() {
  const box = $("#checkout"), rentalId = box.dataset.rental;
  const balance = Number(box.dataset.balance), down = Number(box.dataset.down) || 0;
  let payment = null, timer = null, amount = 0, stopCount = null;
  const show = step => ["amount", "qr", "mobile", "otp", "done"].forEach(n => { $("#step-" + n).hidden = n !== step; });
  const stop = () => { clearInterval(timer); timer = null; if (stopCount) { stopCount(); stopCount = null; } };
  const chosenAmount = () => {
    const mode = $('input[name="amount_mode"]:checked').value;
    const value = mode === "down" ? down : mode === "full" ? balance : Number($("#custom-amount").value);
    if (!(value > 0)) throw new Error("Enter the amount you want to pay.");
    if (value > balance + 0.005) throw new Error(`The balance is only ${peso(balance)}.`);
    return Math.round(value * 100) / 100;  // the server checks the amount again
  };
  $("#custom-amount").addEventListener("focus", () => { $('input[name="amount_mode"][value="custom"]').checked = true; });
  const finish = done => {
    stop();
    const left = Math.round((balance - done.amount) * 100) / 100;
    $("#done-ref").textContent = done.reference; $("#done-amount").textContent = peso(done.amount);
    $("#done-left").textContent = left > 0.005 ? `You still owe ${peso(left)}. You can pay the rest any time from My bookings.` : "This booking is fully paid. Thank you!";
    $("#done-receipt").href = `/receipt/${done.id}`;
    say(box, ""); show("done"); toast("Payment received.");
  };

  // way 1: scan a QR with the phone, then this page notices the payment by itself
  $("#way-qr").addEventListener("click", async () => {
    try {
      amount = chosenAmount();
      payment = await api(`/api/rentals/${rentalId}/payments`, {method: "POST", body: {method: "gcash", channel: "qr", amount}});
      $("#qr-amount").textContent = peso(payment.amount);
      $("#qr-img").src = `/api/payments/${payment.id}/qr.svg?t=${Date.now()}`;
      $("#qr-open").href = payment.qr_url;
      say(box, ""); show("qr"); stop();
      stopCount = countdown($("#qr-countdown"), payment.expires_at, () => { stop(); say(box, "The QR code ran out of time. Choose an amount and try again."); show("amount"); });
      timer = setInterval(async () => {
        try {
          const now = await api(`/api/payments/${payment.id}`);
          if (now.status === "paid") finish(now);
          else if (now.status === "failed") { stop(); say(box, "The payment did not go through. It was declined or the QR code expired. You can try again."); show("amount"); }
        } catch (e) { /* keep waiting */ }
      }, 2000);
    } catch (e) { say(box, e.message); }
  });
  $("#qr-cancel").onclick = () => { stop(); say(box, ""); show("amount"); };

  // way 2: mobile number and a code
  $("#way-number").addEventListener("click", () => { try { amount = chosenAmount(); say(box, ""); show("mobile"); } catch (e) { say(box, e.message); } });
  $("#mobile-back").onclick = () => { say(box, ""); show("amount"); };
  $("#mobile-form").addEventListener("submit", async ev => {
    ev.preventDefault();
    try {
      payment = await api(`/api/rentals/${rentalId}/payments`, {method: "POST", body: {method: "gcash", channel: "number", mobile: ev.target.elements.mobile.value, amount}});
      $("#otp-target").textContent = payment.mobile_masked; $("#demo-code").textContent = payment.demo_otp;
      say(box, ""); show("otp"); $("#otp-form").elements.otp.focus();
    } catch (e) { say(box, e.message); }
  });
  $("#otp-form").addEventListener("submit", async ev => {
    ev.preventDefault();
    try { finish(await api(`/api/payments/${payment.id}/confirm`, {method: "POST", body: {otp: ev.target.elements.otp.value}})); }
    catch (e) {
      say(box, e.message);
      if (/declined|Too many|already|balance changed/.test(e.message)) { ev.target.reset(); show("amount"); }  // that attempt is over: start again
    }
  });
  $("#change-number").onclick = () => { say(box, ""); show("mobile"); };
}

// mm:ss until a QR code ends. Calls onEnd once at zero. Returns a stop function.
function countdown(el, expiresAt, onEnd) {
  if (!el || !expiresAt) return () => {};
  const end = new Date(expiresAt).getTime();
  let timer = null, ended = false;
  const tick = () => {
    const left = Math.max(0, Math.round((end - Date.now()) / 1000));
    el.textContent = `${String(Math.floor(left / 60)).padStart(2, "0")}:${String(left % 60).padStart(2, "0")}`;
    el.classList.toggle("urgent", left <= 60);
    if (left === 0 && !ended) { ended = true; clearInterval(timer); if (onEnd) setTimeout(onEnd, 0); }
  };
  tick(); timer = setInterval(tick, 1000);
  return () => clearInterval(timer);
}

// practice GCash screen that a QR opens on the phone: review, then PIN, then a success screen
function loadGcash() {
  const box = $("#gcash"), form = $("#gcash-form");
  if (!form) return;
  const money = n => peso(n);
  const dead = why => {
    stopCount();
    ["#wallet-review", "#gcash-form-box"].forEach(sel => { const el = $(sel); if (el) el.hidden = true; });
    $("#gcash-dead-why").textContent = why; $("#gcash-dead").hidden = false; say(box, "");
  };
  const stopCount = countdown($("#wallet-countdown"), box.dataset.expires, () => dead("The code ran out of time. Go back and ask for a new QR code."));
  $("#wallet-continue").onclick = () => { $("#wallet-review").hidden = true; $("#gcash-form-box").hidden = false; form.elements.pin.focus(); };
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    try {
      const done = await api(box.dataset.approve, {method: "POST", body: {pin: form.elements.pin.value}});
      stopCount(); say(box, "");
      $("#wallet-ref").textContent = done.reference;
      if (done.wallet) $("#wallet-after").textContent = money(done.wallet.after);
      $("#gcash-form-box").hidden = true; $("#gcash-done").hidden = false;
    } catch (e) {
      form.elements.pin.value = "";
      // 410, a declined PIN or an old code: this code cannot be used again, so say so plainly
      if (/no longer valid|expired|declined|already/.test(e.message)) dead(e.message); else say(box, e.message);
    }
  });
}

// ---------- users (owner) ----------
let userPager = null;
async function loadUsers() {
  const roleFilter = $("#role-filter").value;
  const {items, total} = await apiList(`/api/users?limit=${userPager.size}&offset=${userPager.offset}` + (roleFilter ? `&role=${roleFilter}` : ""));
  table($("#user-table"), items, [
    {label: "Name", get: u => u.full_name}, {label: "Username", get: u => u.username}, {label: "Role", get: u => u.role},
  ], u => `<button class="small ghost" data-del="${u.id}">Delete</button>`);
  userPager.set(total);
  $$("#user-table [data-del]").forEach(b => b.onclick = async () => {
    if (!confirm("Delete this account? Their past logs stay, but they can no longer log in.")) return;
    try { await api(`/api/users/${b.dataset.del}`, {method: "DELETE"}); await loadUsers(); }
    catch (e) { say($("#user-msg").parentElement, e.message); }
  });
}

// ---------- vehicle page opened by the QR code ----------
let expensePager = null, expenseCategory = "";
async function loadExpenses() {
  const id = $("#sheet").dataset.vehicleId;
  try {
    say($("#expense-card"), "");
    const r = await api(`/api/vehicles/${id}/expenses?limit=${expensePager.size}&offset=${expensePager.offset}` + (expenseCategory ? `&category=${encodeURIComponent(expenseCategory)}` : ""));
    const all = r.by_category.reduce((s, c) => s + c.total, 0), entries = r.by_category.reduce((s, c) => s + c.entries, 0);
    const chip = (name, label, amount) => `<button type="button" class="chip" data-cat="${esc(name)}" aria-pressed="${expenseCategory === name}">${esc(label)} <b>${peso(amount)}</b></button>`;
    $("#expense-chips").innerHTML = chip("", `All (${entries})`, all) + r.by_category.map(c => chip(c.category, `${c.category} (${c.entries})`, c.total)).join("");
    $$("#expense-chips [data-cat]").forEach(b => b.onclick = () => { expenseCategory = b.dataset.cat; expensePager.reset(); loadExpenses(); });
    table($("#expense-table"), r.items, [
      {label: "Date", get: e => e.date}, {label: "Category", get: e => e.category},
      {label: "Details", wrap: true, html: e => esc(e.description)}, {label: "Amount", get: e => peso(e.amount)},
    ]);
    $("#expense-table").classList.add("ledger");
    expensePager.set(r.total);
    $("#expense-total").innerHTML = r.total ? `${esc(expenseCategory || "All categories")}: <b>${peso(r.amount)}</b> in ${r.total} entr${r.total === 1 ? "y" : "ies"}` : "";
  } catch (e) { say($("#expense-card"), e.message); }
}
async function loadSheet() {
  const sheet = $("#sheet"), id = sheet.dataset.vehicleId;
  const refresh = async () => { if (sheet.dataset.expenses === "1") { expensePager.reset(); await loadExpenses(); } };
  if (sheet.dataset.expenses === "1") {
    expensePager = pager($("#expense-pager"), 10, loadExpenses);
    await loadExpenses();
  }
  if ($("#fuel-form")) {
    const f = $("#fuel-form"); setToday(f, "log_date");
    wireForm(f, {onSaved: async () => { await refresh(); setToday(f, "log_date"); }, toBody: b => ({...b, vehicle_id: id, full_tank: b.full_tank === "true"})});
  }
  if ($("#record-form")) {
    const f = $("#record-form"); setToday(f, "service_date");
    const tasks = await api(`/api/maintenance/tasks?vehicle_id=${id}`);
    $("#task-select").innerHTML = '<option value="">None</option>' + tasks.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("");
    wireForm(f, {onSaved: async () => { await refresh(); setToday(f, "service_date"); },
                 toBody: b => ({...Object.fromEntries(Object.entries(b).filter(([, v]) => v !== "")), vehicle_id: id})});
  }
  if ($("#book-form")) {
    const f = $("#book-form");
    wireQuote(f, $("#quote-box"));
    wireForm(f, {onSaved: async () => { $("#quote-box").textContent = ""; }});
  }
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
    ].map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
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

// ---------- boot ----------
(async function () {
  initShell();
  initTabs();
  loadBadges();
  try {
    if (page === "dashboard") await loadDashboard();
    if (page === "vehicles") {
      vehiclePager = pager($("#vehicle-pager"), 10, loadVehicles);
      $("#vehicle-search").addEventListener("input", debounce(() => { vehiclePager.reset(); loadVehicles(); }));
      if (role === "owner") {
        const form = $("#vehicle-form");
        $("#plate-input").addEventListener("input", ev => { ev.target.value = formatPlate(ev.target.value); });
        const drivers = (await apiList("/api/users?role=driver&limit=500")).items;
        $("#driver-select").innerHTML = '<option value="">No driver yet</option>' + drivers.map(d => `<option value="${d.id}">${esc(d.full_name)} (${esc(d.username)})</option>`).join("");
        wireForm(form, {afterEdit: () => showTab("add"), toBody: b => ({...b, driver_id: b.driver_id || null}),
          onSaved: async () => { showTab("list"); vehicleMsg("Vehicle saved.", "ok"); await Promise.all([loadVehicles(), refreshRateCount()]); }});
        $("#cancel-edit").addEventListener("click", () => showTab("list"));
        $("#rates-form").addEventListener("submit", async ev => {
          ev.preventDefault();
          const card = $("#rates-card"), body = {};
          say(card, "");
          for (const kind of ["jeepney", "van"]) if (ev.target.elements[kind].value) body[kind] = ev.target.elements[kind].value;
          try {
            const r = await api("/api/vehicles/rates", {method: "POST", body});
            say(card, `Updated ${r.updated} vehicle${r.updated === 1 ? "" : "s"}.`, "ok");
            ev.target.reset(); await Promise.all([loadVehicles(), refreshRateCount()]);
          } catch (e) { say(card, e.message); }
        });
        refreshRateCount();
      }
      await loadVehicles();
    }
    if (page === "fuel") {
      fuelPager = pager($("#fuel-pager"), 10, loadFuel);
      wireForm($("#fuel-form"), {afterEdit: () => showTab("add"), toBody: b => ({...b, vehicle_id: fuelVehicle, full_tank: b.full_tank === "true"}),
        onSaved: async () => { showTab("logs"); await loadFuel(); }});
      $("#cancel-edit").addEventListener("click", () => showTab("logs"));
      setToday($("#fuel-form"), "log_date");
      $("#route-form").addEventListener("submit", async ev => {
        ev.preventDefault();
        const card = ev.target.parentElement, q = new URLSearchParams(new FormData(ev.target));
        try { const r = await api("/api/route-distance?" + q); say(card, `Road distance: ${r.distance_km} km`, "ok"); }
        catch (e) { say(card, e.message); }
      });
      await loadFuel();
    }
    if (page === "maintenance") await setupMaintenance();
    if (page === "rentals") {
      const form = $("#walkin-form");
      rentalPager = pager($("#rental-pager"), 10, loadRentals);
      // list every vehicle: the ones with no rental rate yet are shown greyed out so the owner can see why
      const vehicles = await api("/api/vehicles");
      const rentable = vehicles.filter(v => v.daily_rate > 0);
      $("#rental-vehicle").innerHTML = vehicles.map(v => v.daily_rate > 0
        ? `<option value="${v.id}">${esc(v.plate)}, ${esc(peso(v.daily_rate))} per day</option>`
        : `<option value="${v.id}" disabled>${esc(v.plate)} (no rental rate yet)</option>`).join("");
      if (rentable.length) $("#rental-vehicle").value = rentable[0].id;
      $("#no-rentable").hidden = rentable.length > 0;
      if (!rentable.length) $("button[type=submit]", form).disabled = true;
      wireQuote(form, $("#quote-box")); setToday(form, "start_date", "end_date");
      wireForm(form, {onSaved: async () => {
        $("#quote-box").textContent = ""; setToday(form, "start_date", "end_date");
        if (rentable.length) $("#rental-vehicle").value = rentable[0].id;
        showTab("bookings"); await loadRentals();
      }});
      $("#status-filter").onchange = () => { rentalPager.reset(); loadRentals(); };
      await loadRentals();
    }
    if (page === "rent") {
      rentablePager = pager($("#rentable-pager"), 10, loadRentable);
      myRentalPager = pager($("#rental-pager"), 10, loadMyRentals);
      $("#rentable-search").addEventListener("input", debounce(() => { rentablePager.reset(); loadRentable(); }));
      wireQuote($("#book-form"), $("#quote-box"));
      wireForm($("#book-form"), {onSaved: async () => {
        $("#book-card").hidden = true; $("#quote-box").textContent = "";
        showTab("bookings"); say($("#rental-msg").parentElement, "Request sent. You can pay now: the money is held until the owner answers.", "ok");
        await loadMyRentals();
      }});
      $("#book-cancel").onclick = () => { $("#book-card").hidden = true; };
      await Promise.all([loadRentable(), loadMyRentals()]);
    }
    if (page === "payments") {
      paymentPager = pager($("#payment-pager"), 10, loadPayments);
      $("#pay-filter").onchange = () => { paymentPager.reset(); loadPayments(); };
      await loadPayments();
    }
    if (page === "pay") loadPay();
    if (page === "gcash") loadGcash();
    if (page === "receipt") $("#print-receipt")?.addEventListener("click", () => window.print());
    if (page === "users") {
      userPager = pager($("#user-pager"), 10, loadUsers);
      wireForm($("#user-form"), {onSaved: async () => { showTab("accounts"); say($("#user-msg").parentElement, "Account created.", "ok"); await loadUsers(); }});
      $("#role-filter").onchange = () => { userPager.reset(); loadUsers(); };
      await loadUsers();
    }
    if (page === "sheet") await loadSheet();
    if (page === "labels") $("#print-labels")?.addEventListener("click", () => window.print());
    if (page === "reports") { $("#month-input").addEventListener("change", loadReport); await loadReport(); }
    if (page === "pipeline") await loadPipeline();
  } catch (e) { const box = $(".msg"); if (box) say(document, e.message); else console.error(e); }
})();
