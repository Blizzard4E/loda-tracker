// Runs "Loda Tracker.js" on a PC, with a made-up person using it. Start it with ios/stand_in.py, which makes the made-up Loda, database and Vercel.
// nofile: the page can't read the answer file. deaf: nothing from the page reaches the script. It says nothing about iOS's own limits.
import { spawn } from "node:child_process";
import fs from "node:fs"; import os from "node:os"; import path from "node:path"; import vm from "node:vm"; import { pathToFileURL } from "node:url"; import { randomUUID } from "node:crypto";
import { Request, neon, net } from "../tests/ios_request.mjs";
const [site, out, ...flags] = process.argv.slice(2), DSN = process.env.LODA_DSN;
Object.assign(net, { port: process.env.LODA_PORT, vercel: process.env.LODA_VERCEL, sites: process.env.LODA_SITES });
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(site)) throw new Error("only for the made-up site");
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "loda-ios-")), sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
const browser = spawn(process.env.LODA_CHROME || "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", ["--headless", "--remote-debugging-port=0", "--no-first-run", "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", `--user-data-dir=${dir}/browser`, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const ws = new WebSocket(await new Promise((ok) => { let t = ""; browser.stderr.on("data", (d) => { t += d; const m = /ws:\/\/\S+/.exec(t); if (m) ok(m[0]); }); }));
await new Promise((ok) => (ws.onopen = ok));
let n = 0; const waiting = {}, pages = {}, problems = [];
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id) waiting[m.id](m); else if (pages[m.sessionId]) pages[m.sessionId](m.method, m.params); };
const cdp = (sessionId, method, params = {}) => new Promise((ok, no) => { waiting[++n] = (m) => (m.error ? no(new Error(m.error.message)) : ok(m.result)); ws.send(JSON.stringify({ id: n, method, params, sessionId })); });
let person; // what they do while a page is showing
class WebView {
  async ready() {
    if (this.s) return;
    const { targetId } = await cdp(undefined, "Target.createTarget", { url: "about:blank" });
    this.id = targetId;
    this.s = (await cdp(undefined, "Target.attachToTarget", { targetId, flatten: true })).sessionId;
    pages[this.s] = (method, p) => {
      if (method === "Page.loadEventFired" && this.loaded) this.loaded();
      if (method === "Runtime.exceptionThrown") problems.push(p.exceptionDetails.exception?.description?.split("\n").slice(0, 2).join(" ") || p.exceptionDetails.text);
      if (method === "Fetch.requestPaused") {
        const url = p.request.url;
        const ok = url.includes("reply.js") ? !flags.includes("nofile") : flags.includes("deaf") && url.includes("loda-tracker.invalid") ? false : !this.shouldAllowRequest || this.shouldAllowRequest({ url });
        cdp(this.s, ok ? "Fetch.continueRequest" : "Fetch.failRequest", { requestId: p.requestId, ...(ok ? {} : { errorReason: "Aborted" }) }).catch(() => {});
      }
    };
    for (const m of ["Page.enable", "Runtime.enable"]) await cdp(this.s, m);
    await cdp(this.s, "Fetch.enable", { patterns: [{ urlPattern: "https://loda-tracker.invalid/*" }, { urlPattern: "*reply.js*" }] });
    await cdp(this.s, "Emulation.setDeviceMetricsOverride", { width: flags.includes("phone") ? 393 : 820, height: flags.includes("phone") ? 852 : 1180, deviceScaleFactor: 1, mobile: true });
    await cdp(this.s, "Page.addScriptToEvaluateOnNewDocument", { source: `if (location.protocol === "http:") { addEventListener("popstate", () => show()); requestAnimationFrame = () => 0; addEventListener("scroll", (e) => { if (e.isTrusted) e.stopImmediatePropagation(); }, true); ${flags.includes("flat") ? 'Object.defineProperty(HTMLElement.prototype, "offsetHeight", { get: () => 0 });' : ""} const p = Animation.prototype.play; Animation.prototype.play = function () { p.call(this); this.pause(); }; }` });
  }
  async go(url) { await this.ready(); const done = new Promise((ok) => (this.loaded = ok)); await cdp(this.s, "Page.navigate", { url }); await done; }
  loadURL(url) { return this.go(url); }
  loadHTML(html) { return this.go("data:text/html," + encodeURIComponent(html)); }
  loadFile(file) { return this.go(pathToFileURL(file).href); }
  async eval(expression) { const r = await cdp(this.s, "Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || "script error"); return r.result.value; }
  evaluateJavaScript(code) { if (this.showing) { problems.push("a script talked to the page while it was showing"); return Promise.reject(new Error("blank")); } return this.eval(code); }
  async present() { this.showing = true; await cdp(undefined, "Target.activateTarget", { targetId: this.id }); await person(this); this.showing = false; }
}
const shot = async (web, name) => { await cdp(undefined, "Target.activateTarget", { targetId: web.id }); fs.writeFileSync(path.join(out, name + ".png"), Buffer.from((await cdp(web.s, "Page.captureScreenshot")).data, "base64")); console.log("  picture", name); };
class Alert { addAction() {} addCancelAction() {} addTextField() {} addSecureTextField() {} textFieldValue(i) { return ["010000001", "made-up-password"][i]; } async present() { console.log("asked:", this.title); return 0; } }
const manager = { documentsDirectory: () => dir, joinPath: path.join, fileExists: fs.existsSync, createDirectory: (d) => fs.mkdirSync(d, { recursive: true }), remove: fs.unlinkSync, readString: (f) => fs.readFileSync(f, "utf8"), writeString: (f, t) => fs.writeFileSync(f, t) };
const secrets = new Map(), Keychain = { contains: (k) => secrets.has(k), get: (k) => secrets.get(k), set: (k, v) => secrets.set(k, v), remove: (k) => secrets.delete(k) };
const drawn = [], widgets = [];
class Stack { // enough of ListWidget and WidgetStack to draw them
  constructor(top) { this.kids = []; this.down = !!top; }
  addStack() { const k = new Stack(); this.kids.push(k); return k; }
  addSpacer(n) { this.kids.push({ space: n }); }
  addText(t) { drawn.push(t); const k = { text: t }; this.kids.push(k); return k; }
  addImage() { const k = { image: true }; this.kids.push(k); return k; }
  layoutVertically() { this.down = true; } centerAlignContent() { this.middle = true; } setPadding(...p) { this.pad = p; }
  get grows() { return !this.down && !(this.size && this.size.w) && this.kids.some((k) => "space" in k && !k.space) || this.kids.some((k) => k instanceof Stack && k.grows && this.down); }
  html(inRow) {
    const size = this.size ? `${this.size.w ? `width:${this.size.w}px;` : "align-self:stretch;"}${this.size.h ? `height:${this.size.h}px;` : ""}flex:none;` : "";
    const grow = inRow && this.grows ? "flex:1 1 0;" : "", line = this.borderWidth ? `box-shadow:inset 0 0 0 ${this.borderWidth}px ${this.borderColor.c};` : "";
    return `<div style="display:flex;min-width:0;flex-direction:${this.down ? "column" : "row"};align-items:${this.middle ? "center" : this.down ? "stretch" : "flex-start"};${size}${grow}${line}${this.pad ? `padding:${this.pad.join("px ")}px;` : ""}background:${this.backgroundColor ? this.backgroundColor.c : "none"};border-radius:${this.cornerRadius || 0}px">${this.kids.map((k) => k instanceof Stack ? k.html(!this.down)
      : k.image ? `<b style="color:${k.tintColor.c};font:15px/1 sans-serif">&#8635;</b>` : "text" in k ? `<span style="font:${k.font};color:${k.textColor.c};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex:0 1 auto">${k.text}</span>` : `<i style="flex:${k.space ? `0 0 ${k.space}px` : "1 1 0"}"></i>`).join("")}</div>`;
  }
}
const code = fs.readFileSync(process.env.LODA_SCRIPT || new URL("./Loda Tracker.js", import.meta.url), "utf8").replace('const SITE = "https://wap.loda.com.kh"', `const SITE = ${JSON.stringify(site)}`);
const play = (where, parameter, family) => vm.runInNewContext(`(async () => {${code}\n})()`, {
  WebView, Alert, Keychain, Request, console, config: { runsInApp: where === "app", runsInWidget: where === "widget", widgetFamily: family || "medium" }, args: { widgetParameter: parameter }, FileManager: { local: () => manager }, Timer: { schedule: (ms, _, f) => setTimeout(f, ms) },
  Device: { model: () => "stand-in", systemVersion: () => "0" }, Pasteboard: { copy(t) { console.log("copied:", t.replace(/[\w-]{28}$/, "...")); } }, Safari: { open(u) { console.log("opens", u); } }, UUID: { string: () => randomUUID().toUpperCase() }, Data: { fromString: (t) => ({ toBase64String: () => Buffer.from(t).toString("base64") }) }, SFSymbol: { named: () => ({ image: {} }) }, Script: { complete() {}, setShortcutOutput(t) { console.log("Shortcuts shows:", t); }, setWidget() {} }, URLScheme: { forRunningScript: () => "" },
  ListWidget: class extends Stack { constructor() { super(true); widgets.push(this); } }, Color: class { constructor(c) { this.c = c; } }, Size: class { constructor(w, h) { this.w = w; this.h = h; } }, Font: { semiboldSystemFont: (n) => `600 ${n}px/1.2 sans-serif`, systemFont: (n) => `${n}px/1.2 sans-serif` },
});
const data = () => JSON.parse(fs.readFileSync(path.join(dir, "loda-tracker", "data.json"), "utf8"));
try {
  person = async (web) => { // first time: a check starts by itself; then name an order, tag it, look around
    const until = async (expression, s) => { for (let i = 0; i < s * 5; i++) { if (await web.eval(expression).catch(() => false)) return true; await sleep(200); } return false; };
    if (!(await until("typeof S !== 'undefined' && S.view && S.view.items.length > 0 && !S.check.running", flags.includes("deaf") ? 3 : 40))) console.log("no orders arrived on the page");
    if (flags.includes("deaf")) await web.eval(`api.save_order("HAND1", "Typed by hand", ["Mine"]).then(loadView).then(render)`);
    else await web.eval(`api.save_order("TEST0001", "Winter jacket", ["Clothes", "Home"]).then(() => api.save_order("TEST0005", "Desk lamp", ["Home"])).then(loadView).then(render)`);
    await sleep(500); await shot(web, "list");
    if (!flags.length || flags.includes("phone") || flags.includes("flat")) {
      await web.eval(`document.querySelector("[data-view=cards]").click(); openDrawer("TEST0001")`); await sleep(300); await shot(web, "order");
      await web.eval(`closeOverlay(); S.route = "settings"; render()`); await sleep(200); await shot(web, "settings");
      const tap = async (x, y) => { for (const type of ["touchStart", "touchEnd"]) await cdp(web.s, "Input.dispatchTouchEvent", { type, touchPoints: type === "touchStart" ? [{ x, y }] : [] }); await sleep(250); };
      const middle = (q) => web.eval(`(() => { const r = document.querySelector(${JSON.stringify(q)}).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2, r.top]; })()`), route = () => web.eval("S.route");
      const went = [];
      for (const p of ["settings", "connectors", "errors"]) for (const q of ["#back", ".ph-page h1", "#toOrders"]) {
        await web.eval(`S.route = "${p}"; render(); scrollTo(0, 0)`); if (q === "#toOrders") await web.eval("scrollTo(0, 99999)"); const [x, y, top] = await middle(q); await tap(x, y); went.push(`${p} ${q}: ${await route()} (top ${Math.round(top)})`);
      }
      await web.eval(`S.route = "settings"; render()`);
      await cdp(web.s, "Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: 60, y: 600 }] }); await cdp(web.s, "Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: 160, y: 604 }] }); await cdp(web.s, "Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: 260, y: 606 }] }); await cdp(web.s, "Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] }); await sleep(200);
      went.push(`swipe: ${await route()}`); console.log(went.join("; "));
      await web.eval(`S.route = "orders"; render(); openMore()`); await sleep(200); await shot(web, "more");
    }
    await sleep(500);
  };
  await play("app");
  const d = data();
  console.log(fs.readFileSync(path.join(dir, "loda-tracker", "report.txt"), "utf8")); console.log("saved:", Object.entries(d.orders).filter(([, o]) => o.name).map(([no, o]) => `${no}=${o.name}[${o.tags.map((t) => d.tags[t].name)}]`).join(", "), "| orders", Object.keys(d.orders).length, "| view", d.settings.filter.view, "| login in files:", /made-up-password|MARKER/.test(fs.readdirSync(path.join(dir, "loda-tracker")).map((f) => fs.readFileSync(path.join(dir, "loda-tracker", f), "utf8")).join("")));
  const names = (x) => Object.entries(x.orders).filter(([, o]) => o.name).map(([no, o]) => `${no}=${o.name}[${o.tags.map((t) => x.tags[t].name).sort()}]`).sort().join(", ");
  const db = async (query, params) => (await neon("https://ep-test-1.ap-southeast-1.aws.neon.tech/sql", { "Neon-Connection-String": DSN }, { query, params })).rows, inNeon = async () => (await db("SELECT data FROM public.loda_backup"))[0].data;
  if (!flags.includes("deaf")) {
    person = async (web) => { // connects Neon and Vercel, changes something, sees another device's change, shares
      const until = async (what, expression, s = 25) => { for (let i = 0; i < s * 5; i++) { if (await web.eval(expression).catch(() => false)) return true; await sleep(200); } console.log("NOT SEEN:", what); await shot(web, "stuck"); return false; };
      const put = (value) => web.eval(`document.getElementById("secret").value = ${JSON.stringify(value)}; document.getElementById("dlg").requestSubmit()`);
      await sleep(900);
      await web.eval(`S.route = "connectors"; render(); document.getElementById("neonOn").click(); document.getElementById("site").click()`);
      await put(DSN.replace("owner:", "owner:wrong"));
      await until("a wrong login is refused", `/didn't accept/.test(document.body.textContent)`);
      if (!(await web.eval(`!!document.getElementById("secret")`))) await web.eval(`openNeon()`); // the page was opened again
      await put(`psql '${DSN}?sslmode=require'`);
      await until("the choice", `!!document.querySelector("[data-choice=combine]")`); await shot(web, "choice");
      await web.eval(`document.querySelector("[data-choice=combine]").click()`);
      await until("connected", `!!document.getElementById("vercelOn")`); await sleep(300); await shot(web, "neon");
      await web.eval(`S.route = "orders"; render(); api.save_order("TEST0004", "Named while open", ["Work"]).then(loadView).then(render)`);
      for (let i = 0; i < 40 && (await inNeon()).orders.TEST0004?.name !== "Named while open"; i++) await sleep(200);
      console.log("in Neon after a change:", (await inNeon()).orders.TEST0004?.name);
      await db(`UPDATE public.loda_backup SET saved_at = now(), data = jsonb_set(data, '{orders,TEST0002}', '{"name": "Named on the PC", "tags": [], "added": "2026-12-01T10:00:00"}')`);
      await web.eval(`window.dispatchEvent(new Event("focus"))`);
      if (!flags.includes("nofile")) await until("the PC's change, with the page open", `/Named on the PC/.test(document.body.textContent)`, 12);
      await web.eval(`api.save_order("TEST0007", "After it", []).then(loadView).then(render)`); await sleep(4000);
      await web.eval(`S.route = "connectors"; render(); openVercel()`); await put(process.env.LODA_TOKEN);
      await until("the sharing page", `!!document.getElementById("vercelOff")`, 45); await sleep(300); await shot(web, "vercel");
      await web.eval(`S.route = "orders"; render(); openNewLink(); document.getElementById("all").click(); document.getElementById("dlg").requestSubmit()`);
      await until("the link", `!!document.querySelector("[data-copy]")`); await web.eval(`document.querySelector("[data-copy]").click()`); await sleep(400); await shot(web, "share");
      await web.eval(`closeOverlay()`); await shot(web, "online");
    };
    await play("app"); const f = data(), o = await inNeon();
    console.log(fs.readFileSync(path.join(dir, "loda-tracker", "report.txt"), "utf8").split("\n").filter((l) => !/^(page|saved)/.test(l)).join("; ")); console.log("here:", names(f)); console.log("same in Neon:", names(f) === names(o), "| sharing", f.vercel?.url, o.settings.vercel?.url === f.vercel?.url, "| secrets in files:", /made-up-password|MARKER/.test(fs.readdirSync(path.join(dir, "loda-tracker")).map((n) => fs.readFileSync(path.join(dir, "loda-tracker", n), "utf8")).join("")));
    await play("shortcuts"); const e = data(); console.log("Shortcuts:", JSON.stringify(e.settings.last_shortcut), JSON.stringify(e.errors.map((x) => [x.step, x.reason])), "| in Neon:", (await inNeon()).checked_at === e.latest.checked_at);
    const sizes = { small: [155, 155], medium: [342, 155], large: [342, 342] }; let sheet = "";
    for (const [p, family] of [["", "small"], ["", "medium"], ["ready", "medium"], ["ready", "small"], ["coming", "medium"], ["", "large"], ["coming", "large"], ["waiting", "medium"], ["next", "medium"], ["next", "small"], ["jacket", "medium"], ["nothing like it", "small"]]) {
      drawn.length = 0; widgets.length = 0; await play("widget", p, family); const [w, h] = sizes[family];
      sheet += `<div class="w" style="width:${w}px;height:${h}px">${widgets[0].html()}</div>`;
    }
    const web = new WebView(); await web.ready(); fs.writeFileSync(path.join(dir, "w.html"), `<meta charset="utf-8"><style>body{background:#456;display:flex;flex-wrap:wrap;gap:16px;padding:16px;margin:0}.w{border-radius:22px;overflow:hidden}.w>div{height:100%;box-sizing:border-box}</style>${sheet}`);
    await web.loadFile(path.join(dir, "w.html")); await shot(web, "widgets");
  }
  console.log("problems:", problems.length ? problems : "none");
} finally { ws.close(); browser.kill(); await sleep(500); try { fs.rmSync(dir, { recursive: true, force: true }); } catch { /* still closing */ } }
process.exit(0);
