/* The Scriptable side: files, the login, the check, showing the screens, and the widgets.
   LODA_PAGE (app/loda_page.js), PAGE_HTML (the screens), LodaCore and online.js are put above this by ios/build.js. */
const SITE = "https://wap.loda.com.kh", LIMIT = 150, LOGIN = "loda-tracker-login", MAX_LOGIN_FAILURES = 3;
const files = FileManager.local(), DIR = files.joinPath(files.documentsDirectory(), "loda-tracker");
if (!files.fileExists(DIR)) files.createDirectory(DIR, true);
const at = (name) => files.joinPath(DIR, name);
const pause = (ms) => new Promise((done) => Timer.schedule(ms, false, done));
const report = [];
const note = (line) => report.push(line);

/* ---------- data ---------- */
function load() {
  if (!files.fileExists(at("data.json"))) return LodaCore.empty();
  return Object.assign(LodaCore.empty(), JSON.parse(files.readString(at("data.json")))); // a damaged file stops here, nothing is written over it
}
/* Always on top of what is saved now: a scheduled check may have run meanwhile. */
function change(work) {
  const db = load(), result = work(db);
  if (files.fileExists(at("data.json"))) files.writeString(at("data.before.json"), files.readString(at("data.json")));
  files.writeString(at("data.json"), JSON.stringify(db));
  return result;
}
const login = () => (Keychain.contains(LOGIN) ? JSON.parse(Keychain.get(LOGIN)) : null);

async function askLogin() {
  const ask = new Alert();
  ask.title = "Your Loda login";
  ask.message = "The same phone number and password as on Loda's website. They stay in this device's Keychain and are typed only into Loda's own page.";
  ask.addTextField("Phone number", ""); ask.addSecureTextField("Password", "");
  ask.addAction("Save"); ask.addCancelAction("Not now");
  if ((await ask.present()) === -1 || !ask.textFieldValue(0).trim() || !ask.textFieldValue(1)) return;
  Keychain.set(LOGIN, JSON.stringify([ask.textFieldValue(0).trim(), ask.textFieldValue(1)]));
  change((db) => { db.settings.login_failures = 0; });
}

/* ---------- the check ---------- */
/* iOS stops drawing a page nobody sees, and Loda's panels wait for the end of their animation. This ends each one at once. */
const AWAKE = `(() => {
  const play = Animation.prototype.play;
  window.requestAnimationFrame = (f) => setTimeout(() => f(performance.now()), 16);
  window.cancelAnimationFrame = (n) => clearTimeout(n);
  Animation.prototype.play = function () {
    play.call(this);
    setTimeout(() => {
      try { this.finish(); } catch (e) { /* endless ones have no end */ }
      const f = this.onfinish;
      if (f) { this.onfinish = null; f.call(this, new Event("finish")); }
    }, 0);
  };
})();`;
/* Follows the Loda script inside Loda's page, as lodaweb.read_loda does from outside on the PC. */
const DRIVER = `(() => {
  const pause = (ms) => new Promise((ok) => setTimeout(ok, ms));
  const t = (window.__check = { running: false, step: "", tried: false, signedIn: false, result: null });
  /* Loda asks for more when its page was scrolled, but iOS doesn't tell a page nobody sees. So the page is told here,
     and if it can't work out where it was scrolled to, its own "end of the list" signal is given: once for each part. */
  let asked = "";
  async function scrolled(state) {
    for (const end of document.querySelectorAll("ion-infinite-scroll")) {
      const content = end.closest("ion-content");
      if (!content || end.closest(".ion-page-hidden")) continue;
      (content.getScrollElement ? await content.getScrollElement() : content).dispatchEvent(new Event("scroll"));
      const part = state.phase + state.count;
      if (Date.now() - state.since > 5000 && asked !== part && !end.isLoading) { asked = part; end.dispatchEvent(new CustomEvent("ionInfinite")); }
    }
  }
  async function follow(user, password, finished) {
    let state = null;
    for (const from = Date.now(); Date.now() - from < ${LIMIT * 1000};) {
      const r = __loda.next(state, { haveLogin: true, finished }), act = r.act;
      state = JSON.parse(JSON.stringify(r.state));
      if (state.loggedIn) t.signedIn = true;
      if (r.step) t.step = r.step[0];
      if (act.kind === "wait") { if (state.count && ["list", "reading messages"].includes(state.phase)) await scrolled(state); await pause(act.ms); }
      else if (act.kind === "goto") { if (location.pathname !== act.path) { history.pushState({}, "", act.path); dispatchEvent(new PopStateEvent("popstate", { state: {} })); } }
      else if (act.kind === "press") {
        if (act.name === "login") t.tried = true;
        const p = __loda.press(act.name, act.arg);
        if (p.error) return { problem: p.error };
      } else if (act.kind === "login") { if (!__loda.fill(user, password).ok) return { problem: "Loda's login page is not one this app knows" }; }
      else if (act.kind === "done") return { packages: act.packages, messages: act.messages };
      else return { problem: act.reason || "unknown step " + act.kind };
    }
    return { problem: "the check took too long" };
  }
  t.start = (user, password, finished) => {
    t.running = true; t.size = innerWidth + " x " + innerHeight;
    follow(user, password, finished).catch(() => ({ problem: "an error in Loda's page" })).then((r) => { t.result = r; t.running = false; });
  };
})();`;

/* One whole check in a page nobody sees, with Neon first and last. Saves the result, good or bad, and returns {ok, lines}. */
async function check(test) {
  await sync(8);
  const r = await readLoda(test);
  if (r.ok) await sync();
  return r;
}
async function readLoda(test) {
  const from = Date.now(), db = load(), saved = login();
  let r = null, t = { step: "open Loda" };
  try {
    if (!saved) throw new Error("no saved login. Add it under Settings");
    if (db.settings.login_failures >= MAX_LOGIN_FAILURES) throw new Error("the saved login failed 3 times, so it's no longer tried. Enter it again under Settings");
    const web = new WebView();
    await web.loadURL(SITE + "/tabs/me");
    await web.evaluateJavaScript(AWAKE + LODA_PAGE + "\n;" + DRIVER + "1", false);
    try {
      await web.evaluateJavaScript(`__check.start(${JSON.stringify(saved[0])}, ${JSON.stringify(saved[1])}, ${JSON.stringify(Object.keys(LodaCore.finished(db)))}); 1`, false);
    } catch (e) { throw new Error("Loda's page did not take the check"); } // never the words of this one: they can hold the login
    while (Date.now() - from < (LIMIT + 30) * 1000) {
      await pause(400);
      t = JSON.parse(await web.evaluateJavaScript("JSON.stringify(window.__check || {})", false));
      if (!t.running) break;
    }
    r = t.result || { problem: "Loda's page did not answer" };
  } catch (e) { r = { problem: String(e.message || e).slice(0, 200) }; }
  const took = ((Date.now() - from) / 1000).toFixed(1);
  return change((now) => {
    if (t.signedIn) now.settings.login_failures = 0;
    else if (t.tried) now.settings.login_failures = (now.settings.login_failures || 0) + 1;
    if (r.problem) {
      LodaCore.addError(now, r.problem, t.step, `stopped at: ${t.step}\nreason: ${r.problem}\nafter: ${took} s\npage: ${t.size || "none"}\n${Device.model()} ${Device.systemVersion()}`);
      note(`check: stopped after ${took} s at '${t.step.replace(/ of \S+$/, "")}': ${r.problem.replace(/[A-Z0-9]*\d[A-Z0-9]{5,}/gi, "(number)")}`);
      return { ok: false, running: false, size: t.size, lines: [`RUN FAILED at ${t.step}: ${r.problem}`] };
    }
    const n = LodaCore.saveCheck(now, r.packages, r.messages);
    note(`check: OK, ${r.packages.length} packages, ${took} s`);
    return { ok: true, running: false, lines: Array(n).fill("[CHANGED]") };
  });
}

/* ---------- the screens ---------- */
let reply = 0;
const NEON_SITE = "https://console.neon.tech/", VERCEL_SITE = "https://vercel.com/account/tokens";
const snapshot = (db) => LodaCore.copy({ orders: db.orders, tags: db.tags, errors: db.errors });
function connectors(db) {
  const v = db.vercel, n = db.neon || {}, on = connected();
  let host = null;
  try { host = on ? savedDsn().host : null; } catch (e) { /* shown as not up to date */ }
  return { neon: { supported: true, connected: on, host, backed_up_at: n.backed_up_at || null, pending: false, busy: false, error: on ? n.error || null : null },
    vercel: { connected: !!v, url: v ? v.url : null, outdated: !!v && v.page !== PAGE_VERSION } };
}
function writePage(db, extra) {
  const saved = login();
  const { synced, neon, ...own } = db;
  const all = { db: own, reply, connectors: connectors(db), login: { saved: !!saved, user: saved ? "•••" + saved[0].slice(-3) : "" }, version: VERSION, ...extra };
  files.writeString(at("index.html"), PAGE_HTML.replace("/*STATE*/", () => `window.LODA_STATE = ${JSON.stringify(all).replace(/</g, "\\u003c")};`));
}

/* The page works on its own copy of the data. Checks, other devices and the person can all change things meanwhile, so what
   the page sends is put together with what is saved, compared with what the page last knew (`knows`). */
async function show() {
  const web = new WebView(), heard = { hello: 0, got: 0 }, sent = {};
  let again = "", working = null, closed = false, knows = null, asked = 0, unsaved = false;
  const keep = (page) => {
    change((db) => {
      const from = knows || snapshot(db);
      Object.assign(db, LodaCore.combine(from, page, db));
      const old = new Set(from.errors.map((e) => e.id));
      db.errors = [...db.errors.filter((e) => !old.has(e.id)), ...page.errors];
      const { login_failures, last_shortcut } = db.settings;
      db.settings = { ...page.settings, login_failures, last_shortcut };
    });
    knows = LodaCore.copy({ orders: page.orders, tags: page.tags, errors: page.errors });
  };
  const seen = (n) => { if (sent[n]) knows = sent[n]; };
  const stale = () => !LodaCore.same(knows, snapshot(load()));
  /* Everything new, to a page that is showing. `loud`: someone waits for this, so try three ways until one arrives. */
  let queue = Promise.resolve();
  const deliver = (extra, loud) => (queue = queue.then(async () => {
    if (closed) return;
    const db = load(), n = ++reply, arrived = async (what, ms) => { const before = heard.hello; for (let i = 0; i < ms / 100 && !closed; i++) { if (what === "got" ? heard.got >= n : heard.hello > before) return true; await pause(100); } return false; };
    sent[n] = snapshot(db);
    const data = `window.lodaReply(${JSON.stringify({ n, latest: db.latest, orders: db.orders, tags: db.tags, errors: db.errors, settings: db.settings, connectors: connectors(db), ...extra })});`;
    files.writeString(at("reply.js"), data);
    if (await arrived("got", 4000)) return note("answer to the page: through the file");
    if (closed || !loud) return;
    writePage(db, extra);
    web.loadFile(at("index.html")).catch(() => {});
    if (await arrived("hello", 7000)) return note("answer to the page: by opening it again");
    if (closed) return;
    await web.evaluateJavaScript(data + "1", false).catch(() => {});
    note(`answer to the page: ${(await arrived("got", 3000)) ? "directly" : "did not arrive"}`);
  }).catch((e) => note(`answer: ${String(e.message || e).slice(0, 80)}`)));
  /* a moment after the last change, so a burst of edits is saved once */
  async function saveOnline() {
    unsaved = true;
    const mine = ++asked;
    await pause(2500);
    if (mine !== asked || closed || working) return;
    unsaved = false;
    if (connected()) { await sync(); await deliver({}); } else if (stale()) await deliver({});
  }
  web.shouldAllowRequest = (request) => {
    const m = /^https:\/\/loda-tracker\.invalid\/(\w+)\?(.*)$/.exec(request.url);
    if (!m) return true;
    try {
      const data = JSON.parse(decodeURIComponent(m[2]));
      if (m[1] === "hello") { heard.hello += 1; seen(data.n); note(`page: ${data.width} x ${data.height}, ${data.scheme}, top ${data.inset}`); }
      else if (m[1] === "got") { heard.got = data; seen(data); }
      else if (m[1] === "save") { keep(data); note("saved a change"); saveOnline(); }
      else if (["login", "preview"].includes(m[1])) again = m[1];
      else if (m[1] === "look") saveOnline();
      else if (m[1] === "copy") Pasteboard.copy(String(data));
      else if (m[1] === "open") Safari.open(data === "neon" ? NEON_SITE : VERCEL_SITE);
      else if (m[1] === "forget") Keychain.contains(LOGIN) && Keychain.remove(LOGIN);
      else if (m[1] === "call" && ONLINE[data.name]) online(data.name, data.args || []).then((result) => deliver({ call: { id: data.id, name: data.name, result } }, true));
      else if (m[1] === "check" && !working) { working = check(data.test).then((result) => deliver({ check: result }, true)).catch((e) => note(`check: ${String(e.message || e).slice(0, 120)}`)).then(() => { working = null; if (unsaved) saveOnline(); }); }
    } catch (e) { note(`message '${m[1]}': ${String(e.message || e).slice(0, 80)}`); }
    return false;
  };
  if (files.fileExists(at("reply.js"))) files.remove(at("reply.js"));
  const db = load();
  knows = sent[reply] = snapshot(db);
  writePage(db, {});
  await web.loadFile(at("index.html"));
  await web.present(true);
  closed = true;
  if (!heard.hello) note("page to script: nothing arrived while it was open");
  try { // it is closed now, so it can be asked: for changes that did not arrive
    const page = JSON.parse(await web.evaluateJavaScript("JSON.stringify(window.LODA_DIRTY ? { orders: db.orders, tags: db.tags, settings: db.settings, errors: db.errors } : null)", false));
    if (page && !heard.hello) { keep(page); unsaved = true; note("changes saved at closing"); }
  } catch (e) { note(`after closing: ${String(e.message || e).slice(0, 80)}`); }
  if (working) await working;
  if (unsaved) await sync();
  await line; // whatever was asked for last
  return again;
}

/* ---------- widgets ---------- */
const REFRESH = "Refresh Loda", REFRESH_URL = `shortcuts://run-shortcut?name=${encodeURIComponent(REFRESH)}`; // a shortcut the person makes once, see screens.js
const GROUPS = { ready: ["Ready", "#4fc489", "#18794e"], way: ["Coming", "#5e9ff0", "#2563b8"], outside: ["Waiting", "#a68bf0", "#6d4fc9"] };
const STAGE_COLORS = { china: ["#a68bf0", "#6d4fc9"], transit: ["#5e9ff0", "#2563b8"], arrived: ["#e3c14b", "#8a6d00"], ready: ["#4fc489", "#18794e"], picked: ["#8d8a84", "#79756d"] };
const LISTS = { ready: "ready", coming: "way", waiting: "outside" };
const day = (t) => { const [y, m, d] = t.slice(0, 10).split("-").map(Number); return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" }); };
function side(i, group) {
  if (group === "outside") return i.name ? `ends in ${i.no.slice(-4)}` : "";
  const soon = LodaPickup.expected(i, undefined, "en-US");
  if (group === "way" && soon) return soon.day;
  if (group === "way" && i.stage !== "transit") return i.stage === "arrived" ? "In Cambodia" : "In China";
  const t = i.ready_since || (i.latest && i.latest.time);
  return t ? day(t) : "";
}
/* A tag's own colour behind white text, darkened as in app.js. */
function solid(color) {
  const rgb = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16)), line = (x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4);
  let k = 100;
  while (1.05 / (rgb.reduce((n, v, i) => n + line((v * k) / 25500) * [0.2126, 0.7152, 0.0722][i], 0) + 0.05) < 4.5) k -= 1;
  return "#" + rgb.map((v) => Math.round((v * k) / 100).toString(16).padStart(2, "0")).join("");
}
function widget(parameter, family) {
  const db = load(), items = LodaCore.view(db).items, light = db.settings.theme === "light", small = family === "small", big = family === "large" || family === "extraLarge";
  const [card, ink, soft, rule] = (light ? ["#ffffff", "#1c1b19", "#6b675f", "#e4e1db"] : ["#1d1d1b", "#ecebe7", "#a19d95", "#31302d"]).map((c) => new Color(c));
  const color = (g) => new Color(GROUPS[g][light ? 2 : 1]), inGroup = (g) => items.filter((i) => LodaCore.groupOf(i) === g);
  const text = (stack, words, size, c, bold) => { const t = stack.addText(words); t.font = bold ? Font.semiboldSystemFont(size) : Font.systemFont(size); t.textColor = c; t.lineLimit = 1; t.minimumScaleFactor = 0.7; return t; };
  const divider = (stack, w, h) => { const s = stack.addStack(); s.size = new Size(w, h); s.backgroundColor = rule; if (!w) s.addSpacer(); };
  const wanted = String(parameter || "").trim().toLowerCase(), w = new ListWidget(), group = LISTS[wanted];
  /* the five stages: those reached in the colour of the last one, and Ready always green */
  const steps = (stack, i, high, names) => {
    const { at } = LodaPickup.stages(i), green = new Color(STAGE_COLORS.ready[light ? 1 : 0]), reached = new Color(STAGE_COLORS[i.stage][light ? 1 : 0]);
    const row = stack.addStack();
    LodaPickup.NAMES.forEach((name, n) => {
      if (n) row.addSpacer(3);
      const column = row.addStack(); column.layoutVertically();
      const bar = column.addStack(); bar.size = new Size(0, high); bar.cornerRadius = high / 2; bar.addSpacer();
      if (n < at) bar.backgroundColor = reached;
      else if (n === 3) { bar.borderColor = green; bar.borderWidth = 1; }
      else bar.backgroundColor = new Color(light ? "#cfcbc3" : "#45433f");
      if (names) { column.addSpacer(4); const label = column.addStack(); text(label, name, 10, n === 3 ? green : n === at - 1 ? ink : soft); label.addSpacer(); }
    });
  };
  const chipOf = (row, i) => {
    row.addSpacer(6);
    const chip = row.addStack(); chip.backgroundColor = new Color(solid(db.tags[i.tags[0]].color)); chip.cornerRadius = 4; chip.setPadding(2, 6, 2, 6);
    text(chip, db.tags[i.tags[0]].name, 10, new Color("#ffffff"), true);
  };
  w.backgroundColor = card;
  w.setPadding(...(small ? [12, 10, 12, 10] : [14, 16, 12, 16]));
  w.refreshAfterDate = new Date(Date.now() + 30 * 60 * 1000); // iOS decides the real moment
  w.url = URLScheme.forRunningScript();
  if (!db.latest.checked_at && !items.length) {
    w.addSpacer(); text(w, "Loda Tracker", 14, ink, true); w.addSpacer(4); text(w, "Tap to open it and run the first check", 12, soft).lineLimit = 3; w.addSpacer();
    return w;
  }
  const rows = (mine, g, fits, bars) => {
    for (const i of mine.slice(0, fits)) {
      w.addSpacer(7);
      const row = w.addStack(); row.centerAlignContent();
      text(row, i.name || "Unnamed package", 13, ink, true);
      if (!small && i.tags.length) {
        chipOf(row, i);
        if (i.tags.length > 1) { row.addSpacer(4); text(row, `+${i.tags.length - 1}`, 10, soft); }
      }
      row.addSpacer();
      if (!small) text(row, side(i, g), 12, soft);
      if (bars) { w.addSpacer(6); steps(w, i, 5); w.addSpacer(3); }
    }
  };
  const heading = (g, mine, fits, refresh) => {
    const head = w.addStack(); head.centerAlignContent();
    text(head, String(mine.length), 22, color(g), true); head.addSpacer(7); text(head, GROUPS[g][0], 13, soft); head.addSpacer();
    if (mine.length > fits) text(head, `+${mine.length - fits} more`, 12, soft);
    if (refresh) { head.addSpacer(10); refreshButton(head); }
    w.addSpacer(8); divider(w, 0, 1); w.addSpacer(2);
  };
  const refreshButton = (stack) => { // small widgets can only be one big button, so not there
    if (small) return;
    const b = stack.addStack(); b.url = REFRESH_URL; b.setPadding(3, 6, 3, 0);
    const image = b.addImage(SFSymbol.named("arrow.clockwise").image); image.imageSize = new Size(15, 15); image.tintColor = soft;
  };
  const numbers = () => {
    const row = w.addStack(); row.centerAlignContent(); row.addSpacer();
    Object.keys(GROUPS).forEach((g, n) => {
      if (n) divider(row, 1, small ? 40 : 56);
      const column = row.addStack(); column.layoutVertically(); column.size = new Size(small ? 42 : 94, 0);
      for (const [words, size, c, bold] of [[String(inGroup(g).length), small ? 26 : 36, color(g), true], [GROUPS[g][0], small ? 10 : 13, soft, false]]) {
        const middle = column.addStack(); middle.addSpacer(); text(middle, words, size, c, bold); middle.addSpacer();
      }
    });
    row.addSpacer();
  };
  const footer = () => { // when this was checked, and the refresh button
    const row = w.addStack(); row.centerAlignContent();
    const t = db.latest.checked_at, same = t && t.slice(0, 10) === LodaCore.now().slice(0, 10);
    text(row, !t ? "Not checked yet" : `Checked ${same ? new Date(t).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }) : day(t)}`, small ? 10 : 11, soft);
    row.addSpacer(); refreshButton(row);
  };
  if (wanted && !group) { // one package: the next one to pick up, or the one whose name or number has these words
    const known = LodaPickup.next(items), i = wanted === "next" ? known[0]
      : [...known, ...items].find((x) => LodaPickup.stages(x) && (x.name.toLowerCase().includes(wanted) || x.no.toLowerCase().includes(wanted)));
    if (!i) {
      w.addSpacer(); text(w, wanted === "next" ? "Nothing to pick up" : "Package not found", 14, ink, true); w.addSpacer(4);
      text(w, wanted === "next" ? "The next package shows here by itself" : "As Parameter, type next, or part of a package's name", 12, soft).lineLimit = 3; w.addSpacer();
      return w;
    }
    const soon = LodaPickup.expected(i, undefined, "en-US"), left = LodaPickup.stages(i).left, label = { china: "In China", transit: "On the way", arrived: "In Cambodia", ready: "Ready for pickup", picked: "Picked up" }[i.stage];
    const about = soon && soon.time.startsWith("about");
    const head = w.addStack(); head.centerAlignContent();
    text(head, i.name || "Unnamed package", 14, ink, true);
    if (!small && i.tags.length) chipOf(head, i);
    head.addSpacer(); refreshButton(head);
    w.addSpacer(small ? 8 : 6);
    const ready = small && i.stage === "ready";
    text(w, ready ? "Ready" : !soon ? label : small ? soon.day : about ? soon.line : soon.day, small ? 18 : 20, i.stage === "ready" ? new Color(STAGE_COLORS.ready[light ? 1 : 0]) : ink, true);
    w.addSpacer(2);
    text(w, ready ? "for pickup" : i.stage === "picked" ? day(i.latest ? i.latest.time : i.changed_at) : !soon ? left : small && about ? soon.time : soon.time && !about ? "Waiting for Loda's message" : small ? (soon.guess ? "a guess" : left) : soon.guess ? `${left}, date is a guess` : left, 12, soft);
    w.addSpacer(); steps(w, i, 6, !small);
    if (small) { w.addSpacer(6); text(w, left, 11, soft); }
    return w;
  }
  if (group) {
    const mine = inGroup(group), bars = group === "way" && !small, fits = bars ? (big ? 6 : 2) : big ? 10 : 3;
    heading(group, mine, fits, true);
    if (!mine.length) { w.addSpacer(8); text(w, "Nothing here right now", 13, soft); }
    rows(mine, group, fits, bars);
    w.addSpacer();
  } else if (big) { // everything in one: the numbers, then what is ready and what is coming
    numbers(); w.addSpacer(12);
    const ready = inGroup("ready"), way = inGroup("way"), first = Math.min(ready.length, way.length > 2 ? 2 : 5 - way.length), second = 5 - first;
    if (ready.length) { heading("ready", ready, first); rows(ready, "ready", first); w.addSpacer(12); }
    if (way.length) { heading("way", way, second); rows(way, "way", second); }
    w.addSpacer(); footer();
  } else { w.addSpacer(); numbers(); w.addSpacer(); footer(); }
  return w;
}

async function preview() {
  for (;;) {
    const ask = new Alert();
    ask.title = "Widgets";
    for (const words of ["The three numbers", "Everything (large)", "Ready list", "Coming list", "Waiting list", "Next package"]) ask.addAction(words);
    ask.addCancelAction("Back to Loda Tracker");
    const n = await ask.present();
    if (n === -1) return;
    await widget(["", "", "ready", "coming", "waiting", "next"][n], n === 1 ? "large" : "medium")[n === 1 ? "presentLarge" : "presentMedium"]();
  }
}

/* ---------- start ---------- */
if (config.runsInWidget) {
  await pull(8); // what the PC or phone found meanwhile
  Script.setWidget(widget(args.widgetParameter, config.widgetFamily));
}
else if (config.runsInApp) {
  if (!login()) await askLogin();
  await sync(6);
  for (let next; (next = await show());) await { login: askLogin, preview }[next]();
  files.writeString(at("report.txt"), `${Device.model()} ${Device.systemVersion()}\n${report.join("\n")}`); // only to look into problems
} else {
  const r = await check(false); // from Shortcuts, at a check time
  change((db) => { db.settings.last_shortcut = { at: LodaCore.now(), ok: r.ok }; });
  const counts = LodaCore.view(load()).items.map(LodaCore.groupOf), many = (g) => counts.filter((x) => x === g).length;
  Script.setShortcutOutput(r.ok ? `${many("ready")} ready, ${many("way")} coming, ${many("outside")} waiting` : `${r.lines[0].replace(/^RUN FAILED at /, "Check stopped at ")} (page ${r.size || "none"})`);
}
Script.complete();
