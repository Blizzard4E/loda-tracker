/* Loda Tracker UI. Plain JS, talks to Python through window.pywebview.api */
"use strict";

const $app = document.getElementById("app");
const $overlay = document.getElementById("overlay");
let api = null;

const HERE = window.LODA_PHONE ? "phone" : "PC";  // android/ shows these screens too
const S = {
  route: "orders",
  view: null,          // data from get_view()
  filter: { stage: "all", tag: "", search: "", sort: "updated" },
  check: { running: false, lines: [], ok: null },
  checkShown: false,
  phone: { open: false, opening: false },
  errors: [],
  errorSel: null,
  errorDetail: null,
  setup: { step: 1, status: null, progress: null, accepted: false, phoneOpened: false, firstCheck: null },
};

const STEP_NAMES = [
  "Chinese warehouse receipt", "QC inspection and storage", "Sent to overseas warehouse",
  "Declare at customs", "Customs release", "Expected to arrive in Cambodia",
  "Arrived at the terminal", "Load and send to", "Overseas warehouse receipt",
  "Self pickup", "Customer has receipt",
];
const STAGE_ORDER = ["china", "transit", "arrived", "ready", "picked", "missing", "unchecked"];
const GROUPS = { moving: ["china", "transit"], waiting: ["arrived", "ready"] };
const TAG_PALETTE = [
  "#e5484d", "#f76b15", "#ffb224", "#e2c044", "#a3c94a", "#4cc38a", "#12a594", "#05a2c2",
  "#3e9ff0", "#3e63dd", "#6e56cf", "#8e4ec6", "#ab4aba", "#d6409f", "#e93d82", "#ff7f7f",
  "#c2864a", "#978365", "#6b8e23", "#d4a017", "#7fa7ff", "#8b8d98",
];
// tags are {id, name, color, used}; orders and the filter hold IDs
const tagOf = (id) => S.view.tags.find((t) => t.id === id) || { id, name: "", color: "#8b8d98" };
const usedTags = () => S.view.tags.filter((t) => t.used);
function nameColor(t) {  // a name being typed: its tag's colour, or the one it will get
  const known = S.view.tags.find((x) => x.name === t);
  if (known) return known.color;
  let n = 0;
  for (const ch of t.toLowerCase()) n = (n * 31 + ch.codePointAt(0)) >>> 0;
  return TAG_PALETTE[n % TAG_PALETTE.length];
}
/* a tag's own colour behind white text, darkened only as far as the text needs (contrast 4.5) */
function solidColor(color) {
  const part = (i) => parseInt(color.slice(i, i + 2), 16);
  const rgb = [part(1), part(3), part(5)];
  const light = (k) => rgb.map((v) => { const x = (v * k) / 100 / 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; })
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  let k = 100;
  while (1.05 / (light(k) + 0.05) < 4.5) k -= 1;
  return `rgb(${rgb.map((v) => Math.round((v * k) / 100)).join(" ")})`;
}
function tagChip(id, extra = "") {
  const t = tagOf(id);
  return `<span class="tag" style="--tc:${solidColor(t.color)}" ${extra}>${esc(t.name)}</span>`;
}

/* ---------- helpers ---------- */
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const h = (strings, ...vals) => strings.reduce((a, s, i) => a + s + (i < vals.length ? vals[i] : ""), "");

function parseTime(t) {
  if (!t) return null;
  const d = new Date(t.replace(" ", "T"));
  return isNaN(d) ? null : d;
}
function ago(t) {
  const d = parseTime(t);
  if (!d) return "";
  const s = (Date.now() - d) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const days = Math.floor(s / 86400);
  return days === 1 ? "yesterday" : `${days} days ago`;
}
function fmt(t, withTime = true) {
  const d = parseTime(t);
  if (!d) return "";
  const date = d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return withTime ? `${date}, ${d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}` : date;
}
function stageLabel(st) { return (S.view && S.view.stages[st]) || st; }

/* ---------- boot ---------- */
function applyTheme(t) { document.documentElement.dataset.theme = t === "light" ? "light" : "dark"; }
window.addEventListener("pywebviewready", async () => {
  api = window.pywebview.api;
  const b = await api.boot();
  S.platform = b.platform;
  applyTheme(b.theme);
  if (!b.setup_done) {
    S.route = "setup";
    await refreshSetupStatus();
  } else {
    await loadView();
    restoreCheck();
    S.phone = await api.phone_state();
    if (S.phone.open) watchPhone();
  }
  render();
});

async function loadView() {
  S.view = await api.get_view();
  S.filter = Object.assign({ stage: "all", tag: "", search: "", sort: "updated" }, S.view.settings.filter || {});
  S.errors = await api.list_errors();
}

async function restoreCheck() {
  const c = await api.check_progress();
  if (c.running) { S.check = c; S.checkShown = true; pollCheck(); }
}

/* ---------- top-level render ---------- */
const CHROME = new URLSearchParams(location.search).get("chrome") || "";
document.documentElement.dataset.chrome = CHROME;

/* window buttons: Windows draws its own; the Mac keeps its native traffic lights in our top bar */
function winControls() {
  if (CHROME !== "win") return "";
  return `<div class="winctl">
    <button data-win="min" title="Minimise"><svg width="10" height="10"><path d="M0 5h10" stroke="currentColor"/></svg></button>
    <button data-win="max" title="Maximise"><svg width="10" height="10"><rect x=".5" y=".5" width="9" height="9" fill="none" stroke="currentColor"/></svg></button>
    <button data-win="close" class="x" title="Close"><svg width="10" height="10"><path d="M0 0l10 10M10 0L0 10" stroke="currentColor"/></svg></button>
  </div>`;
}
function bindWinControls() {
  $app.querySelectorAll("[data-win]").forEach((b) => (b.onclick = () => {
    const a = b.dataset.win;
    if (a === "min") api.win_minimize();
    else if (a === "max") api.win_toggle_max();
    else api.win_close();
  }));
  $app.querySelectorAll(".pywebview-drag-region").forEach((el) => (el.ondblclick = (e) => {
    if (CHROME === "win" && e.target === el) api.win_toggle_max();
  }));
}
// Windows: borderless windows have no edges to drag, so add our own resize handles
if (CHROME === "win") {
  for (const ax of ["x", "y", "xy"]) {
    const g = document.createElement("div");
    g.className = "resize-" + ax;
    g.onmousedown = (ev) => {
      ev.preventDefault();
      const sx = ev.screenX, sy = ev.screenY, w = window.outerWidth, h = window.outerHeight;
      let busy = false, want = null;
      const send = async () => {
        if (busy || !want) return;
        busy = true; const s = want; want = null;
        await api.win_resize(s[0], s[1]); busy = false; send();
      };
      const move = (e) => {
        want = [ax.includes("x") ? w + e.screenX - sx : w, ax.includes("y") ? h + e.screenY - sy : h];
        send();
      };
      const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
      window.addEventListener("mousemove", move);
      window.addEventListener("mouseup", up);
    };
    document.body.appendChild(g);
  }
}

/* cloud in the top bar: is the online backup up to date? Nothing is shown when Neon isn't connected. */
function syncIcon() {
  const n = S.view.connectors.neon;
  if (!n.connected) return "";
  const [cls, text, mark] = n.error ? ["bad", "Your online backup isn't up to date. Click to see why.", "M12 11v3M12 17h.01"]
    : n.busy || n.pending ? ["", "Saving your latest changes online", "M12 17v-5M9.5 14l2.5-2.5 2.5 2.5"]
    : ["", `Synced online ${n.backed_up_at ? ago(n.backed_up_at) : ""}`, "M9.5 14l2 2 3.5-4"];
  return h`<button class="sync ${cls}" data-route="connectors" aria-label="${esc(text)}" title="${esc(text)}">
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 19a5 5 0 0 1-.6-9.96A6 6 0 0 1 18 10.5a4.3 4.3 0 0 1-.5 8.5z"/><path d="${mark}"/></svg></button>`;
}

function render() {
  if (S.route === "setup") return renderSetup();
  const v = S.view;
  const errCount = S.errors.filter((e) => e.kind === "failed" && !e.seen).length;
  const last = v.last_run;
  const lastTxt = v.checked_at
    ? h`<b>Checked ${esc(ago(v.checked_at))}</b><br>${esc(fmt(v.checked_at))}`
    : `<b>Not checked yet</b>`;
  const lastDot = last ? (last.ok ? "var(--st-ready)" : "var(--danger)") : "var(--faint)";
  $app.innerHTML = h`
    <header class="topbar pywebview-drag-region">
      <div class="brand pywebview-drag-region"><span class="brand-mark"></span>Loda Tracker</div>
      <nav class="nav">
        <button data-route="orders" class="${S.route === "orders" ? "on" : ""}">Orders</button>
        <button data-route="errors" class="${S.route === "errors" ? "on" : ""}">Errors${errCount ? `<span class="count">${errCount}</span>` : ""}</button>
        <button data-route="connectors" class="${S.route === "connectors" ? "on" : ""}">Connectors<span class="alert-dot" id="connDot" role="img" aria-label="Backup not up to date" title="Your online backup isn't up to date" ${S.view.connectors.neon.error ? "" : "hidden"}></span></button>
        <button data-route="settings" class="${S.route === "settings" ? "on" : ""}">Settings</button>
      </nav>
      <div class="spacer pywebview-drag-region"></div>
      <span id="sync">${syncIcon()}</span>
      <div class="last-check"><span class="dot" style="background:${lastDot}"></span>${lastTxt}</div>
      ${nextCheckBox()}
      <button class="btn" id="addOrder">Add order</button>
      <button class="btn primary" id="checkNow" ${S.check.running ? "disabled" : ""}>${S.check.running ? "Checking…" : "Check now"}</button>
      ${winControls()}
    </header>
    <main>
      ${(S.phone || {}).runaway && !S.check.running ? h`<div class="runaway"><div class="txt">
        <b>The phone is running in the background, but no check is.</b>
        <div class="muted" style="font-size:12.5px">It was probably left behind when the app closed during a check. It uses memory and blocks the next check.</div></div>
        <button class="btn primary" id="forceClose">Force close the phone</button></div>` : ""}
      ${renderLoda()}
      ${S.checkShown ? renderCheckbar() : ""}
      ${S.route === "orders" ? renderOrders() : S.route === "errors" ? renderErrors() : S.route === "connectors" ? renderConnectors() : renderSettings()}
    </main>`;
  bindCommon();
  bindWinControls();
  bindPhoneControls();
  if (S.route === "orders") bindOrders();
  if (S.route === "errors") bindErrors();
  if (S.route === "connectors") bindConnectors();
  if (S.route === "settings") bindSettings();
}

function bindRoutes(root) {
  root.querySelectorAll("[data-route]").forEach((b) => (b.onclick = async () => {
    S.route = b.dataset.route;
    if (S.route === "errors") {
      S.errors = await api.list_errors();
      render();
      await api.mark_errors_seen();
      S.errors = S.errors.map((e) => Object.assign({}, e, { seen: true }));
      return;
    }
    render();
  }));
}

function bindCommon() {
  const fc = document.getElementById("forceClose");
  if (fc) fc.onclick = async () => {
    fc.disabled = true; fc.textContent = "Closing…";
    const r = await api.force_close_phone();
    if (r.error) alert(r.error);
    S.phone = await api.phone_state(); render();
  };
  bindRoutes($app);
  const ao = document.getElementById("addOrder");
  if (ao) ao.onclick = () => { if (S.route !== "orders") { S.route = "orders"; render(); } openEditor(null); };
  const lu = document.getElementById("lodaUpdate");
  if (lu) lu.onclick = openLodaUpdate;
  const ln = document.getElementById("lodaNotNow");
  if (ln) ln.onclick = async () => { S.view.loda = await api.loda_not_now(); render(); };
  const cn = document.getElementById("checkNow");
  if (cn) cn.onclick = () => startCheck(false);
  const cl = document.getElementById("closeCheck");
  if (cl) cl.onclick = () => { S.checkShown = false; render(); };
  const lg = document.getElementById("checkLog");
  if (lg) lg.scrollTop = lg.scrollHeight;
}

/* ---------- the Loda app: installing and updating it ---------- */
const storeSteps = (press) => h`<ol><li>Sign in with a Google account if the phone asks.</li>
  <li>If Loda's page isn't open, search for <b>Loda</b>.</li>
  <li>Press <b>${press}</b> and wait until it's done.</li></ol>`;

/* Pick a file and install it. show(job) gets each new step; returns {ok}, {cancelled} or {error} */
async function installLodaFile(show) {
  const r = await api.choose_loda_file();
  if (r.error || r.cancelled) return r;
  for (let last = null; ;) {
    const { job } = await api.loda_state();
    if (!job.running) return job.error ? { error: job.error } : { ok: true };
    if (job.text !== last) show(job);
    last = job.text;
    await new Promise((done) => setTimeout(done, 800));
  }
}

function renderLoda() {
  const l = S.view.loda;
  if (!l.update || (l.hidden && !l.required)) return "";
  const busy = S.check.running ? "disabled" : "";
  if (l.required) return h`<div class="runaway"><div class="txt"><b>Loda needs an update.</b>
      <div class="muted" style="font-size:12.5px">The last check failed, and the phone has Loda ${esc(l.installed)} while ${esc(l.newest)} is out. Update it, then check again.</div></div>
    <button class="btn primary" id="lodaUpdate" ${busy}>Update Loda</button></div>`;
  return h`<div class="runaway quiet"><div class="txt">Loda ${esc(l.newest)} is available. <span class="muted">Checks still work with ${esc(l.installed)}.</span></div>
    <button class="btn ghost small" id="lodaNotNow">Not now</button><button class="btn small" id="lodaUpdate" ${busy}>Update</button></div>`;
}

function openLodaUpdate() {
  const l = S.view.loda;
  const d = openDialog(`Update Loda to ${l.newest}`, h`
    <p>The phone has ${esc(l.installed)}. Your Loda login and orders are kept.</p>
    <button type="button" class="choice" id="byStore"><b>Use the Play Store</b><span>Opens the phone on Loda's page. You press Update there.</span></button>
    <button type="button" class="choice" id="byFile"><b>Choose a newer APK file</b><span>Use the file from your own phone or from Loda, never from an APK site.</span></button>`);
  const file = document.getElementById("byFile");
  file.onclick = async () => {
    let stopped = false;
    const r = await d.run(file, "Checking the file", async () => {
      const done = await installLodaFile((job) => (file.querySelector("b").textContent = job.text));
      stopped = !!done.cancelled;
      if (!done.ok) return done;
      const now = await api.loda_state();
      return now.update ? { error: `The phone now has Loda ${now.installed}, but ${now.newest} is out. Choose a newer file.` } : done;
    });
    if (stopped) return openLodaUpdate();
    if (r && !r.error) lodaDone();
  };
  document.getElementById("byStore").onclick = async () => {
    const r = await api.open_phone("store");
    if (r.error) { document.getElementById("formErr").textContent = r.error; return; }
    lodaStoreDialog();
  };
}

async function lodaDone() { closeOverlay(); await loadView(); render(); }

function lodaStoreDialog() {
  const d = openDialog("Update Loda in the Play Store", h`<p>The phone opens in its own window. It can take a minute to appear. In it:</p>
    ${storeSteps("Update")}<div class="note" id="lodaNow" role="status">Waiting for the update</div>`,
    `<button class="btn primary" id="go">Close the phone</button>`);
  document.getElementById("cancel").textContent = "Hide";
  document.getElementById("go").onclick = async () => {
    await d.run(document.getElementById("go"), "Closing", async () => { await api.close_phone(); return { ok: true }; });
    S.phone = { open: false, opening: false };
    lodaDone();
  };
  watchPhone();
  (async function look() {
    if (!d.form.isConnected) return;
    const now = await api.loda_state(), box = document.getElementById("lodaNow");
    if (!box) return;
    if (!now.update) box.textContent = `Loda ${now.installed} is installed. You can close the phone.`;
    else if ((S.phone || {}).error) box.textContent = "Couldn't open the phone: " + S.phone.error;
    setTimeout(look, 3000);
  })();
}

/* ---------- schedule: countdown and watching for scheduled checks ---------- */
function fmtClock(hm) {
  const [hh, mm] = hm.split(":").map(Number);
  return new Date(2000, 0, 1, hh, mm).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}
function pad2(n) { return String(n).padStart(2, "0"); }
function countdownText() {
  const sc = S.view && S.view.schedule;
  if (!sc || !sc.next_at) return null;
  let s = Math.max(0, Math.floor((new Date(sc.next_at) - Date.now()) / 1000));
  const h = Math.floor(s / 3600); s -= h * 3600;
  const m = Math.floor(s / 60); s -= m * 60;
  return `${pad2(h)}:${pad2(m)}:${pad2(s)}`;
}
function nextCheckBox() {
  const sc = S.view && S.view.schedule;
  if (!sc || !sc.times.length) {
    return h`<button class="next-check off" data-route="settings" title="Set check times in Settings">
      <span class="lbl">Auto check</span><span class="val">Off</span></button>`;
  }
  if (S.check.running) {
    return h`<div class="next-check"><span class="lbl">Next check</span><span class="val">Checking now</span></div>`;
  }
  const at = new Date(sc.next_at);
  return h`<div class="next-check" title="Next check at ${esc(at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }))}">
    <span class="lbl">Next check in</span><span class="val mono" id="countdown">${countdownText()}</span></div>`;
}
let _lastTick = 0;
setInterval(async () => {
  if (!S.view || S.route === "setup") return;
  const el = document.getElementById("countdown");
  const txt = countdownText();
  if (el && txt) el.textContent = txt;
  // when the countdown runs out (or every 20 s) ask the app whether a scheduled check has started
  const due = S.view.schedule && S.view.schedule.next_at && new Date(S.view.schedule.next_at) <= Date.now();
  if (Date.now() - _lastTick > (due ? 3000 : 20000)) {
    _lastTick = Date.now();
    const c = await api.check_progress();
    const ps = await api.phone_state();
    if (!!ps.runaway !== !!(S.phone || {}).runaway) { S.phone = ps; render(); }
    if (S.route !== "connectors") {  // that page keeps itself up to date
      const taken = S.view.connectors.neon.taken;
      S.view.connectors = await api.connectors_state();
      if (S.view.connectors.neon.taken !== taken) await showTaken();
      const dot = document.getElementById("connDot"), box = document.getElementById("sync");
      if (dot) dot.hidden = !S.view.connectors.neon.error;
      if (box) { box.innerHTML = syncIcon(); bindRoutes(box); }
    }
    if (c.running && !S.check.running) {
      S.check = c; S.checkShown = true; render(); pollCheck();
    } else if (due && !c.running) {
      S.view.schedule = await api.schedule_info(); render();
    }
  }
}, 1000);

/* another device's changes arrived: show them, unless something is being typed */
async function showTaken() {
  if ($overlay.innerHTML || S.check.running) { S.view.connectors.neon.taken = -1; return; }  // look again later
  const filter = S.filter;
  await loadView();
  S.filter = filter;
  render();
}
window.addEventListener("focus", () => { if (S.view && S.view.connectors.neon.connected) api.look_online(); });

/* ---------- running a check ---------- */
async function startCheck(test) {
  const r = await api.run_check(!!test);
  if (r.error) return alert(r.error);
  S.check = { running: true, lines: [], ok: null };
  S.checkShown = true;
  render();
  pollCheck();
}
function pollCheck() {
  const t = setInterval(async () => {
    const c = await api.check_progress();
    S.check = c;
    if (!c.running) {
      clearInterval(t);
      if (S.route === "setup") { S.setup.firstCheck = c; return renderSetup(); }
      await loadView();
    }
    if (S.route !== "setup") render(); else renderSetup();
  }, 1000);
}

function stepLine(lines) {
  const steps = lines.filter((l) => /STEP \d+:/.test(l));
  const last = steps[steps.length - 1] || "";
  const m = last.match(/STEP (\d+): (.*?)\s+\(expecting/);
  return m ? `Step ${m[1]} · ${m[2]}` : "Starting";
}

function renderCheckbar() {
  const c = S.check;
  const cls = c.running ? "" : c.ok ? "ok" : "fail";
  let head;
  if (c.running) {
    head = h`<span class="spinner"></span><span class="title">Checking Loda</span><span class="muted">${esc(stepLine(c.lines))}</span>`;
  } else if (c.ok) {
    const res = c.lines.filter((l) => /\[(NEW|CHANGED)\]/.test(l)).length;
    head = h`<span class="dot" style="background:var(--st-ready)"></span><span class="title">Check finished</span>
      <span class="muted">${res ? `${res} package${res > 1 ? "s" : ""} new or changed` : "No changes since the last check"}</span>`;
  } else {
    const reason = (c.lines.find((l) => l.startsWith("RUN FAILED")) || "").replace(/^RUN FAILED /, "");
    head = h`<span class="dot" style="background:var(--danger)"></span><span class="title">Check stopped</span>
      <span class="muted">${esc(reason || "see Errors for details")}</span>`;
  }
  return h`<div class="checkbar ${cls}">
    <div class="checkbar-head">${head}<span class="spacer"></span>
      ${!c.running && !c.ok ? `<button class="btn small" data-route="errors">View error</button>` : ""}
      ${!c.running ? `<button class="btn ghost small" id="closeCheck">Dismiss</button>` : ""}
    </div>
    <div class="checkbar-log" id="checkLog">${esc(c.lines.filter((l) => !/screenshot \d/.test(l)).slice(-60).join("\n"))}</div>
  </div>`;
}

/* ---------- orders ---------- */
function filtered() {
  const f = S.filter;
  const q = f.search.trim().toLowerCase();
  let items = S.view.items.filter((i) => {
    if (f.stage !== "all") {
      const allowed = GROUPS[f.stage] || [f.stage];
      if (!allowed.includes(i.stage)) return false;
    }
    if (f.tag && !i.tags.includes(f.tag)) return false;
    if (q && !(`${i.name} ${i.no} ${i.tags.map((t) => tagOf(t).name).join(" ")}`.toLowerCase().includes(q))) return false;
    return true;
  });
  const by = {
    updated: (a, b) => (b.changed_at || b.added || "").localeCompare(a.changed_at || a.added || ""),
    name: (a, b) => (a.name || "~" + a.no).localeCompare(b.name || "~" + b.no),
    progress: (a, b) => STAGE_ORDER.indexOf(a.stage) - STAGE_ORDER.indexOf(b.stage) || b.step - a.step,
    added: (a, b) => (b.added || "").localeCompare(a.added || ""),
  }[f.sort] || (() => 0);
  return items.sort(by);
}

function renderOrders() {
  const v = S.view, c = v.counts, f = S.filter;
  const total = v.items.length;
  const card = (key, label, num, sub, color) => h`
    <button class="stat ${f.stage === key ? "on" : ""}" data-stage="${key}">
      <div class="label">${color ? `<span class="dot" style="background:${color}"></span>` : ""}${label}</div>
      <div class="num">${num}</div><div class="sub">${sub}</div>
    </button>`;
  const segs = [["all", "All"], ["china", "In China"], ["transit", "On the way"], ["arrived", "Arrived"],
    ["ready", "Ready"], ["picked", "Picked up"]];
  if (c.missing) segs.push(["missing", "Not in Loda"]);
  if (c.unchecked) segs.push(["unchecked", "Not checked"]);
  const items = filtered();

  return h`
    <section class="stats">
      ${card("all", "Tracked", total, `${usedTags().length} tag${usedTags().length === 1 ? "" : "s"} in use`)}
      ${card("moving", "On the way", c.china + c.transit, `${c.china} still in China`, "var(--st-transit)")}
      ${card("waiting", "Arrived, not picked up", c.arrived + c.ready, `${c.ready} ready for pickup`, "var(--st-ready)")}
      ${card("picked", "Picked up", c.picked, "done", "var(--st-picked)")}
      ${card("missing", "Not in Loda", c.missing, c.missing ? "check the numbers" : "all found", c.missing ? "var(--st-missing)" : "")}
    </section>

    <section class="toolbar">
      <div class="seg">${segs.map(([k, l]) => `<button data-stage="${k}" class="${f.stage === k ? "on" : ""}">${l}</button>`).join("")}</div>
      <select class="input" id="tagFilter">
        <option value="">All tags</option>
        ${v.tags.filter((t) => t.used || t.id === f.tag).map((t) => `<option value="${esc(t.id)}" ${f.tag === t.id ? "selected" : ""}>${esc(t.name)}</option>`).join("")}
      </select>
      <select class="input" id="sortSel">
        ${[["updated", "Recently changed"], ["progress", "By progress"], ["name", "By name"], ["added", "Recently added"]]
          .map(([k, l]) => `<option value="${k}" ${f.sort === k ? "selected" : ""}>${l}</option>`).join("")}
      </select>
      <input class="input search" id="search" placeholder="Search name, number, tag" value="${esc(f.search)}">
      ${v.connectors.vercel.connected ? h`<button class="btn share-btn" id="share" aria-label="Share" title="Share">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/></svg></button>` : ""}
    </section>

    <section class="list">
      <div class="row head"><div>Order</div><div>Stage</div><div>Pickup and latest update</div><div style="text-align:right">Changed</div></div>
      ${items.length ? items.map(renderRow).join("") : emptyState(total)}
    </section>`;
}

function emptyState(total) {
  if (!total) return `<div class="empty"><b>No orders yet</b>Run a check to pull in your Loda packages, or add one by its tracking number.</div>`;
  return `<div class="empty"><b>Nothing matches this filter</b>Try another stage or tag.</div>`;
}

/* the five stages; the one to wait for, Ready, stays green */
function stepsBar(i) {
  const s = LodaPickup.stages(i);
  if (!s) return "";
  const names = LodaPickup.NAMES.map((name, n) => `<span class="${n === 3 ? "goal" : n === s.at - 1 ? "at" : ""}">${name}</span>`).join("");
  return `<div class="steps" aria-hidden="true">${LodaPickup.NAMES.map((_, n) => `<i class="${n < s.at ? "bg-" + i.stage : n === 3 ? "goal" : ""}"></i>`).join("")}</div>
    ${i.stage === "picked" ? "" : `<div class="step-names" aria-hidden="true">${names}</div>`}`;
}
function stagesLeft(i) {
  const s = LodaPickup.stages(i);
  return s && i.stage !== "picked" ? `<span class="left ${i.stage === "ready" ? "c-ready" : ""}">${s.left}</span>` : "";
}

function renderRow(i) {
  const latest = i.latest, soon = LodaPickup.expected(i);
  let ev;
  if (i.pickup_notice) {
    ev = h`<div class="what c-ready">Pickup at ${esc(i.pickup_notice.place)}</div>
      <div class="when">Loda pickup message · ${esc(fmt(i.pickup_notice.time))}</div>`;
  } else if (soon) {
    ev = h`<div class="what">Ready: ${esc(soon.line)}</div>
      <div class="when">${latest ? `${esc(latest.event)} · ${esc(fmt(latest.time))}` : ""}</div>`;
  } else if (latest) {
    ev = h`<div class="what">${esc(latest.event)}${latest.place ? ` <span class="faint">· ${esc(latest.place)}</span>` : ""}</div>
      <div class="when">${esc(fmt(latest.time))}${i.eta ? ` · ETA ${esc(fmt(i.eta, false))}` : ""}</div>`;
  } else if (i.stage === "missing") {
    ev = `<div class="what muted">Not found in your Loda packages</div><div class="when">Check the tracking number</div>`;
  } else {
    ev = `<div class="what muted">Waiting for the first check</div>`;
  }
  return h`<div class="row" data-no="${esc(i.no)}">
    <div style="min-width:0">
      <div class="name ${i.name ? "" : "unnamed"}">${esc(i.name || "Unnamed package")}</div>
      <div class="sub-no mono">${esc(i.no)}</div>
      ${i.tags.length ? `<div class="tags">${i.tags.map((t) => tagChip(t)).join("")}</div>` : ""}
    </div>
    <div>
      <span class="pill p-${i.stage}">${esc(stageLabel(i.stage))}</span> ${stagesLeft(i)}
      ${stepsBar(i)}
    </div>
    <div class="event">${ev}</div>
    <div class="updated">${esc(ago(i.changed_at || i.added))}</div>
  </div>`;
}

function saveFilter() { api.save_filter(S.filter); }

function bindOrders() {
  $app.querySelectorAll("[data-stage]").forEach((b) => (b.onclick = () => {
    S.filter.stage = b.dataset.stage; saveFilter(); render();
  }));
  document.getElementById("tagFilter").onchange = (e) => { S.filter.tag = e.target.value; saveFilter(); render(); };
  document.getElementById("sortSel").onchange = (e) => { S.filter.sort = e.target.value; saveFilter(); render(); };
  const share = document.getElementById("share");
  if (share) share.onclick = () => openShare();
  const s = document.getElementById("search");
  s.oninput = (e) => {
    S.filter.search = e.target.value;
    clearTimeout(s._t);
    s._t = setTimeout(() => {
      saveFilter();
      const pos = e.target.selectionStart;
      render();
      const n = document.getElementById("search");
      n.focus(); n.setSelectionRange(pos, pos);
    }, 180);
  };
  $app.querySelectorAll(".row[data-no]").forEach((r) => (r.onclick = () => openDrawer(r.dataset.no)));
}

/* ---------- order drawer ---------- */
function closeOverlay() { $overlay.innerHTML = ""; }

function openDrawer(no) {
  const i = S.view.items.find((x) => x.no === no);
  if (!i) return;
  const tl = i.timeline || [];
  const now = new Date();
  const real = tl.filter((e) => !e.event.startsWith("Expected") && parseTime(e.time) <= now);
  const current = real[real.length - 1];
  let rows = tl.map((e) => {
    const est = e.event.startsWith("Expected");
    const cls = est ? "estimate" : e === current && !i.pickup_notice ? "current" : "done";
    return h`<li class="${cls}"><div class="t-what">${esc(e.event)}${est ? " (estimate)" : ""}</div>
      <div class="t-when">${esc(fmt(e.time))}</div>${e.place ? `<div class="t-where">${esc(e.place)}</div>` : ""}</li>`;
  }).join("");
  if (i.pickup_notice) {
    rows += h`<li class="current pickup"><div class="t-what">Loda sent a pickup message</div>
      <div class="t-when">${esc(fmt(i.pickup_notice.time))}</div>
      <div class="t-where">${esc(i.pickup_notice.place)} · Box ${esc(i.pickup_notice.box)}</div></li>`;
  }
  const soon = LodaPickup.expected(i);
  if (tl.length || i.pickup_notice) {
    const start = (e) => e.toLowerCase().slice(0, 18);  // Loda can leave a step out, so go on from the last one it named
    const known = Math.max(tl.length ? 0 : -1, ...tl.map((e) => STEP_NAMES.findIndex((n) => start(n) === start(e.event))));
    const next = i.pickup_notice ? STEP_NAMES.indexOf("Self pickup") : known + 1;
    rows += STEP_NAMES.slice(next).map((n) => (n === "Self pickup" && !["ready", "picked"].includes(i.stage)
      ? h`<li class="estimate goal"><div class="t-what">Ready for pickup</div><div class="t-when">${soon ? `${esc(soon.line)}, when Loda sends its message` : "When Loda sends its message"}</div></li>` : "")
      + `<li class="estimate faint"><div class="t-what">${esc(n)}</div></li>`).join("");
  }

  $overlay.innerHTML = h`<div class="scrim" id="scrim"></div>
    <aside class="drawer">
      <div class="drawer-head">
        <h2>${esc(i.name || "Unnamed package")}</h2>
        <div class="mono faint selectable">${esc(i.no)}</div>
      </div>
      <div class="drawer-body">
        <dl class="meta">
          <dt>Stage</dt><dd><span class="pill p-${i.stage}">${esc(stageLabel(i.stage))}</span> ${stagesLeft(i)}</dd>
          ${soon ? h`<dt>Ready for pickup</dt><dd><b>${esc(soon.line)}</b></dd>` : ""}
          ${i.pickup_notice ? h`<dt>Pickup location</dt><dd><b>${esc(i.pickup_notice.place)}</b></dd>
            <dt>Pickup message</dt><dd>${esc(fmt(i.pickup_notice.time))}</dd>` : ""}
          ${i.state ? `<dt>Loda status</dt><dd>${esc(i.state)}</dd>` : ""}
          ${i.eta ? `<dt>In Cambodia</dt><dd>Around ${esc(fmt(i.eta, false))}</dd>` : ""}
          ${i.shipment ? `<dt>Shipment</dt><dd class="mono selectable">${esc(i.shipment)}</dd>` : ""}
          ${i.changed_at ? `<dt>Last change</dt><dd>${esc(fmt(i.changed_at))}</dd>` : ""}
        </dl>
        <div class="section-title">Details</div>
        ${editorFields(i)}
        <div class="section-title">Tracking</div>
        ${tl.length || i.pickup_notice ? `<ul class="timeline">${rows}</ul>` : `<p class="muted">No tracking yet${i.stage === "missing" ? ": this number wasn't in your Loda packages at the last check." : "."}</p>`}
      </div>
      <div class="drawer-foot">
        <button class="btn danger" id="del">Remove</button>
        <span class="spacer"></span>
        <span class="error-text" id="formErr"></span>
        <button class="btn" id="cancel">Close</button>
        <button class="btn primary" id="save">Save</button>
      </div>
    </aside>`;
  bindEditor(i);
  document.getElementById("scrim").onclick = closeOverlay;
  document.getElementById("cancel").onclick = closeOverlay;
  document.getElementById("del").onclick = async () => {
    if (!confirm(`Remove ${i.name || i.no} from your list?\n\nIf it is still in Loda it will come back as unnamed at the next check.`)) return;
    await api.delete_order(i.no); closeOverlay(); await loadView(); render();
  };
}

function editorFields(i) {
  return h`
    <label class="field"><span>Name</span><input class="input" id="fName" value="${esc(i ? i.name : "")}" placeholder="What's in this package?"></label>
    <label class="field"><span>Tracking number</span><input class="input mono" id="fNo" value="${esc(i ? i.no : "")}" placeholder="e.g. 79000000000000"></label>
    <div class="field"><span>Tags</span>
      <div class="taginput" id="tagBox"><input id="tagIn" placeholder="Add a tag, press Enter" list="tagList"></div>
      <datalist id="tagList">${usedTags().map((t) => `<option value="${esc(t.name)}">`).join("")}</datalist>
      <div class="hint">Click a tag to remove it.</div>
    </div>`;
}

function bindEditor(i) {
  let tags = i ? i.tags.map((t) => tagOf(t).name) : [];  // names, as typed
  const box = document.getElementById("tagBox"), inp = document.getElementById("tagIn");
  const draw = () => {
    box.querySelectorAll(".tag").forEach((t) => t.remove());
    tags.forEach((t, n) => {
      const el = document.createElement("span");
      el.className = "tag"; el.textContent = t; el.title = "Remove";
      el.style.setProperty("--tc", solidColor(nameColor(t)));
      el.onclick = () => { tags.splice(n, 1); draw(); };
      box.insertBefore(el, inp);
    });
  };
  const add = () => {
    const v = inp.value.trim().replace(/,$/, "");
    if (v && !tags.includes(v)) tags.push(v);
    inp.value = ""; draw();
  };
  inp.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); }
    if (e.key === "Backspace" && !inp.value && tags.length) { tags.pop(); draw(); }
  };
  inp.onchange = add;
  box.onclick = (e) => { if (e.target === box) inp.focus(); };
  draw();
  document.getElementById("save").onclick = async () => {
    add();
    const no = document.getElementById("fNo").value.trim();
    const name = document.getElementById("fName").value;
    if (!no) { document.getElementById("formErr").textContent = "Enter a tracking number."; return; }
    const r = await api.save_order(no, name, tags, i ? i.no : null);
    if (r.error) { document.getElementById("formErr").textContent = r.error; return; }
    closeOverlay(); await loadView(); render();
  };
}

function openEditor() {
  $overlay.innerHTML = h`<div class="scrim" id="scrim"></div>
    <div class="modal">
      <h2>Add an order</h2>
      <div class="body">
        ${editorFields(null)}
        <div class="hint" style="margin-top:-6px">Use the number shown as "NO:" on the package in Loda's Consolidation Packages.
          It will be filled in at the next check.</div>
      </div>
      <div class="foot"><span class="error-text" id="formErr" style="flex:1;align-self:center"></span>
        <button class="btn" id="cancel">Cancel</button><button class="btn primary" id="save">Add order</button></div>
    </div>`;
  bindEditor(null);
  document.getElementById("scrim").onclick = closeOverlay;
  document.getElementById("cancel").onclick = closeOverlay;
  setTimeout(() => document.getElementById("fName").focus(), 0);
}

/* ---------- connectors ---------- */
function renderConnectors() {
  const n = S.view.connectors.neon;
  const state = !n.connected ? "" : h`<div class="conn-state">
      <span><span class="dot" style="background:var(--st-${n.error ? "missing" : "ready"})"></span><b>${n.error ? "Not up to date" : "Connected"}</b></span>
      <span class="selectable">${esc(n.host)}</span>
      <span>${n.busy ? "Syncing now" : n.backed_up_at ? `Synced ${esc(ago(n.backed_up_at))}` : ""}</span></div>
    ${n.error ? `<div class="error-text" style="margin-top:8px">${esc(n.error)} It tries again after the next change or check.</div>` : ""}`;
  return h`<h1 class="page-title">Connectors</h1>
    <p class="lead-line">Both are optional. Without them, everything stays on this ${HERE}.</p>
    <div class="panel"><div class="conn"><div><h2>Online backup and sync</h2>
      <p>Keeps a copy of your orders, tags and settings in your own Neon database, and keeps your other devices in step.
        Your Loda login is never included.</p>${state}</div>
      <div class="side">${n.connected ? `<button class="btn" id="neonOff">Disconnect</button>`
        : `<button class="btn primary" id="neonOn" ${n.supported ? "" : "disabled"}>${n.supported ? "Connect Neon" : "Windows only"}</button>`}</div></div></div>${renderSharing()}`;
}

let connTimer = null;
function bindConnectors() {
  const on = (id, f) => { const b = document.getElementById(id); if (b) b.onclick = f; };
  on("neonOn", openNeon);
  on("neonOff", openNeonOff);
  on("vercelOn", openVercel);
  on("vercelOff", openVercelOff);
  on("vercelUpdate", openVercelUpdate);
  clearTimeout(connTimer);
  connTimer = setTimeout(refreshConnectors, 2000);
}

/* ---------- the sharing page and its links ---------- */
function renderSharing() {
  const { neon: n, vercel: v } = S.view.connectors;
  return h`<div class="panel ${n.connected ? "" : "locked"}"><div class="conn"><div><h2>Sharing page</h2>
      <p>A web page on your own Vercel account where people you send a link to can see the orders you choose. They can look, not change anything.</p>
      ${v.connected ? `<div class="conn-state"><span><span class="dot" style="background:var(--st-ready)"></span><b>Connected</b></span><span class="selectable">${esc(v.url.replace("https://", ""))}</span></div>
        ${v.outdated ? `<div class="hint">A newer version of the page is ready. Updating keeps the address and your links.</div>` : ""}
        <div class="hint">Make and manage links with the share button on the Orders page.</div>` : ""}</div>
    <div class="side">${v.connected ? `${v.outdated ? `<button class="btn primary" id="vercelUpdate">Update page</button>` : ""}<button class="btn" id="vercelOff">Disconnect</button>`
      : n.connected ? `<button class="btn primary" id="vercelOn">Connect Vercel</button>`
      : `<button class="btn" disabled>Connect Neon first</button>`}</div></div></div>`;
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* not allowed in this window: the old way */ }
  const t = document.createElement("textarea");
  t.value = text; document.body.append(t); t.select();
  const ok = document.execCommand("copy");
  t.remove();
  return ok;
}

const readShares = () => api.list_shares().catch(() => ({ error: "Links can't be shown right now." }));

/* All links, newest first. `list` when it was just read, else it is read here. */
async function openShare(list) {
  const d = openDialog("Share", h`<div class="links-head"><span>Anyone with a link can open it until you turn it off.</span>
      <button type="button" class="btn primary" id="newLink" ${S.view.tags.length ? "" : `disabled title="Add a tag to an order first"`}>New link</button></div>
    <div class="links" id="links"><div class="link-row muted">Loading links</div></div>`);
  d.form.classList.add("share");
  document.getElementById("cancel").textContent = "Close";
  document.getElementById("newLink").onclick = openNewLink;
  const r = list || await readShares();
  if (!d.form.isConnected) return;  // closed meanwhile
  const site = S.view.connectors.vercel.url;
  const box = document.getElementById("links");
  box.innerHTML = r.error ? `<div class="link-row error-text">${esc(r.error)}</div>`
    : !r.shares.length ? `<div class="link-row muted">No links yet</div>`
    : r.shares.map((l) => h`<div class="link-row" data-link="${esc(l.id)}"><div>
        <div class="tags">${l.all_tags ? `<b style="font-weight:500">All tags</b>` : l.tags.map((t) => tagChip(t)).join("")}</div>
        <div class="made">Made ${esc(parseTime(l.created).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }))}
          <span class="url">…${esc(l.id.slice(-4))}</span></div></div>
      <div class="actions"><button type="button" class="btn small" data-copy>Copy</button><button type="button" class="btn small danger" data-end>Turn off</button></div></div>`).join("");
  box.querySelectorAll("[data-link]").forEach((row) => {
    const id = row.dataset.link, copy = row.querySelector("[data-copy]");
    copy.onclick = async () => {
      copy.textContent = (await copyText(`${site}/s/${id}`)) ? "Copied" : "Not copied";
      setTimeout(() => (copy.textContent = "Copy"), 2000);
    };
    row.querySelector("[data-end]").onclick = () => openEndLink(r.shares.find((l) => l.id === id));
  });
}

/* Cancel in a dialog opened from Share goes back to Share */
function backToShare(d) { document.getElementById("cancel").onclick = () => { if (!d.form.dataset.busy) openShare(); }; }

function openEndLink(link) {
  const d = openDialog("Turn off this link?", h`<div class="tags" style="margin-bottom:12px">${link.all_tags ? "<b>All tags</b>" : link.tags.map((t) => tagChip(t)).join("")}</div>
    <p>People who have it will see nothing. It can't be turned on again, but you can make a new link.</p>`,
    `<button class="btn danger" id="go">Turn off</button>`);
  backToShare(d);
  d.form.onsubmit = async (e) => {
    e.preventDefault();
    const r = await d.run(document.getElementById("go"), "Turning off", () => api.end_share(link.id));
    if (r && !r.error) openShare(await readShares());
  };
}

function openNewLink() {
  const picked = new Set();
  const d = openDialog("New link", h`
    <div class="field-label">Show orders with any of these tags</div>
    <div class="pick" id="pick">${S.view.tags.map((t) => `<button type="button" class="tag" style="--tc:${solidColor(t.color)}" data-pick="${esc(t.id)}" aria-pressed="false"><i>✓</i>${esc(t.name)}</button>`).join("")}</div>
    <div class="allpick"><div><b>All tags</b><span class="d">Every order that has a tag, including tags you add later.</span></div>
      <label class="switch"><input type="checkbox" id="all" aria-label="All tags"><span></span></label></div>
    <div class="note" id="who"></div>`, `<button class="btn primary" id="go" disabled>Create link</button>`);
  backToShare(d);
  const all = document.getElementById("all"), go = document.getElementById("go");
  const draw = () => {
    d.form.querySelectorAll("[data-pick]").forEach((b) => {
      const on = !all.checked && picked.has(b.dataset.pick);
      b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); b.disabled = all.checked;
    });
    document.getElementById("pick").classList.toggle("off", all.checked);
    go.disabled = !all.checked && !picked.size;
    document.getElementById("who").textContent = (all.checked
      ? "People with this link see every tagged order and all tag names. Orders without a tag stay private."
      : picked.size ? `People with this link see the name, tracking number and progress of orders tagged ${S.view.tags.filter((t) => picked.has(t.id)).map((t) => t.name).join(" or ")}. Other tags on those orders stay hidden.`
      : "Nothing is shared yet. Pick at least one tag.") + " Pickup messages are never shared.";
  };
  d.form.querySelectorAll("[data-pick]").forEach((b) => (b.onclick = () => {
    picked.has(b.dataset.pick) ? picked.delete(b.dataset.pick) : picked.add(b.dataset.pick); draw();
  }));
  all.onchange = draw;
  draw();
  d.form.onsubmit = async (e) => {
    e.preventDefault();
    if (go.disabled) return;
    const r = await d.run(go, "Creating", () => api.add_share(all.checked ? [] : [...picked], all.checked));
    if (r && r.error) draw();
    if (r && !r.error) openShare(await readShares());
  };
}

function openVercel() {
  const d = openDialog("Connect Vercel", h`
    <ol><li>Open Vercel. It shows your account's <b>Tokens</b> page.</li><li>Create a token, copy it and paste it here.</li></ol>
    <button type="button" class="btn" id="site" style="margin-bottom:16px">Open Vercel</button>
    <label class="field"><span>Vercel token</span><input class="input mono" type="password" id="secret" autocomplete="off" spellcheck="false" required></label>
    <div class="hint" style="margin-bottom:10px">Used once to set up the page, then forgotten. You can delete the token in Vercel afterwards.</div>`,
    `<button class="btn primary" id="go">Connect</button>`);
  document.getElementById("site").onclick = () => api.open_site("vercel");
  const input = document.getElementById("secret");
  d.form.onsubmit = async (e) => {
    e.preventDefault();
    const token = input.value;
    const r = await d.run(document.getElementById("go"), "Setting up, about a minute", () => api.vercel_connect(token));
    if (!r || r.error) return;
    if (r.pages) openExistingPage(token, r.pages); else connectorsDone();
  };
  input.focus();
}

/* the token is only held by this dialog, until it closes */
function openExistingPage(token, pages) {
  const d = openDialog(pages.length > 1 ? "You already have Loda pages" : "You already have a Loda page", h`
    <p>Loda Tracker found ${pages.length > 1 ? "these pages" : "this page"} in your Vercel account. Do you want to use ${pages.length > 1 ? "one of them" : "it"}?</p>
    ${pages.map((p) => `<button type="button" class="choice" data-choice="${esc(p.project)}"><b>Use ${esc(p.url.replace("https://", ""))}</b><span>Keeps the address and updates the page. It will show orders from this ${HERE}, so if another Loda Tracker uses it, that one's links stop working.</span></button>`).join("")}
    <button type="button" class="choice" data-choice="new"><b>Make a new page</b><span>Gets a new address. ${pages.length > 1 ? "The old pages stay" : "The old page stays"} in your Vercel account.</span></button>`);
  d.form.querySelectorAll("[data-choice]").forEach((b) => (b.onclick = async () => {
    const r = await d.run(b, "Setting up, about a minute", () => api.vercel_connect(token, b.dataset.choice));
    if (r && !r.error) connectorsDone();
  }));
}

function openVercelUpdate() {
  const d = openDialog("Update the sharing page", h`
    <p>This puts the newest look online. The address and the links you shared keep working.</p>
    <ol><li>Open Vercel. It shows your account's <b>Tokens</b> page.</li><li>Create a token, copy it and paste it here.</li></ol>
    <button type="button" class="btn" id="site" style="margin-bottom:16px">Open Vercel</button>
    <label class="field"><span>Vercel token</span><input class="input mono" type="password" id="secret" autocomplete="off" spellcheck="false" required></label>
    <div class="hint" style="margin-bottom:10px">Used once, then forgotten. You can delete the token in Vercel afterwards.</div>`,
    `<button class="btn primary" id="go">Update page</button>`);
  document.getElementById("site").onclick = () => api.open_site("vercel");
  const input = document.getElementById("secret");
  d.form.onsubmit = async (e) => {
    e.preventDefault();
    const r = await d.run(document.getElementById("go"), "Updating, about a minute", () => api.vercel_update(input.value));
    if (r && !r.error) connectorsDone();
  };
  input.focus();
}

function openVercelOff() {
  const d = openDialog("Disconnect Vercel?", h`
    <p>All links stop working right away. Your online backup stays connected.</p>
    <p>The page itself stays on your Vercel account, but shows nothing. To delete it as well, paste a Vercel token.</p>
    <label class="field"><span>Vercel token (optional)</span><input class="input mono" type="password" id="secret" autocomplete="off" spellcheck="false" placeholder="Leave empty to keep the page"></label>
    <button type="button" class="btn" id="site" style="margin-bottom:14px">Open Vercel</button>`,
    `<button class="btn danger" id="go">Disconnect</button>`);
  document.getElementById("site").onclick = () => api.open_site("vercel");
  d.form.onsubmit = async (e) => {
    e.preventDefault();
    const r = await d.run(document.getElementById("go"), "Disconnecting", () => api.vercel_disconnect(document.getElementById("secret").value.trim() || null));
    if (!r || r.error) return;
    await connectorsDone();
    if (r.note) openDialog("Disconnected", `<p>${esc(r.note)}</p>`).form.querySelector("#cancel").textContent = "Close";
  };
}

async function refreshConnectors() {
  if (S.route !== "connectors") return;
  const now = await api.connectors_state();
  if (JSON.stringify(now) !== JSON.stringify(S.view.connectors)) { S.view.connectors = now; render(); }
  else connTimer = setTimeout(refreshConnectors, 2000);  // unchanged: a redraw could swallow a click
}

/* a dialog that stays put while it works; run() returns {error} or closes it */
function openDialog(title, body, foot) {
  $overlay.innerHTML = h`<div class="scrim" id="scrim"></div>
    <form class="modal wide" id="dlg"><h2>${esc(title)}</h2>
      <div class="body">${body}<div class="error-text" id="formErr" role="alert"></div></div>
      <div class="foot"><button type="button" class="btn" id="cancel">Cancel</button>${foot || ""}</div></form>`;
  const form = document.getElementById("dlg");
  form.onsubmit = (e) => e.preventDefault();
  const close = () => { if (!form.dataset.busy) closeOverlay(); };
  document.getElementById("scrim").onclick = close;
  document.getElementById("cancel").onclick = close;
  return {
    form,
    async run(button, label, action) {
      if (form.dataset.busy) return null;
      form.dataset.busy = "1";
      const was = button.innerHTML;
      form.querySelectorAll("button, input").forEach((b) => (b.disabled = true));
      button.querySelector("b") ? (button.querySelector("b").textContent = label) : (button.textContent = label);
      document.getElementById("formErr").textContent = "";
      const r = await action().catch(() => ({ error: "That didn't work. Try again." }));
      delete form.dataset.busy;
      if (r.error) {
        form.querySelectorAll("button, input").forEach((b) => (b.disabled = false));
        button.innerHTML = was;
        document.getElementById("formErr").textContent = r.error;
      }
      return r;
    },
  };
}

async function connectorsDone() { closeOverlay(); await loadView(); applyTheme(S.view.settings.theme); render(); }

function openNeon() {
  const d = openDialog("Connect Neon", h`
    <ol><li>Open Neon and choose your project.</li>
      <li>Click <b>Connect</b> and copy the connection string. It starts with <span class="mono">postgresql://</span></li></ol>
    <button type="button" class="btn" id="site" style="margin-bottom:16px">Open Neon</button>
    <label class="field"><span>Connection string</span><input class="input mono" type="password" id="secret" autocomplete="off" spellcheck="false" required></label>
    <div class="hint" style="margin-bottom:10px">Encrypted and kept on this ${HERE}.</div>`,
    `<button class="btn primary" id="go">Connect</button>`);
  document.getElementById("site").onclick = () => api.open_site("neon");
  const input = document.getElementById("secret");
  d.form.onsubmit = async (e) => {
    e.preventDefault();
    const r = await d.run(document.getElementById("go"), "Connecting", () => api.neon_connect(input.value));
    if (!r || r.error) return;
    if (r.exists) openExisting(r); else connectorsDone();
  };
  input.focus();
}

function openExisting(found) {
  const day = esc(fmt(found.exists)), { online, here } = found;
  const row = (label, k) => `<tr><td>${label}</td><td>${online[k]}</td><td>${here[k]}</td></tr>`;
  const more = online.named + online.tagged + online.tags > here.named + here.tagged + here.tags;
  const d = openDialog("This database already has a backup", h`
    <p>It was saved on ${day}. What do you want to keep?</p>
    <table class="compare"><tr><th></th><th>Online</th><th>This ${HERE}</th></tr>${row("Orders", "orders")}${row("With a name", "named")}${row("With tags", "tagged")}${row("Tags", "tags")}</table>
    <button type="button" class="choice" data-choice="combine"><b>Merge both<em class="best">Recommended</em></b><span>Keeps every order, name and tag, and stays in sync. If two names differ, ${more ? "the online one wins, as there is more online" : `the one on this ${HERE} wins`}.</span></button>
    <button type="button" class="choice" data-choice="restore"><b>Use only the online one</b><span>Replaces the orders and tags on this ${HERE}, then stays in sync. A copy of what's here now is saved first.</span></button>
    <button type="button" class="choice" data-choice="replace"><b style="color:var(--danger)">Use only this ${HERE}</b><span>The online copy is overwritten, on your other devices too, and its shared links stop working. This can't be undone.</span></button>`);
  const cancel = () => { if (!d.form.dataset.busy) { api.neon_cancel(); closeOverlay(); } };
  document.getElementById("cancel").onclick = cancel;
  document.getElementById("scrim").onclick = cancel;
  d.form.querySelectorAll("[data-choice]").forEach((b) => (b.onclick = async () => {
    const r = await d.run(b, { combine: "Merging", restore: "Restoring", replace: "Replacing" }[b.dataset.choice], () => api.neon_connect(null, b.dataset.choice));
    if (r && !r.error) connectorsDone();
  }));
}

function openNeonOff() {
  const d = openDialog("Disconnect Neon?", h`
    <p>Backup stops, and the sharing page stops with it: links you shared stop working. Nothing on this ${HERE} changes.</p>
    <button type="button" class="choice" data-del=""><b>Disconnect and keep the online copy</b><span>You can connect again later and restore it.</span></button>
    <button type="button" class="choice" data-del="1"><b style="color:var(--danger)">Disconnect and delete the online copy</b><span>Removes Loda Tracker's data from your Neon database.</span></button>`);
  d.form.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
    const r = await d.run(b, "Disconnecting", () => api.neon_disconnect(!!b.dataset.del));
    if (r && !r.error) connectorsDone();
  }));
}

/* ---------- errors ---------- */
function renderErrors() {
  if (!S.errors.length) {
    return `<h1 class="page-title">Errors</h1><div class="list"><div class="empty"><b>No failed checks</b>When a check stops on something unexpected, its report and screenshots show up here.</div></div>`;
  }
  const d = S.errorDetail;
  return h`<div style="display:flex;align-items:center;gap:10px"><h1 class="page-title" style="flex:1">Errors</h1>
      <button class="btn ghost" id="removeAllErr">Remove all</button></div>
    <div class="errors">
      <div class="err-list">${S.errors.map((e) => h`
        <div class="err-item ${S.errorSel === e.id ? "on" : ""}" data-err="${esc(e.id)}">
          <div class="when">${esc(fmt(e.at))}
            <span class="err-kind ${e.kind}">${e.kind === "recovered" ? "Fixed by retry" : "Failed"}</span>${e.seen ? "" : `<span class="err-new">new</span>`}</div>
          <div class="why">${esc(e.reason)}</div>
        </div>`).join("")}</div>
      <div class="err-detail">${d ? h`
        <div style="display:flex;gap:12px;align-items:flex-start">
          <div style="flex:1"><h2>${esc((S.errors.find((e) => e.id === d.id) || {}).reason || "Check stopped")}</h2>
            <div class="muted" style="font-size:12.5px">Stopped at ${esc((S.errors.find((e) => e.id === d.id) || {}).step)}</div>
            ${(S.errors.find((e) => e.id === d.id) || {}).kind === "recovered"
              ? `<div class="muted" style="font-size:12.5px;margin-top:4px">This try failed, but the retry after it worked, so nothing was missed.</div>` : ""}</div>
          <button class="btn" id="exportErr">Export as zip</button>
          <button class="btn ghost" id="removeErr">Remove</button>
        </div>
        ${S.view.way === "web" ? h`<div class="note" style="margin-top:12px">
          <div class="muted" style="font-size:12.5px;margin-bottom:8px">Loda or the internet may have been down for a moment. Check again; if it keeps happening, export this error and send it over.</div>
          <button class="btn primary" data-phone-check ${S.check.running ? "disabled" : ""}>Check again</button>
        </div>` : h`<div class="note" style="margin-top:12px">
          <b>Fix it in the phone</b>
          <div class="muted" style="font-size:12.5px;margin:4px 0 8px">${/unrecognised screen/.test(d.report)
            ? "It stopped on a screen it doesn't know, often a pop-up or warning in Loda. Open the phone, close it with its <b>X</b>, make sure you're still logged in, then close the phone and check again. If it keeps happening, export this error and send it over."
            : "Opens the phone with Loda, so you can look at what happened, log in again or close a pop-up. Then close the phone and check again."}</div>
          ${phoneControls(true)}
        </div>`}
        <div class="section-title">Screenshots (taken before each tap, last one shows where it stopped)</div>
        <div class="shots">${d.shots.map((s, n) => h`<div class="shot" data-shot="${n}"><img src="${s.data}"><div class="cap">${esc(s.name.replace(/\.(png|jpg)$/, ""))}</div></div>`).join("")}</div>
        <div class="section-title">Report</div>
        <pre class="report">${esc(d.report)}</pre>
        <div class="hint" style="margin-top:10px">The export holds these screenshots and logs. They show details of your Loda account.</div>
        <div class="error-text" id="expMsg" style="color:var(--muted);margin-top:6px"></div>`
        : `<div class="muted">Select an error to see what happened.</div>`}</div>
    </div>`;
}

/* ---------- the phone, opened by the user ---------- */
function phoneControls(withCheck) {
  const p = S.phone || {};
  const busy = p.opening;
  const isOpen = p.open && (p.running || p.opening);
  return h`<div class="actions phone-ctl">
    <button class="btn ${isOpen ? "" : "primary"}" data-phone-open ${busy || S.check.running ? "disabled" : ""}>${isOpen ? "Reopen the phone" : "Open the phone"}</button>
    ${isOpen ? `<button class="btn" data-phone-close>Close the phone</button>` : ""}
    ${withCheck ? `<button class="btn ${isOpen ? "primary" : ""}" data-phone-check ${S.check.running ? "disabled" : ""}>Check again</button>` : ""}
    <span class="muted" style="font-size:12px">${busy ? "Opening the phone… (about a minute), then Loda opens in it"
      : isOpen ? "Phone is open. Scheduled checks wait until you close it."
      : p.error ? esc("Couldn't open the phone: " + p.error) : ""}</span>
  </div>`;
}

let _phonePoll = null;
function watchPhone() {
  clearTimeout(_phonePoll);
  const tick = async () => {
    S.phone = await api.phone_state();
    if (S.route !== "setup") render();
    if (S.phone.opening || S.phone.open) _phonePoll = setTimeout(tick, 3000);
  };
  tick();
}

function bindPhoneControls() {
  $app.querySelectorAll("[data-phone-open]").forEach((b) => (b.onclick = async () => {
    const r = await api.open_phone("loda");
    if (r.error) { S.phone = Object.assign({}, S.phone, { error: r.error }); return render(); }
    S.phone = Object.assign({}, S.phone, { opening: true, open: true, error: null });
    render(); watchPhone();
  }));
  $app.querySelectorAll("[data-phone-close]").forEach((b) => (b.onclick = async () => {
    await api.close_phone();
    S.phone = { open: false, opening: false }; render();
  }));
  $app.querySelectorAll("[data-phone-check]").forEach((b) => (b.onclick = () => {
    S.phone = { open: false, opening: false };
    startCheck(false);
  }));
}

function bindErrors() {
  $app.querySelectorAll("[data-err]").forEach((el) => (el.onclick = async () => {
    S.errorSel = el.dataset.err;
    S.errorDetail = await api.get_error(S.errorSel);
    render();
  }));
  $app.querySelectorAll("[data-shot]").forEach((el) => (el.onclick = () => {
    const s = S.errorDetail.shots[+el.dataset.shot];
    $overlay.innerHTML = `<div class="lightbox" id="lb"><img src="${s.data}"></div>`;
    document.getElementById("lb").onclick = closeOverlay;
  }));
  const ex = document.getElementById("exportErr");
  if (ex) ex.onclick = async () => {
    const r = await api.export_error(S.errorSel);
    if (r.ok) document.getElementById("expMsg").textContent = `Saved to ${r.path}`;
  };
  const removeIds = async (ids, what) => {
    if (!confirm(`Remove ${what}? Its screenshots and report are deleted.`)) return;
    await api.remove_errors(ids);
    S.errors = await api.list_errors();
    S.errorSel = null; S.errorDetail = null;
    render();
  };
  const rm = document.getElementById("removeErr");
  if (rm) rm.onclick = () => removeIds([S.errorSel], "this error");
  const ra = document.getElementById("removeAllErr");
  if (ra) ra.onclick = () => removeIds(S.errors.map((e) => e.id), `all ${S.errors.length} errors`);
  if (!S.errorSel && S.errors.length) {
    S.errorSel = S.errors[0].id;
    api.get_error(S.errorSel).then((d) => { S.errorDetail = d; render(); });
  }
}

/* ---------- settings ---------- */
function renderSettings() {
  const sched = S.view.schedule || { times: [], open_at_login: false };
  const theme = S.view.settings.theme || "dark";
  return h`<h1 class="page-title">Settings</h1>
    <div class="panel">
      <div class="panel-row"><div class="txt"><b>Appearance</b><span>Dark is the default.</span></div>
        <div class="seg" id="themeSeg">
          <button data-theme-set="dark" class="${theme === "dark" ? "on" : ""}">Dark</button>
          <button data-theme-set="light" class="${theme === "light" ? "on" : ""}">Light</button>
        </div></div>
    </div>
    <div class="panel">
      <div class="panel-row"><div class="txt"><b>Tags</b><span>${S.view.tags.length
        ? "Click a tag to rename it or change its colour. Orders and shared links follow the new name." : "Tags you add to orders appear here."}</span></div></div>
      ${S.view.tags.map((t) => h`
        <div class="panel-row tagrow">
          <div class="txt">${tagChip(t.id, `data-tagedit="${esc(t.id)}"`)}</div>
          ${t.used ? "" : `<span class="faint" style="font-size:12px">Not on any order</span>`}
        </div>`).join("")}
    </div>
    <div class="panel">
      <div class="panel-row"><div class="txt"><b>Check times</b>
        <span>Loda Tracker checks at these times every day. If the ${HERE} was off or asleep at a check time,
        it runs one check as soon as it's back, to catch up.</span></div></div>
      <div class="panel-row sched">
        <div class="times">
          ${sched.times.length ? sched.times.map((t) => h`<span class="time-chip">${esc(fmtClock(t))}
            <button data-rmtime="${esc(t)}" title="Remove">×</button></span>`).join("") : `<span class="faint">No check times yet</span>`}
        </div>
        <span class="spacer"></span>
        <input type="time" class="input" id="newTime" value="07:00" style="width:120px">
        <button class="btn" id="addTime">Add time</button>
      </div>
      <div class="panel-row"><div class="txt"><b>Retries</b>
        <span>If a scheduled check fails, try again this many times (30 s apart) before it counts as failed.
          A failure fixed by a retry shows under Errors as "Fixed by retry" and isn't counted.</span></div>
        <div class="seg" id="retrySeg">${[0, 1, 2, 3].map((n) => `<button data-retries="${n}" class="${(S.view.settings.retries ?? 1) === n ? "on" : ""}">${n}</button>`).join("")}</div></div>
      <div class="panel-row"><div class="txt"><b>Keep the last errors</b>
        <span>Older errors are deleted with their screenshots. From 5 to 100.</span></div>
        <input type="number" class="input" id="keepErrors" min="5" max="100" value="${S.view.settings.keep_errors}" style="width:80px" ${S.check.running ? "disabled" : ""}></div>
      <div class="panel-row"><div class="txt"><b>Open at login</b>
        <span>Starts Loda Tracker minimised when you log in, so check times aren't missed. Checks only run while the app is open.</span></div>
        <label class="switch"><input type="checkbox" id="atLogin" ${sched.open_at_login ? "checked" : ""}><span></span></label></div>
    </div>
    ${renderLogin()}
    ${renderWay()}
    <div class="panel">
      ${S.view.way === "web" ? "" : h`<div class="panel-row"><div class="txt"><b>Open the phone</b><span>Shows the virtual phone in a window with Loda open: close a pop-up or log in again.</span></div>
        </div>
      <div class="panel-row" style="padding-top:0">${phoneControls(false)}</div>`}
      <div class="panel-row"><div class="txt"><b>Test the failsafe</b><span>Runs a check that deliberately goes to the wrong screen, to confirm it stops and writes an error report.</span></div>
        <button class="btn" id="testFail" ${S.check.running ? "disabled" : ""}>Run test</button></div>
      <div class="panel-row"><div class="txt"><b>Setup</b><span>Go through the first-time setup again.</span></div>
        <button class="btn" id="rerunSetup">Open setup</button></div>
      <div class="panel-row"><div class="txt"><b>Data folder</b><span>Orders, results, error reports and logs.</span></div>
        <button class="btn" id="reveal">Show in ${S.platform === "windows" ? "Explorer" : "Finder"}</button></div>
      <div class="panel-row"><div class="txt"><b>Version ${esc(S.view.version.version)}</b>
        <span style="user-select:text">${S.view.version.build ? `Build ${esc(S.view.version.build)}` : "Running from the source code"}</span></div></div>
    </div>`;
}

/* Loda's web page or the Android phone. "try": the web page first, the phone if that fails, until it has worked once */
function renderWay() {
  if (!S.view.web_supported) return "";
  const way = S.view.way;
  return h`<div class="panel">
      <div class="panel-row"><div class="txt"><b>Use the Android phone instead</b>
        <span>${way === "web" ? "Checks read Loda's web page in a hidden browser. Turn this on only if that stops working: it needs the Android emulator, about 3.5 GB."
          : way === "try" ? "The next check tries Loda's web page, which is faster and lighter. If that fails, it uses the Android phone as before. Once it has worked, the phone isn't needed any more."
          : "Checks run Loda on the Android phone. Turn this off to use Loda's web page, which is faster and lighter."}</span></div>
        <label class="switch"><input type="checkbox" id="usePhone" ${way === "phone" ? "checked" : ""} ${S.check.running ? "disabled" : ""}><span></span></label></div>
    </div>`;
}

async function setWay(way) {
  const r = await api.set_way(way);
  if (r.error) alert(r.error); else S.view.way = way;
  return !r.error;
}

async function openSetup() {
  S.route = "setup";
  Object.assign(S.setup, { step: 1, firstCheck: null });
  await refreshSetupStatus();
  render();
}

function renderLogin() {
  const l = S.view.login || {};
  if (!l.supported) return "";
  return h`<div class="panel">
      <div class="panel-row"><div class="txt"><b>Loda login</b>
        <span>${l.saved ? `Saved for ${esc(l.user)}. ` : ""}If Loda signs you out, checks use this to sign back in.
        It's encrypted and stays on this ${HERE}.</span></div>
        ${l.saved ? `<button class="btn ghost" id="loginClear">Forget</button>` : ""}
        <button class="btn" id="loginEdit">${l.saved ? "Change" : "Add login"}</button></div>
    </div>`;
}

// in the overlay: Settings itself redraws every second during a check, which would wipe the typing
function openLogin(after) {
  $overlay.innerHTML = h`<div class="scrim" id="scrim"></div>
    <form class="modal" id="loginForm">
      <h2>Loda login</h2>
      <div class="body">
        <label class="field"><span>Phone number, email or username</span>
          <input class="input" id="loginUser" autocomplete="off" spellcheck="false" required></label>
        <label class="field"><span>Password</span>
          <input class="input" id="loginPass" type="password" autocomplete="off" required></label>
        <div class="hint">Type them exactly as you do in Loda. They're encrypted and stay on this ${HERE}.</div>
      </div>
      <div class="foot"><span class="error-text" id="formErr" style="flex:1;align-self:center"></span>
        <button type="button" class="btn" id="cancel">Cancel</button><button class="btn primary">${after ? "Save and sign in" : "Save login"}</button></div>
    </form>`;
  document.getElementById("scrim").onclick = closeOverlay;
  document.getElementById("cancel").onclick = closeOverlay;
  document.getElementById("loginForm").onsubmit = async (e) => {
    e.preventDefault();
    const r = await api.save_login(document.getElementById("loginUser").value, document.getElementById("loginPass").value);
    if (r.error) { document.getElementById("formErr").textContent = r.error; return; }
    closeOverlay();
    if (after) return after(r);
    S.view.login = r; render();
  };
  setTimeout(() => document.getElementById("loginUser").focus(), 0);
}

/* in the overlay: the page redraws every second during a check and would wipe typing */
function openTag(id) {
  const t = tagOf(id);
  $overlay.innerHTML = h`<div class="scrim" id="scrim"></div>
    <form class="modal" id="tagForm">
      <h2>Edit tag</h2>
      <div class="body">
        <label class="field"><span>Name</span><input class="input" id="tagName" value="${esc(t.name)}" autocomplete="off"></label>
        <div class="field"><span>Colour</span><div class="swatches">
          ${TAG_PALETTE.map((c) => `<button type="button" class="sw" style="background:${c}" data-sw="${c}" title="${c}"></button>`).join("")}
          <label class="sw custom" title="Custom colour"><input type="color" id="swCustom" value="${esc(t.color)}"></label>
          <button type="button" class="btn ghost small" id="swReset">Auto</button></div></div>
      </div>
      <div class="foot"><span class="error-text" id="formErr" style="flex:1;align-self:center"></span>
        <button type="button" class="btn" id="cancel">Cancel</button><button class="btn primary">Save</button></div>
    </form>`;
  let color = t.color;  // null: automatic
  const mark = () => {
    $overlay.querySelectorAll("[data-sw]").forEach((b) => b.classList.toggle("on", b.dataset.sw === color));
    $overlay.querySelector(".sw.custom").classList.toggle("on", !!color && !TAG_PALETTE.includes(color));
  };
  mark();
  $overlay.querySelectorAll("[data-sw]").forEach((b) => (b.onclick = () => { color = b.dataset.sw; mark(); }));
  const custom = document.getElementById("swCustom"), auto = document.getElementById("swReset");
  custom.oninput = () => { color = custom.value; mark(); };
  auto.onclick = () => { color = null; mark(); };
  document.getElementById("scrim").onclick = closeOverlay;
  document.getElementById("cancel").onclick = closeOverlay;
  document.getElementById("tagForm").onsubmit = async (e) => {
    e.preventDefault();
    const name = document.getElementById("tagName").value;
    let r = name.trim() === t.name ? {} : await api.rename_tag(id, name);
    if (!r.error && color !== t.color) r = await api.set_tag_color(id, color);
    if (r.error) { document.getElementById("formErr").textContent = r.error; return; }
    closeOverlay(); await loadView(); render();
  };
  setTimeout(() => document.getElementById("tagName").focus(), 0);
}

function bindSettings() {
  $app.querySelectorAll("[data-retries]").forEach((b) => (b.onclick = async () => {
    const n = +b.dataset.retries;
    await api.save_settings({ retries: n });
    S.view.settings.retries = n; render();
  }));
  $app.querySelectorAll("[data-tagedit]").forEach((el) => (el.onclick = () => openTag(el.dataset.tagedit)));
  $app.querySelectorAll("[data-theme-set]").forEach((b) => (b.onclick = async () => {
    const t = b.dataset.themeSet;
    await api.save_settings({ theme: t });
    S.view.settings.theme = t;
    applyTheme(t);
    render();
  }));
  const setTimes = async (times) => { S.view.schedule = await api.set_check_times(times); render(); };
  document.getElementById("addTime").onclick = () => {
    const v = document.getElementById("newTime").value;
    if (v) setTimes(S.view.schedule.times.concat([v]));
  };
  $app.querySelectorAll("[data-rmtime]").forEach((b) => (b.onclick = () =>
    setTimes(S.view.schedule.times.filter((t) => t !== b.dataset.rmtime))));
  document.getElementById("atLogin").onchange = async (e) => {
    const r = await api.set_open_at_login(e.target.checked);
    if (r.error) { alert(r.error); e.target.checked = !e.target.checked; return; }
    S.view.schedule.open_at_login = r.open_at_login;
  };
  const le = document.getElementById("loginEdit");
  if (le) le.onclick = () => openLogin();
  const lc = document.getElementById("loginClear");
  if (lc) lc.onclick = async () => { S.view.login = await api.clear_login(); render(); };
  document.getElementById("testFail").onclick = () => startCheck(true);
  document.getElementById("reveal").onclick = () => api.reveal_data();
  document.getElementById("rerunSetup").onclick = openSetup;
  document.getElementById("keepErrors").onchange = async (e) => {
    const n = Math.max(5, Math.min(100, Math.round(+e.target.value) || S.view.settings.keep_errors));
    const gone = await api.errors_over(n);
    if (gone && !confirm(gone === 1 ? "This deletes the oldest error." : `This deletes the ${gone} oldest errors.`)) return render();
    await api.save_settings({ keep_errors: n });
    await loadView();
    if (!S.errors.some((x) => x.id === S.errorSel)) { S.errorSel = null; S.errorDetail = null; }
    render();
  };
  const up = document.getElementById("usePhone");
  if (up) up.onchange = async () => {
    if (!up.checked) {
      if (!S.view.login.saved) { render(); return openLogin(async (l) => { S.view.login = l; await setWay("web"); render(); }); }
      await setWay("web");
      return render();
    }
    const st = await api.setup_status();
    if (st.tools_ready && st.phone) { await setWay("phone"); return render(); }
    if (await setWay("phone")) return openSetup(); // the emulator still has to be installed
    render();
  };
}

/* ---------- first-time setup ---------- */
async function refreshSetupStatus() {
  [S.setup.status, S.setup.login] = await Promise.all([api.setup_status(), api.login_info()]);
}

function virtGuide(s) {
  const hv = S.setup.hv || {};
  if (s.hypervisor === null && S.platform === "windows") {
    return `<div class="note">Checking that this PC can run the virtual phone…</div>`;
  }
  if (s.hypervisor !== false) return "";
  const bios = hv.reason === "bios";
  return h`<div class="virt">
    <b>This PC can't run the virtual phone yet</b>
    <p>The Android emulator needs hardware virtualisation, and it's switched off.</p>
    ${bios ? h`
      <div class="virt-step"><span class="n">1</span><div>
        <b>Turn on virtualisation in the BIOS</b>
        <p>Windows can't change this itself. Restart into the PC's BIOS/UEFI settings, find the option called
        <b>Intel Virtualization Technology</b>, <b>VT-x</b>, <b>SVM Mode</b> or <b>AMD-V</b> (usually under
        Advanced or CPU Configuration), set it to Enabled, then save and exit.</p>
        <button class="btn small" id="virtFirmware">Restart into BIOS settings</button>
        <span class="faint" style="font-size:12px">Save your work first. The PC restarts 10 seconds after you approve.</span>
      </div></div>
      <div class="virt-step"><span class="n">2</span><div>
        <b>Then turn on Windows Hypervisor Platform</b>
        <p>Back in Windows, open Loda Tracker again and use the button that appears here.</p>
      </div></div>` : h`
      <div class="virt-step"><span class="n">1</span><div>
        <b>Turn on Windows Hypervisor Platform</b>
        <p>Windows asks for permission, then a window turns the feature on (about a minute) and asks to restart.</p>
        <button class="btn primary small" id="virtEnable">Turn it on</button>
      </div></div>
      <div class="virt-step"><span class="n">2</span><div>
        <b>Restart the PC</b>
        <p>The feature only starts working after a restart. Answer <b>Y</b> in that window, or restart yourself later.
        Then open Loda Tracker again; setup continues where it left off.</p>
      </div></div>`}
    <div class="actions" style="margin-top:10px">
      <button class="btn ghost small" id="virtRecheck">Check again</button>
      ${S.setup.virtMsg ? `<span class="muted" style="font-size:12px">${esc(S.setup.virtMsg)}</span>` : ""}
    </div>
  </div>`;
}

function bindVirt() {
  const en = document.getElementById("virtEnable");
  if (en) en.onclick = async () => {
    const r = await api.enable_hypervisor();
    S.setup.virtMsg = r.ok ? "Follow the window that opened, then restart the PC." : "Windows' permission prompt was cancelled.";
    renderSetup();
  };
  const fw = document.getElementById("virtFirmware");
  if (fw) fw.onclick = async () => {
    const r = await api.restart_to_firmware();
    S.setup.virtMsg = r.ok ? "Restarting in 10 seconds…" : "Windows' permission prompt was cancelled.";
    renderSetup();
  };
  const rc = document.getElementById("virtRecheck");
  if (rc) rc.onclick = async () => {
    S.setup.virtMsg = "Checking…"; renderSetup();
    S.setup.hv = await api.recheck_hypervisor();
    waitForVirt();
  };
}

// the check runs in the background: ask again until it has an answer
async function waitForVirt() {
  for (let i = 0; i < 30; i++) {
    S.setup.hv = await api.hypervisor();
    if (S.setup.hv.ok !== null) break;
    await new Promise((r) => setTimeout(r, 2000));
  }
  S.setup.virtMsg = S.setup.hv.ok ? "" : S.setup.virtMsg === "Checking…" ? "Still off." : S.setup.virtMsg;
  await refreshSetupStatus();
  if (S.route === "setup") renderSetup();
}

/* The normal setup: the login, then the first check. */
function renderWebSetup() {
  const st = S.setup, login = st.login || {}, fc = st.firstCheck, c = S.check;
  const checking = st.step === 2;
  $app.innerHTML = h`<div class="winbar pywebview-drag-region">${winControls()}</div><div class="setup">
    <div class="brand" style="margin-bottom:22px"><span class="brand-mark"></span>Loda Tracker</div>
    <h1>Set up</h1>
    <p class="lead">Loda doesn't send notifications, so Loda Tracker signs in to Loda's website for you and reads where your packages are.</p>
    <ol class="steps-v">
      <li class="step-card ${checking ? "done" : "active"}"><h3>Your Loda login</h3>
        ${checking ? `<p>Saved for ${esc(login.user)}.</p>` : h`
          <p>${login.saved ? `Your login is saved for ${esc(login.user)}.` : "Enter it here once."} Loda Tracker signs in for you, now and whenever Loda signs you out.
            It's encrypted and stays on this ${HERE}.</p>
          <div class="actions">
            ${login.saved ? `<button class="btn primary" id="signIn">Sign in and check</button><button class="btn" id="setupLogin">Change login</button>`
              : `<button class="btn primary" id="setupLogin">Enter Loda login</button>`}
          </div>`}
      </li>
      <li class="step-card ${fc && fc.ok ? "done" : checking ? "active" : "locked"}"><h3>First check</h3>
        ${!checking ? `<p>Signs in and reads your packages in the background. It takes about a minute.</p>` : h`
          ${c.running ? h`<div class="actions" style="margin-bottom:8px"><span class="spinner"></span><span class="muted">${esc(stepLine(c.lines))}</span></div>` : ""}
          ${fc && fc.ok ? `<p>It worked. Your packages are in.</p>` : ""}
          ${fc && !fc.ok ? h`<div class="note err">${esc(((fc.lines || []).find((l) => l.startsWith("RUN FAILED")) || "The check stopped.").replace(/^RUN FAILED /, "Stopped "))}</div>
            <p class="faint" style="font-size:12px">Screenshots and a report were saved; you can view them under Errors after setup.</p>` : ""}
          <div class="actions">
            ${fc && fc.ok ? `<button class="btn primary" id="finish">Open Loda Tracker</button>` : ""}
            ${fc && !fc.ok ? `<button class="btn" id="fixLogin">Change login</button><button class="btn primary" id="retry">Try again</button><button class="btn ghost" id="finishAnyway">Finish anyway</button>` : ""}
          </div>`}
      </li>
    </ol>
  </div>`;
  bindSetup();
}

function renderSetup() {
  if ((S.setup.status || {}).way === "web") return renderWebSetup();
  const st = S.setup, s = st.status || {};
  const toolsDone = s.tools_ready && s.phone;
  if (st.step === 1 && toolsDone) st.step = 2;
  const p = st.progress;
  const installing = p && p.running;

  const item = (ok, label) => `<li class="${ok ? "ok" : ""}">${label}${ok ? "" : ' <span class="faint">· to install</span>'}</li>`;
  const card1 = h`<li class="step-card ${toolsDone ? "done" : "active"}">
    <h3>Android tools and the virtual phone</h3>
    ${toolsDone ? `<p>Installed. Found in <span class="mono">${esc(s.sdk_dir)}</span>.</p>` : h`
      <p>Google's Android emulator runs Loda for the tracker. About 3.5 GB is downloaded once.</p>
      <ul class="checklist">
        ${item(s.platform_tools && s.emulator, "Android emulator and connection tools")}
        ${item(s.system_image, "Android 15 phone image with Google Play")}
        ${item(s.phone, "Virtual phone (Pixel 6 size)")}
      </ul>
      ${virtGuide(s)}
      ${p && p.error ? `<div class="note err">${esc(p.error)}
        <div style="margin-top:8px"><button class="btn small" id="openSetupLog">Open setup log</button>
        <span class="muted" style="font-size:12px">Send this file if it keeps failing.</span></div></div>` : ""}
      ${installing ? h`<div class="muted" style="font-size:12.5px">${esc(p.label)}${p.detail ? ` · ${esc(p.detail)}` : ""}</div>
        <div class="bar"><i style="width:${Math.round((p.fraction || 0) * 100)}%"></i></div>` : h`
        <label class="licence"><input type="checkbox" id="acc" ${st.accepted ? "checked" : ""}>
          <span>I accept the <a href="https://developer.android.com/studio/terms" target="_blank">Android Software Development Kit License Agreement</a>
          and the licences of the Android system images.</span></label>
        <div class="actions"><button class="btn primary" id="install" ${st.accepted ? "" : "disabled"}>Install</button></div>`}`}
  </li>`;

  const job = st.lodaJob || {}, file = job.running;
  const loda = s.loda_installed === false ? null : s.loda_version;
  const card2 = h`<li class="step-card ${st.step > 2 ? "done" : st.step === 2 ? "active" : "locked"}">
    <h3>Install Loda on the virtual phone</h3>
    ${st.step > 2 ? `<p>Installed${loda ? `: Loda ${esc(loda)}` : ""}.</p>` : st.step < 2 ? `<p>From a file, or from the Play Store.</p>` : h`
      ${virtGuide(s)}
      ${file ? `<div class="actions" style="margin-bottom:10px"><span class="spinner"></span><span class="muted">${esc(job.text)}. This can take a few minutes the first time.</span></div>` : h`
        ${loda ? `<div class="note">Loda ${esc(loda)} is installed on the phone.</div>` : ""}
        ${job.error ? `<div class="note err">${esc(job.error)}</div>` : ""}
        <button class="choice" id="lodaFile"><b>Choose Loda APK file</b><span>No Google account needed. Use the file from your own phone or from Loda, never from an APK site.</span></button>
        <button class="choice" id="openPhone"><b>Use the Play Store</b><span>Opens the phone on Loda's page. You sign in with a Google account.</span></button>
        ${st.phoneOpened ? h`<p style="margin-top:12px">The phone can take a minute to appear. In it:</p>${storeSteps("Install")}` : ""}
        <div class="actions" style="margin-top:12px"><button class="btn primary" id="lodaNext" ${loda ? "" : "disabled"}>Continue</button></div>`}`}
  </li>`;

  const login = st.login || {};
  const byHand = st.byHand || !login.supported;
  const card3 = h`<li class="step-card ${st.step > 3 ? "done" : st.step === 3 ? "active" : "locked"}">
    <h3>Log in to Loda</h3>
    ${st.step > 3 ? `<p>Done.</p>` : st.step < 3 ? `<p>With your Loda phone number and password.</p>` : byHand ? h`
      <p>The phone opens with Loda in it:</p>
      <ol>
        <li>If asked, choose your country and language, then log in on the <b>Me</b> tab. Tick <b>Remember me</b> on your <b>very first</b> login:
          if you log in once without it, Loda never remembers you again until it's reinstalled.</li>
        <li>If a <b>Security Alert</b> warning pops up ("Beware of fake accounts"), close it with the <b>X</b> at its top right.</li>
      </ol>
      <div class="actions">
        <button class="btn ${st.handOpened ? "" : "primary"}" id="handOpen">${st.handOpened ? "Reopen phone" : "Open the phone"}</button>
        <button class="btn ${st.handOpened ? "primary" : ""}" id="handDone" ${st.handOpened ? "" : "disabled"}>I've logged in</button>
        ${login.supported ? `<button class="btn ghost" id="notByHand">Back</button>` : ""}
        ${st.handOpened ? `<span class="faint" style="font-size:12px">The phone can take a minute to appear.</span>` : ""}
      </div>` : h`
      <p>${login.saved ? `Your login is saved for ${esc(login.user)}.` : "Enter it here once."} Loda Tracker signs in for you, now and whenever Loda signs you out.
        It's encrypted and stays on this ${HERE}.</p>
      <div class="actions">
        ${login.saved ? `<button class="btn primary" id="signIn">Sign in and check</button><button class="btn" id="setupLogin">Change login</button>`
          : `<button class="btn primary" id="setupLogin">Enter Loda login</button>`}
        <button class="btn ghost small" id="byHand">Log in on the phone instead</button>
      </div>`}
  </li>`;

  const fc = st.firstCheck;
  const c = S.check;
  const card4 = h`<li class="step-card ${fc && fc.ok ? "done" : st.step === 4 ? "active" : "locked"}">
    <h3>First check</h3>
    ${st.step < 4 ? `<p>Signs in and reads your packages on its own, without a window.</p>` : h`
      ${c.running ? h`<div class="actions" style="margin-bottom:8px"><span class="spinner"></span><span class="muted">${esc(stepLine(c.lines))}</span></div>` : ""}
      ${fc && fc.ok ? `<p>It worked. Your packages are in.</p>` : ""}
      ${fc && !fc.ok ? h`<div class="note err">${esc(((fc.lines || []).find((l) => l.startsWith("RUN FAILED")) || "The check stopped.").replace(/^RUN FAILED /, "Stopped "))}</div>
        ${(fc.lines || []).some((l) => /unrecognised screen/.test(l))
          ? `<p>It stopped on a screen it doesn't know, often a pop-up in Loda. Click <b>Open the phone again</b>, close any pop-up
             or warning with its <b>X</b>, check you're still logged in, then click <b>Try again</b>.</p>`
          : byHand ? `<p>Often the fix is to open the phone again and log in.</p>`
          : `<p>If the login didn't work, check the phone number and password with <b>Change login</b>.</p>`}
        <p class="faint" style="font-size:12px">Screenshots and a report were saved; you can view them under Errors after setup.</p>` : ""}
      <div class="checkbar-log" id="checkLog" style="border:1px solid var(--line-2);border-radius:6px;margin-bottom:12px">${esc((c.lines || []).filter((l) => !/screenshot \d/.test(l)).slice(-40).join("\n")) || "Starting…"}</div>
      <div class="actions">
        ${fc && fc.ok ? `<button class="btn primary" id="finish">Open Loda Tracker</button>` : ""}
        ${fc && !fc.ok ? `${byHand ? "" : `<button class="btn" id="fixLogin">Change login</button>`}<button class="btn" id="back2">Open the phone again</button><button class="btn primary" id="retry">Try again</button><button class="btn ghost" id="finishAnyway">Finish anyway</button>` : ""}
      </div>`}
  </li>`;

  $app.innerHTML = h`<div class="winbar pywebview-drag-region">${winControls()}</div><div class="setup">
    <div class="brand" style="margin-bottom:22px"><span class="brand-mark"></span>Loda Tracker</div>
    <h1>Set up</h1>
    <p class="lead">Loda doesn't send notifications, so Loda Tracker opens it in a virtual phone and reads your package statuses for you. This takes four steps.</p>
    ${s.web_supported && !c.running ? `<p><button class="btn small" id="toWeb">Use Loda's web page instead</button> <span class="faint">No Android needed.</span></p>` : ""}
    <ol class="steps-v">${card1}${card2}${card3}${card4}</ol>
  </div>`;
  bindSetup();
  const lg = document.getElementById("checkLog");
  if (lg) lg.scrollTop = lg.scrollHeight;
}

function bindSetup() {
  bindWinControls();
  const st = S.setup;
  const acc = document.getElementById("acc");
  if (acc) acc.onchange = () => { st.accepted = acc.checked; renderSetup(); };
  if (st.status.way !== "web") {
    bindVirt();
    const needVirt = st.status && (st.status.hypervisor === null || (st.status.hypervisor === false && !st.hv));
    if (S.platform === "windows" && needVirt && !st._virtWaiting) {
      st._virtWaiting = true;
      waitForVirt().finally(() => { st._virtWaiting = false; });
    }
  }
  const osl = document.getElementById("openSetupLog");
  if (osl) osl.onclick = () => api.open_setup_log();
  const ins = document.getElementById("install");
  if (ins) ins.onclick = async () => {
    const r = await api.setup_install(st.accepted);
    if (r.error) { st.progress = { error: r.error }; return renderSetup(); }
    const tick = async () => {
      st.progress = await api.setup_progress();
      if (!st.progress.running) {
        await refreshSetupStatus();
        return renderSetup();
      }
      renderSetup();
      setTimeout(tick, 800);
    };
    tick();
  };
  const on = (id, f) => { const el = document.getElementById(id); if (el) el.onclick = f; };
  on("openPhone", async () => {
    const r = await api.open_phone("store");
    st.lodaJob = { error: r.error };
    st.phoneOpened = !r.error;
    renderSetup();
    // notice when Loda appears on the phone; redraw only then, a redraw could swallow a click
    clearTimeout(st._poll);
    const poll = async () => {
      if (st.step !== 2 || S.route !== "setup" || (st.lodaJob || {}).running) return;
      const was = JSON.stringify(st.status);
      await refreshSetupStatus();
      if (st.step === 2 && was !== JSON.stringify(st.status)) renderSetup();
      st._poll = setTimeout(poll, 5000);
    };
    if (st.phoneOpened) st._poll = setTimeout(poll, 5000);
  });
  on("lodaFile", async () => {
    const r = await installLodaFile((job) => { st.lodaJob = job; renderSetup(); });
    if (r.cancelled) return;
    st.lodaJob = { error: r.error };
    await refreshSetupStatus();
    renderSetup();
  });
  on("lodaNext", async () => {
    clearTimeout(st._poll);
    st.lodaJob = null; st.step = 3; st.byHand = st.handOpened = false;
    if (st.phoneOpened) { st.phoneOpened = false; await api.close_phone(); }
    renderSetup();
  });
  on("toWeb", async () => {
    const r = await api.set_way("web");
    if (r.error) return alert(r.error);
    openSetup();
  });
  const firstCheck = async () => { st.step = st.status.way === "web" ? 2 : 4; st.firstCheck = null; await startCheckSetup(); };
  on("signIn", firstCheck);
  on("setupLogin", () => openLogin(async (l) => { st.login = l; await firstCheck(); }));
  on("fixLogin", () => openLogin(async (l) => { st.login = l; await firstCheck(); }));
  on("byHand", () => { st.byHand = true; renderSetup(); });
  on("notByHand", () => { st.byHand = false; renderSetup(); });
  on("handOpen", async () => {
    const r = await api.open_phone("loda");
    if (r.error) return alert(r.error);
    st.handOpened = true; renderSetup();
  });
  on("handDone", firstCheck);  // the check closes the phone itself
  const retry = document.getElementById("retry");
  if (retry) retry.onclick = async () => { st.firstCheck = null; await startCheckSetup(); };
  const back = document.getElementById("back2");
  if (back) back.onclick = () => { st.step = 3; st.byHand = true; st.handOpened = false; st.firstCheck = null; renderSetup(); };
  const fin = document.getElementById("finish") || document.getElementById("finishAnyway");
  if (fin) fin.onclick = async () => {
    await api.finish_setup();
    S.route = "orders";
    S.checkShown = false;
    await loadView();
    render();
  };
}

async function startCheckSetup() {
  const r = await api.run_check(false);
  if (r.error) alert(r.error);
  S.check = { running: true, lines: [], ok: null };
  renderSetup();
  pollCheck();
}
