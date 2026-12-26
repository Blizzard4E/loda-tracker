/* The Loda script: runs inside Loda's own web page and decides every step of a check.

   It knows nothing about Windows or Android. A shell (see lodaweb.py) adds it to each page before
   the page's own scripts, opens /tabs/me, then repeats: ask __loda.next(state, input), starting with
   state null, and do the one thing it says.

     next() returns {state, log, step, act}. `state` is plain JSON the shell hands back next time, so a
     check survives a page load. `act` is one of
       {kind: "wait", ms}             ask again after that time
       {kind: "goto", path}           load that page of Loda's site, then ask again
       {kind: "press", name, arg, label}   take a screenshot, call __loda.press(name, arg), ask again
       {kind: "login"}                call __loda.fill(user, password), ask again
       {kind: "done", packages, messages}
       {kind: "stop", reason}         something unexpected: end the check

   It only reads answers the page itself asked for. It never sends, repeats or changes a request, and
   never looks at headers, keys or tokens. */
(function () {
  "use strict";
  if (window.top !== window || window.__loda) return;

  const ME = "/tabs/me", LIST = "/express-module/my-package", MESSAGES = "/express-module/service";
  const NOT_RECEIVED = "Waiting for storage"; // not at Loda's warehouse yet, so there is no tracking
  const PICKUP_TYPE = "3", MAX_MESSAGE_PAGES = 15;

  /* ---------- what the page receives ---------- */
  const got = { list: [], trace: [], notice: [], login: [], renewal: [] };
  /* An answer with this code means the session is too old. The page then renews it by itself. */
  const EXPIRED = "400.152.1";
  let expired = 0, renewing = 0;
  const WANTED = [
    ["list", /\/orders\/api\/TransportPackage\/$/],
    ["trace", /\/orders\/api\/ExpressTraces\/?$/],
    ["notice", /\/user\/api\/CustomerNotification\/$/],
    ["login", /\/auth\/api\/Login\/$/],
    ["renewal", /\/auth\/api\/RefreshToken\/?$/],
  ];
  const text = (v) => (v === null || v === undefined ? "" : String(v)).replace(/\s+/g, " ").trim();
  const stamp = (v, length) => text(v).replace("T", " ").slice(0, length); // "2025-01-02T03:04:05.67" -> "2025-01-02 03:04:05"
  const unset = (v) => v === null || v === "" || v === "0";
  const dayFromNow = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return d.getTime(); };

  /* Loda's page always asks for a range of dates: from a month ago until today. */
  function unfiltered(q) {
    const start = q.get("start_date"), end = q.get("end_date");
    return ["statu_id", "combine_statu_id", "freight_type_id", "source_type_id", "express_no"].every((k) => unset(q.get(k)))
      && (!start || Date.parse(start) <= dayFromNow(-27)) && (!end || Date.parse(end) >= dayFromNow(-2));
  }

  const plain = (html) => text(new DOMParser().parseFromString(String(html || ""), "text/html").body.textContent);

  /* Only the fields named here are kept; the rest of an answer is dropped at once. */
  const READ = {
    list: (q, b) => ({
      page: Number(q.get("page_index")), unfiltered: unfiltered(q), total: b.TotalRecordsCount,
      items: (b.TransportPackageList || []).map((p) => ({ no: text(p.ExpressNo), state: text(p.TransportPackageStatus), record_time: stamp(p.ModifiedOn, 16) })),
    }),
    trace: (q, b) => ({
      no: q.get("ExpressNo"),
      steps: (b.Trace || []).slice().sort((x, y) => x.Sort - y.Sort).map((t) => {
        const step = { time: stamp(t.OperationTime, 19), event: text(t.NodeTypeName), place: text(t.WarehouseName).replace(/^[:\s]+/, "") || null };
        // every step has the box number; Loda shows it only on the steps that have it in their text
        if (text(t.BoxSerialNo) && text(t.Description).includes(text(t.BoxSerialNo))) {
          step.shipment = text(t.BoxSerialNo);
          step.transport = text(t.FreightName) || null;
        }
        return step;
      }),
    }),
    notice: (q, b) => q.get("typeId") !== PICKUP_TYPE ? null : {
      page: Number(q.get("PageIndex")), size: Number(q.get("PageSIze") || q.get("PageSize")) || 20,
      items: (b.Notices || []).map((n) => [plain(n.Message), stamp(n.CreatedOn, 19)]),
    },
    renewal: () => ({}),
    login: (q, b) => ({ refused: !!b.ErrCode, verify: b.IsNeedVerify === true }),
  };

  function keep(kind, url, ok, body) {
    const q = url.searchParams;
    let r = null;
    if (kind === "renewal") renewing -= 1;
    else if (body && body.ErrCode === EXPIRED) { expired += 1; return; }
    if (!ok || !body || body.IsError === true) {
      if (kind === "notice" && q.get("typeId") !== PICKUP_TYPE) return;
      r = { failed: true, why: text(body && body.ErrMsg).slice(0, 200), no: q.get("ExpressNo"), refused: kind === "login" && !!body };
    } else {
      r = READ[kind](q, body);
    }
    if (r) got[kind].push(r);
  }

  const pageFetch = window.fetch;
  window.fetch = function (input) {
    const answer = pageFetch.apply(this, arguments);
    try {
      const url = new URL(typeof input === "string" ? input : input.url || String(input), location.href);
      const wanted = WANTED.find((w) => w[1].test(url.pathname));
      if (wanted) {
        if (wanted[0] === "renewal") renewing += 1;
        answer.then((r) => r.clone().json().then((b) => [r.ok, b])).catch(() => [false, null])
          .then(([ok, b]) => keep(wanted[0], url, ok, b));
      }
    } catch (e) { /* the page's own request must never suffer from this */ }
    return answer;
  };

  /* ---------- what the page shows ---------- */
  const all = (selector, inside) => Array.from((inside || document).querySelectorAll(selector));
  const shown = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== "hidden"; };
  const is = (e, words) => text(e.textContent) === words;
  const field = (name) => all(`app-login ion-input[formcontrolname="${name}"] input`)[0];
  const form = () => all("app-login form").find(shown);
  const tracking = () => all("ion-modal.show-modal").filter((m) => m.querySelector("app-express-traces"));

  function overlay() {
    const open = all("ion-alert, ion-popover, ion-action-sheet, ion-modal.show-modal")
      .filter((o) => !o.classList.contains("overlay-hidden") && shown(o) && !o.querySelector("app-login, app-express-traces"));
    if (!open.length) return null;
    return { known: open.length === 1 && open[0].matches("ion-alert") && /Enable Notifications/.test(open[0].textContent), words: text(open[0].textContent).slice(0, 80) };
  }

  /* ---------- the only things this script can press ---------- */
  const PRESS = {
    "open login": () => all("app-me-header ion-button").filter((b) => shown(b) && is(b, "Login")),
    "login": () => all("app-login form ion-button[type=submit]").filter((b) => shown(b) && is(b, "Login") && !b.disabled),
    "view tracking": (no) => all("ion-card.packageList").filter((c) => numbers(c).join() === no)
      .flatMap((c) => all("ion-button", c).filter((b) => is(b, "View tracking") && b.closest("ion-card.packageList") === c)),
    "close tracking": tracking,
    "pickup messages": () => all(".message_type .message").filter((m) => all(".name", m).some((n) => is(n, "Pick Up Message"))),
    "cancel notifications": () => all("ion-alert").filter((a) => /Enable Notifications/.test(a.textContent))
      .flatMap((a) => all("button", a).filter((b) => is(b, "Cancel") || is(b, "取消"))),
  };
  /* the tracking numbers written on one card: exactly one, or it is not the card it seems */
  const numbers = (card) => all("div", card).filter((d) => !d.children.length).map((d) => (/^NO:\s*(\S+)$/.exec(text(d.textContent)) || [])[1]).filter(Boolean);

  function target(name, arg) {
    const found = Object.prototype.hasOwnProperty.call(PRESS, name) ? PRESS[name](arg) : [];
    return found.length === 1 ? found[0] : null;
  }

  function press(name, arg) {
    const e = target(name, arg);
    if (!e) return { error: `could not find exactly one '${name}' to press${arg ? " for " + arg : ""}` };
    if (name === "close tracking") e.dismiss(); // a sheet without a close button
    else e.click();
    return { ok: true };
  }

  function fill(user, password) {
    const put = (input, value) => {
      if (!input) return false;
      input.focus();
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
      input.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
      input.blur();
      return true;
    };
    return { ok: !!form() && put(field("userName"), user) && put(field("userPwd"), password) };
  }

  /* ---------- the check, one decision at a time ---------- */
  const wait = (ms) => ({ kind: "wait", ms: ms || 250 });
  const stop = (reason) => ({ kind: "stop", reason });

  function next(state, input) {
    const s = state || { phase: "me", since: Date.now(), presses: {} };
    const out = { state: s, log: [], step: null, act: null };
    const say = (line) => out.log.push(line);
    const waited = () => Date.now() - s.since;
    const enter = (phase, step, expect) => { s.phase = phase; s.since = Date.now(); if (step) out.step = [step, expect]; };
    const pressing = (name, arg, label) => {
      const e = target(name, arg);
      if (e && e.scrollIntoView && name === "view tracking") e.scrollIntoView({ block: "center" });
      return { kind: "press", name, arg: arg || null, label: label || name };
    };
    const ctx = { s, input: input || {}, say, waited, enter, pressing };
    out.act = PHASES[s.phase] ? PHASES[s.phase](ctx) : stop(`unknown phase ${s.phase}`);
    if (out.act.kind === "stop" && s.soft) { // pickup messages are extra: without them the check still counts
      say(`  Pickup messages unavailable (${out.act.reason}). Keeping previous confirmations.`);
      out.act = { kind: "done", packages: s.packages, messages: null };
    }
    return out;
  }

  /* Things that can come up on any page. Returns what to do about them, or null. */
  function interruptions(c) {
    const { s, say, enter, pressing } = c;
    const o = overlay();
    if (o && o.known) {
      s.notice = (s.notice || 0) + 1;
      if (s.notice > 20) return stop("Loda's notification question did not close");
      if (s.notice % 7 === 1) return pressing("cancel notifications");
      return wait();
    }
    if (o) {
      s.odd = s.odd || Date.now();
      return Date.now() - s.odd > 5000 ? stop(`a pop-up this app doesn't know ("${o.words}")`) : wait();
    }
    s.odd = null;
    if (renewing) return c.waited() > 30000 ? stop("Loda did not finish renewing the session") : wait();
    if (form() && !["login", "signing in"].includes(s.phase)) {
      if (s.filled) return stop("Loda asked for the login again after signing in");
      say("  Loda is signed out");
      enter("login", "sign in with the saved login", "the logged-in Me page");
      return wait(500);
    }
    return null;
  }

  function elsewhere(c, path) {
    if (location.pathname === path) return null;
    if (location.pathname === ME && !c.s.filled) { c.enter("me"); c.s.seen = null; return wait(); } // signed out: start there
    return c.waited() > 15000 ? stop(`Loda opened ${location.pathname} instead of ${path}`) : wait();
  }

  function newList() {
    const pages = got.list;
    if (pages.some((p) => p.failed)) return { stop: `Loda could not load the package list${pages.find((p) => p.failed).why ? ": " + pages.find((p) => p.failed).why : ""}` };
    if (pages.some((p) => !p.unfiltered)) return { stop: "the package list was filtered, so it can't be used as the full list" };
    if (pages.some((p) => !Number.isInteger(p.total))) return { stop: "Loda's package list had no total" };
    const found = new Map();
    for (const p of pages) for (const i of p.items) found.set(i.no, i);
    const items = Array.from(found.values());
    if (items.some((i) => !i.no || !i.state || !/^\d{4}-\d\d-\d\d \d\d:\d\d$/.test(i.record_time))) return { stop: "a package in Loda's list is missing its number, state or time" };
    return { items, total: pages[pages.length - 1].total, ended: pages[pages.length - 1].items.length === 0 };
  }

  const PHASES = {
    me(c) {
      const { s, input, waited, enter, pressing, say } = c;
      const stopped = interruptions(c);
      if (stopped) return stopped;
      const away = elsewhere(c, ME);
      if (away) return away;
      const head = all("app-me-header").find(shown);
      const now = !head ? "" : /User not logged in/.test(head.textContent) ? "out" : all(".profile__name, .profile__code", head).some((n) => text(n.textContent)) ? "in" : "";
      if (now !== s.seen) { s.seen = now; s.seenAt = Date.now(); }
      const steady = Date.now() - s.seenAt;
      if (now === "in" && steady > 1200) {
        say("  logged in");
        s.loggedIn = true;
        enter("list", "read the package list", "every package, unfiltered");
        return { kind: "goto", path: LIST };
      }
      if (now === "out" && steady > 800) {
        if (s.filled) return waited() > 15000 ? stop("Loda still shows 'User not logged in' after signing in") : wait();
        if (!input.haveLogin) return stop("Loda is signed out. Save your Loda login in Settings, then check again.");
        s.presses.login = (s.presses.login || 0) + 1;
        if (s.presses.login > 2) return stop("Loda's login page did not open");
        s.seenAt = Date.now() + 6000; // time for the login page to open before a second try
        return pressing("open login");
      }
      return waited() > 30000 ? stop("Loda's Me page is not one this app knows") : wait();
    },

    login(c) {
      const { s, input, waited, enter, pressing } = c;
      if (!input.haveLogin) return stop("Loda is signed out. Save your Loda login in Settings, then check again.");
      if (!s.filled) { s.filled = true; return { kind: "login" }; }
      if (!field("userName") || !field("userName").value || !field("userPwd").value) return stop("the login page did not take the saved login");
      if (!target("login")) return waited() > 8000 ? stop("Loda's Login button can't be pressed") : wait();
      enter("signing in");
      return pressing("login");
    },

    "signing in"(c) {
      const { waited, enter } = c;
      const answer = got.login[got.login.length - 1];
      if (answer && answer.verify) return stop("Loda wants to verify this account. Log in once on Loda's site or app, then check again.");
      if (answer && answer.refused) return stop("Loda did not accept the saved login. Save the right one in Settings, then check again." + (answer.why ? ` (Loda says: ${answer.why})` : ""));
      if (answer && answer.failed) return stop("Loda could not be reached while signing in");
      if (answer && !form()) { enter("me", "check the login", "the logged-in Me page"); c.s.seen = null; return { kind: "goto", path: ME }; }
      return waited() > 20000 ? stop("pressed Login but the login page did not go away within 20s") : wait();
    },

    list(c) {
      const { s, input, waited, enter, say } = c;
      const stopped = interruptions(c) || elsewhere(c, LIST);
      if (stopped) return stopped;
      if (!got.list.length && expired && !s.again && waited() > 6000) { // renewed, but the list was not asked for again
        s.again = true;
        enter("list");
        return { kind: "goto", path: LIST };
      }
      if (!got.list.length) return waited() > 20000 ? stop("the package list did not load within 20s") : wait();
      const l = newList();
      if (l.stop) return stop(l.stop);
      const rows = all("app-my-package ion-segment").map((r) => all("ion-segment-button.segment-button-checked", r));
      if (!rows.length || rows.some((r) => r.length !== 1 || !/^All( packages)?$/i.test(text(r[0].textContent)))) {
        return waited() > 15000 ? stop("a filter of Loda's package list is not on 'All'") : wait();
      }
      if (l.items.length < l.total) {
        if (l.ended) return stop(`Loda says there are ${l.total} packages, but its list ended after ${l.items.length}`);
        if (s.count !== l.items.length) { s.count = l.items.length; s.since = Date.now(); }
        if (waited() > 20000) return stop(`the package list stopped loading after ${l.items.length} of ${l.total}`);
        const content = all("ion-content").find((e) => e.querySelector("ion-card.packageList"));
        if (content && content.scrollToBottom) content.scrollToBottom(0);
        return wait(300);
      }
      say(`  ${l.items.length} packages`);
      const finished = new Set(input.finished || []);
      s.packages = l.items.map((i) => Object.assign({}, i, { timeline: [] }));
      s.queue = [];
      for (const p of s.packages) {
        if (p.state === NOT_RECEIVED) say(`  ${p.no}: ${p.state} - not received by Loda yet, nothing to track`);
        else if (finished.has(p.no)) { p.timeline = null; say(`  ${p.no} was already picked up - not opening its tracking again`); }
        else s.queue.push(p.no);
      }
      enter("track");
      return wait(1);
    },

    track(c) {
      const { s, waited, enter, pressing } = c;
      const stopped = interruptions(c) || elsewhere(c, LIST);
      if (stopped) return stopped;
      if (tracking().length || all("app-express-traces").length) return waited() > 8000 ? stop("the tracking panel did not close") : wait(100);
      const no = s.queue[0];
      if (!no) {
        if (!s.packages.length) return { kind: "done", packages: [], messages: null };
        s.soft = true;
        enter("messages", "read pickup messages", "Message > Pick Up Message");
        return { kind: "goto", path: MESSAGES };
      }
      if (!target("view tracking", no)) return waited() > 8000 ? stop(`no single 'View tracking' button found for ${no}`) : wait();
      s.before = got.trace.length;
      enter("tracking", `read tracking of ${no}`, "tracking panel for this package");
      return pressing("view tracking", no, `View tracking ${no}`);
    },

    tracking(c) {
      const { s, say, waited, enter, pressing } = c;
      const stopped = interruptions(c);
      if (stopped) return stopped;
      const no = s.queue[0];
      const answer = got.trace.slice(s.before).find((t) => t.no === no);
      if (answer && answer.failed) return stop(`Loda could not load the tracking of ${no}${answer.why ? ": " + answer.why : ""}`);
      if (!answer || tracking().length !== 1) return waited() > 15000 ? stop(`tracking for ${no} did not open within 15s`) : wait(100);
      if (waited() < 4000 && all("ion-loading").some(shown)) return wait(100); // for a readable screenshot
      if (answer.steps.some((t) => !t.event || !/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(t.time))) return stop(`a tracking step of ${no} has no name or time`);
      const p = s.packages.find((x) => x.no === no);
      p.timeline = answer.steps;
      say(`  ${p.state}, ${answer.steps.length} tracking steps` + (answer.steps.length ? `, last: ${answer.steps[answer.steps.length - 1].event}` : ""));
      s.queue.shift();
      enter("track");
      return pressing("close tracking", null, `close tracking of ${no}`);
    },

    messages(c) {
      const { s, waited, enter, pressing } = c;
      const stopped = interruptions(c) || elsewhere(c, MESSAGES);
      if (stopped) return stopped;
      if (!target("pickup messages")) return waited() > 15000 ? stop("the Pick Up Message tab was not found") : wait();
      enter("reading messages");
      return pressing("pickup messages");
    },

    "reading messages"(c) {
      const { s, waited } = c;
      const stopped = interruptions(c) || elsewhere(c, MESSAGES);
      if (stopped) return stopped;
      const pages = got.notice, last = pages[pages.length - 1];
      if (pages.some((p) => p.failed)) return stop("Loda could not load the messages");
      if (s.count !== "m" + pages.length) { s.count = "m" + pages.length; s.since = Date.now(); }
      if (!last) return waited() > 15000 ? stop("the pickup messages did not load") : wait();
      const items = pages.flatMap((p) => p.items);
      // a pickup message is always newer than its package, so older ones can't matter
      const oldest = s.packages.map((p) => p.record_time).sort()[0];
      const enough = last.items.length < last.size || last.items.some((m) => m[1] < oldest) || pages.length >= MAX_MESSAGE_PAGES;
      if (enough) return { kind: "done", packages: s.packages, messages: items };
      if (waited() > 15000) return stop("the pickup messages stopped loading");
      const content = all("ion-content").find((e) => e.querySelector(".messageBox"));
      if (content && content.scrollToBottom) content.scrollToBottom(0);
      return wait(300);
    },
  };

  /* ---------- for screenshots and reports ---------- */
  const covers = [];
  /* Hides what is typed in the login form while a screenshot is taken. */
  function cover(on) {
    while (covers.length) covers.pop().remove();
    if (!on) return { ok: true };
    for (const e of all("app-login ion-input, app-login input")) {
      const r = e.getBoundingClientRect();
      const box = document.createElement("div");
      box.style.cssText = `position:fixed;left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px;background:#5a5a5a;z-index:2147483647;pointer-events:none`;
      document.documentElement.appendChild(box);
      covers.push(box);
    }
    return { ok: true };
  }

  /* The page as it is now, without scripts, typed values, frames, links' parameters or anything token-like. */
  function page() {
    const copy = document.documentElement.cloneNode(true);
    all("script, noscript, style, link, iframe, meta", copy).forEach((e) => e.remove());
    all("*", copy).forEach((e) => Array.from(e.attributes).forEach((a) => {
      if (a.name === "value" || a.name === "src" || a.name === "srcset" || a.name.startsWith("on")) e.removeAttribute(a.name);
      else if (a.name === "href") e.setAttribute("href", a.value.split(/[?#]/)[0]);
    }));
    all("textarea", copy).forEach((e) => { e.textContent = ""; });
    return `<!-- ${location.pathname} -->\n` + copy.outerHTML.replace(/[A-Za-z0-9+/_=.-]{40,}/g, "(removed)");
  }

  const api = { id: Math.random().toString(36).slice(2), next, press, fill, cover, page };
  Object.defineProperty(window, "__loda", { value: Object.freeze(api) });
})();
