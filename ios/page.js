/* In the page: pywebview.api, as app.js knows it from the PC. The page keeps its own copy of the data and tells the
   script about every change. A script can't talk to a page that is showing (it goes blank), so:
   page to script: a link the script sees and refuses, so nothing is really opened;
   script to page: a small file next to this page, or this page again with newer data. */
"use strict";
window.LODA_PHONE = true;
window.Native = { theme() {} };
const db = window.LODA_STATE.db;
const Script = (() => {
  let heard = false, frame = null;
  const queue = [];
  const go = (kind, data) => {
    const url = `https://loda-tracker.invalid/${kind}?${encodeURIComponent(JSON.stringify(data === undefined ? null : data))}`;
    if (Script.main) location.href = url;
    else { if (!frame) { frame = document.createElement("iframe"); frame.style.display = "none"; document.documentElement.append(frame); } frame.src = url; }
  };
  setInterval(() => { if (queue.length) go(...queue.shift()); }, 60);
  return { main: false, tell: (kind, data) => queue.push([kind, data]), get heard() { return heard; }, set heard(v) { heard = v; } };
})();
const saved = () => { window.LODA_DIRTY = true; Script.tell("save", { orders: db.orders, tags: db.tags, settings: db.settings, errors: db.errors }); };

/* answers arrive as window.lodaReply(...) from the file reply.js */
let checking = window.LODA_STATE.check || { running: false, lines: [], ok: null }, lastReply = window.LODA_STATE.reply || 0;
window.lodaReply = (r) => {
  if (r.n <= lastReply) return;
  lastReply = r.n;
  Script.heard = true;
  Script.tell("got", r.n);
  const news = !LodaCore.same([db.orders, db.tags, db.latest], [r.orders, r.tags, r.latest]);
  Object.assign(db, { latest: r.latest, orders: r.orders, tags: r.tags, errors: r.errors });
  db.settings.login_failures = r.settings.login_failures;
  if (r.call) db.settings.theme = r.settings.theme; // a restored copy can bring its own
  window.LODA_STATE.connectors = r.connectors;
  if (r.check) checking = r.check;
  if (r.call && calls[r.call.id]) { calls[r.call.id](r.call.result); delete calls[r.call.id]; }
  if (news) { taken += 1; if (typeof S !== "undefined" && S.view) showTaken(); }
};
setInterval(() => {
  if (!location.protocol.startsWith("file") && !window.LODA_STATE.poll) return;
  const s = document.createElement("script");
  s.src = `reply.js?${Date.now()}`;
  s.onload = s.onerror = () => s.remove();
  document.head.append(s);
}, 700);

let taken = 0;
const connectors = () => { const c = window.LODA_STATE.connectors; return { neon: { ...c.neon, taken }, vercel: c.vercel }; };
/* Neon and Vercel: the script does it (online.js) and answers later. */
const calls = {};
const ask = (name) => (...args) => new Promise((done) => {
  const id = `${name} ${Date.now()} ${Math.random()}`;
  calls[id] = done;
  Script.tell("call", { id, name, args });
  setTimeout(() => { if (calls[id]) { delete calls[id]; done({ error: "Scriptable didn't answer. Close this page, open it again and look whether it worked." }); } }, 420000);
});
const API = {
  boot: () => ({ setup_done: true, theme: db.settings.theme, platform: "ios" }),
  get_view: () => Object.assign(LodaCore.view(db), { settings: { keep_errors: 20, retries: 0, ...db.settings }, schedule: { times: [], open_at_login: false },
    login: { supported: true, saved: window.LODA_STATE.login.saved, user: window.LODA_STATE.login.user }, loda: { update: false, job: {} }, connectors: connectors(),
    way: "web", web_supported: true, version: window.LODA_STATE.version }),
  check_progress: () => checking,
  run_check: (test) => {
    if (checking.running) return { error: "A check is already running." };
    checking = { running: true, lines: ["STEP 1: open Loda  (expecting: -)"], ok: null };
    Script.tell("check", { test });
    setTimeout(() => { if (checking.running) checking = { running: false, ok: false, lines: ["RUN FAILED : no answer from Scriptable. Close this page and run the script again."] }; }, 200000);
    return { ok: true };
  },
  save_order: (no, name, tags, old) => { const r = LodaCore.saveOrder(db, no, name, tags, old); if (r.ok) saved(); return r; },
  delete_order: (no) => { delete db.orders[no]; saved(); return { ok: true }; },
  rename_tag: (i, name) => { const r = LodaCore.renameTag(db, i, name); if (r.ok) saved(); return r; },
  set_tag_color: (i, color) => { const r = LodaCore.setTagColor(db, i, color); if (r.ok) saved(); return r; },
  save_settings: (s) => { Object.assign(db.settings, s); saved(); return db.settings; },
  save_filter: (f) => { db.settings.filter = f; saved(); return { ok: true }; },
  list_errors: () => db.errors,
  get_error: (id) => ({ id, report: (db.errors.find((e) => e.id === id) || {}).report || "", shots: [] }),
  mark_errors_seen: () => { if (db.errors.some((e) => !e.seen)) { db.errors.forEach((e) => (e.seen = true)); saved(); } return { ok: true }; },
  remove_errors: (ids) => { db.errors = db.errors.filter((e) => !ids.includes(e.id)); saved(); return { ok: true }; },
  clear_login: () => { window.LODA_STATE.login = { saved: false, user: "" }; Script.tell("forget"); return { supported: true, saved: false, user: "" }; },
  login_info: () => ({ supported: true, ...window.LODA_STATE.login }),
  phone_state: () => ({ open: false, opening: false }),
  connectors_state: connectors, look_online: () => { if (window.LODA_STATE.connectors.neon.connected) Script.tell("look"); return taken; }, errors_over: () => 0,
  open_site: (name) => { Script.tell("open", name); return { ok: true }; },
  ...Object.fromEntries(["neon_connect", "neon_cancel", "neon_disconnect", "vercel_connect", "vercel_update", "vercel_disconnect", "list_shares", "add_share", "end_share"].map((name) => [name, ask(name)])),
};
window.pywebview = { api: new Proxy({}, { get: (_, name) => async (...args) => {
  if (!API[name]) throw new Error(`not on the iPad yet: ${String(name)}`);
  return JSON.parse(JSON.stringify((await API[name](...args)) ?? null));
} }) };

/* Scriptable's page has no pop-up windows of its own: a line at the bottom, and tapping twice instead of a question. */
function toast(words, ms) {
  document.querySelectorAll(".toast").forEach((e) => e.remove());
  const e = document.createElement("div");
  e.className = "toast"; e.textContent = words;
  document.body.append(e);
  setTimeout(() => e.remove(), ms || 3500);
}
window.alert = (words) => toast(words);
let asked = "", askedAt = 0;
window.confirm = (words) => {
  if (asked === words && Date.now() - askedAt < 5000) { asked = ""; return true; }
  asked = words; askedAt = Date.now();
  toast(words.split("\n")[0] + " Tap again to confirm.", 5000);
  return false;
};
