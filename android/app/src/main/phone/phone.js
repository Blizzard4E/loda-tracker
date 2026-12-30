/* The layout for phones. app.js, from the PC app, does everything else: these functions replace the ones
   of the same name there. */
"use strict";

const icon = (d) => `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const ICONS = {
  refresh: icon('<path d="M20 11a8 8 0 1 0-2.3 6.3"/><path d="M20 5v6h-6"/>'),
  widget: icon('<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="14" width="7" height="6" rx="1.5"/><rect x="14" y="14" width="6" height="6" rx="1.5"/><path d="M17 4v7M13.5 7.5h7"/>'),
  add: icon('<path d="M12 5v14M5 12h14"/>'),
  search: icon('<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>'),
  more: icon('<circle cx="12" cy="5" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="12" cy="19" r="1.3"/>'),
  back: icon('<path d="M15 5l-7 7 7 7"/>'),
};
const iconButton = (id, name, label, extra = "") => `<button class="ico" id="${id}" aria-label="${label}" title="${label}" ${extra}>${ICONS[name]}</button>`;

/* ---------- orders in groups ---------- */
const PHONE_GROUPS = [["ready", "Ready", "ready"], ["way", "Coming", "transit"], ["outside", "Waiting", "china"], ["picked", "Picked up", "picked"]];
function phoneGroup(i) {  // the same as group_of() in mobile.py
  if (i.stage === "ready" || i.stage === "picked") return i.stage;
  return ["missing", "unchecked"].includes(i.stage) || (i.stage === "china" && !i.latest) ? "outside" : "way";
}
function side(i, group) {
  if (group === "outside") return "";  // its number is in the row
  if (group === "way" && LodaPickup.expected(i)) return "";  // it has its own line
  if (group === "way" && i.stage === "arrived") return "In Cambodia";
  if (group === "way" && i.stage === "china") return "In China";
  return i.ready_since || i.latest ? fmt(i.ready_since || i.latest.time, false) : "";
}
function details(i) {
  const out = [], fmt = (...a) => window.fmt(...a).replace(/ /g, "\u00a0");  // a date stays on one line
  if (i.pickup_notice) out.push(`Pickup at ${i.pickup_notice.place}, box ${i.pickup_notice.box}`, fmt(i.pickup_notice.time));
  else if (i.latest) out.push([i.latest.event, i.latest.place].filter(Boolean).join(", "), fmt(i.latest.time));
  else out.push(i.stage === "missing" ? "Not found in your Loda packages" : i.stage === "unchecked" ? "Waiting for the first check" : i.stage === "china" ? "Not in Loda's storage yet" : "No tracking yet");
  return out.join(" · ");
}
function phoneOrder(i, group, card) {
  const soon = LodaPickup.expected(i), bar = group === "way" || group === "ready";
  return h`<div class="po ${card ? "card" : ""}" data-no="${esc(i.no)}" role="button" tabindex="0">
    <div class="po-top"><span class="name ${i.name ? "" : "unnamed"}">${esc(i.name || "Unnamed package")}</span><span class="po-side">${esc(side(i, group))}</span></div>
    ${soon ? `<div class="po-soon">Ready: ${esc(soon.line)}</div>` : ""}${bar ? stepsBar(i) : ""}
    <div class="po-what"><b class="c-${i.stage}">${esc(stageLabel(i.stage))}</b>${bar && LodaPickup.stages(i) ? ` · ${LodaPickup.stages(i).left}` : ""} · ${esc(details(i))}</div>
    <div class="po-end"><div class="tags">${i.tags.map((t) => tagChip(t)).join("")}</div><span class="mono">${esc(i.no)}</span></div>
  </div>`;
}

let searching = false, pickedOpen = false;
renderOrders = function () {
  const f = S.filter, cards = f.view === "cards", stage = f.stage;
  f.stage = "all";  // the PC's stage buttons aren't here; the groups take their place
  if (!searching) { f.search = ""; f.tag = ""; }
  const items = filtered();
  f.stage = stage;
  const n = (g) => S.view.items.filter((i) => phoneGroup(i) === g).length;
  const headline = PHONE_GROUPS.slice(0, 3).filter(([g]) => n(g)).map(([g, title]) => `${n(g)} ${title.toLowerCase()}`).join(" · ");
  const c = S.check;
  const status = c.running ? h`<span class="spinner"></span>${esc(stepLine(c.lines))}`
    : S.view.checked_at ? `Checked ${esc(fmt(S.view.checked_at))}` : "Not checked yet";
  const groups = PHONE_GROUPS.map(([g, title, colour]) => {
    const mine = items.filter((i) => phoneGroup(i) === g);
    if (!mine.length) return "";
    const fold = g === "picked" && !searching;
    const body = fold && !pickedOpen ? "" : cards ? mine.map((i) => phoneOrder(i, g, true)).join("")
      : `<div class="po-list">${mine.map((i) => phoneOrder(i, g)).join("")}</div>`;
    return h`<section><${fold ? `button id="foldPicked" aria-expanded="${pickedOpen}"` : "div"} class="po-head"><b class="c-${colour}">${mine.length}</b>${title}${fold ? `<span class="fold">${pickedOpen ? "Hide" : "Show"}</span>` : ""}</${fold ? "button" : "div"}>${body}</section>`;
  }).join("");
  return h`<div class="ph-title"><h1>${headline || (S.view.items.length ? "Everything is picked up" : "No orders yet")}</h1><span id="sync">${syncIcon()}</span></div>
    <div class="ph-status">${status}</div>
    <div class="ph-bar">
      ${iconButton("checkNow", "refresh", "Check Loda now", c.running ? "disabled" : "")}${iconButton("addOrder", "add", "Add order")}${iconButton("addWidget", "widget", "Add widget")}${iconButton("find", "search", "Search", `aria-pressed="${searching}"`)}${iconButton("more", "more", "More")}
      <span class="spacer"></span>
      <div class="seg" id="viewSeg"><button data-view="list" class="${cards ? "" : "on"}">List</button><button data-view="cards" class="${cards ? "on" : ""}">Cards</button></div>
    </div>
    ${searching ? h`<div class="ph-find"><input class="input" id="search" placeholder="Name, number or tag" value="${esc(f.search)}">
      <select class="input" id="tagFilter" aria-label="Tag"><option value="">All tags</option>${usedTags().map((t) => `<option value="${esc(t.id)}" ${f.tag === t.id ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select></div>` : ""}
    ${groups || (S.view.items.length ? `<div class="empty"><b>Nothing matches</b>Try another word or tag.</div>` : `<div class="empty">Tap the arrow to check Loda, or add an order by its tracking number.</div>`)}`;
};

bindOrders = function () {
  const on = (id, f) => { const b = document.getElementById(id); if (b) b.onclick = f; };
  $app.querySelectorAll("[data-view]").forEach((b) => (b.onclick = () => { S.filter.view = b.dataset.view; saveFilter(); render(); }));
  on("addWidget", openAddWidget);
  on("more", openMore);
  on("foldPicked", () => { pickedOpen = !pickedOpen; render(); });
  on("find", () => { searching = !searching; render(); if (searching) document.getElementById("search").focus(); });
  const s = document.getElementById("search"), t = document.getElementById("tagFilter");
  if (s) s.oninput = () => { S.filter.search = s.value; render(); };
  if (t) t.onchange = () => { S.filter.tag = t.value; render(); };
  $app.querySelectorAll(".po").forEach((r) => {
    r.onclick = () => openDrawer(r.dataset.no);
    r.onkeydown = (e) => { if (e.key === "Enter") r.onclick(); };
  });
};

/* ---------- every page ---------- */
const PAGES = { errors: ["Errors", renderErrors, bindErrors], connectors: ["Connectors", renderConnectors, bindConnectors], settings: ["Settings", renderSettings, bindSettings] };
let shownRoute = "";
render = function () {
  if (S.route === "setup") return renderSetup();
  const typing = document.activeElement && document.activeElement.id === "search" ? document.activeElement.selectionStart : null;
  const at = shownRoute === S.route ? window.scrollY : 0;
  const page = PAGES[S.route];
  const failed = S.checkShown && !S.check.running && !S.check.ok;
  $app.innerHTML = `<main>${page ? `<div class="ph-page">${iconButton("back", "back", "Back")}<h1>${page[0]}</h1></div>` : ""}
    ${failed || (page && S.checkShown) ? renderCheckbar() : ""}${page ? page[1]() : renderOrders()}</main>`;
  shownRoute = S.route;
  bindCommon();
  bindPhoneControls();
  if (page) {
    document.getElementById("back").onclick = () => { S.route = "orders"; render(); };
    page[2]();
  } else bindOrders();
  if (S.route === "settings") tidySettings();
  window.scrollTo(0, at);
  if (typing !== null) { const s = document.getElementById("search"); if (s) { s.focus(); s.setSelectionRange(typing, typing); } }
};
renderWay = () => "";  // there is only one way here

function tidySettings() {
  for (const id of ["atLogin", "reveal"]) {  // of a PC only
    const row = document.getElementById(id);
    if (row) row.closest(".panel-row").remove();
  }
  const times = document.querySelector(".sched");
  if (times) times.insertAdjacentHTML("afterend", `<div class="panel-row"><div class="txt"><span>Checks run with the app closed. In battery saver, or without internet, Android can start them late.</span></div></div>`);
}

/* ---------- sheets ---------- */
function openSheet(title, choices) {  // choices: [label, action]
  $overlay.innerHTML = h`<div class="scrim" id="scrim"></div><div class="sheet" role="dialog" aria-label="${esc(title)}"><h2>${esc(title)}</h2>
    ${choices.map(([label], n) => `<button data-n="${n}">${label}</button>`).join("")}</div>`;
  document.getElementById("scrim").onclick = closeOverlay;
  $overlay.querySelectorAll("[data-n]").forEach((b) => (b.onclick = () => { closeOverlay(); choices[+b.dataset.n][1](); }));
}
function openMore() {
  const go = (route) => async () => {
    S.route = route;
    if (route === "errors") S.errors = await api.list_errors();
    render();
    if (route === "errors") { await api.mark_errors_seen(); S.errors = S.errors.map((e) => Object.assign({}, e, { seen: true })); }
  };
  const fresh = S.errors.filter((e) => e.kind === "failed" && !e.seen).length;
  const dark = S.view.settings.theme !== "light";
  openSheet("Loda Tracker", [
    ...(S.view.connectors.vercel.connected ? [["Share orders", openShare]] : []),
    [`Errors${fresh ? ` <span class="count">${fresh}</span>` : ""}`, go("errors")],
    ["Connectors", go("connectors")],
    ["Settings", go("settings")],
    [dark ? "Light mode" : "Dark mode", async () => {
      const theme = dark ? "light" : "dark";
      await api.save_settings({ theme });
      S.view.settings.theme = theme; applyTheme(theme); render();
    }],
  ]);
}
function openAddWidget() {
  openSheet("Add widget", ["Status: the three numbers", "Ready list", "Coming list", "Waiting list", "One package"].map((label, n) => [label, async () => {
    if (!(await api.add_widget(n))) alert("Your home screen can't add it from here. Hold an empty place on it, choose Widgets and look for Loda Tracker.");
  }]));
}

/* ---------- Android ---------- */
applyTheme = function (t) {
  document.documentElement.dataset.theme = t === "light" ? "light" : "dark";
  Native.theme(t !== "light");
};
window.phoneBack = () => {  // the back button; false closes the app
  if ($overlay.innerHTML) {
    const busy = document.getElementById("dlg"), cancel = document.getElementById("cancel");
    if (busy && busy.dataset.busy) return true;
    cancel ? cancel.click() : closeOverlay();
    return true;
  }
  if (S.route === "orders" && searching) { searching = false; render(); return true; }
  if (S.route !== "orders" && S.route !== "setup") { S.route = "orders"; render(); return true; }
  return false;
};
window.phoneBackInView = async () => {  // a check or the other device may have changed something meanwhile
  if (!S.view || S.route === "setup") return;
  if (S.view.connectors.neon.connected) api.look_online();
  const c = await api.check_progress();
  if (c.running && !S.check.running) { S.check = c; S.checkShown = true; pollCheck(); }
  await showTaken();
};
window.dispatchEvent(new Event("pywebviewready"));
