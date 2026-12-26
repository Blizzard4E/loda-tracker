// Runs the parts of "ios/Loda Tracker.js" that talk to Neon and Vercel, for tests/test_ios.py: one JSON question per line, one answer.
// Neon's web address is played by the test's own Postgres, Vercel by tests/fake_vercel.py. Neither is ever really asked.
import fs from "node:fs"; import path from "node:path"; import readline from "node:readline"; import vm from "node:vm"; import { randomUUID } from "node:crypto";
import { Request, net } from "./ios_request.mjs";
const [dir, port, vercel, sites] = process.argv.slice(2), root = path.resolve(import.meta.dirname, "..");
Object.assign(net, { port, vercel, sites });
const secrets = new Map();
class WebView { // only for unpacking the page
  async loadHTML() { this.w = vm.createContext({ atob, btoa, TextEncoder, Uint8Array, Blob, Response, DecompressionStream, String, JSON }); this.w.window = this.w; }
  async evaluateJavaScript(code) { return vm.runInContext(code, this.w); }
}
const manager = { documentsDirectory: () => dir, joinPath: path.join, fileExists: fs.existsSync, createDirectory: (d) => fs.mkdirSync(d, { recursive: true }), readString: (f) => fs.readFileSync(f, "utf8"), writeString: (f, t) => fs.writeFileSync(f, t) };
const code = fs.readFileSync(path.join(root, "ios", "Loda Tracker.js"), "utf8"), start = code.indexOf("/* ---------- start ---------- */");
const app = vm.runInNewContext(`${code.slice(0, start)}\n;({ online, sync, pull, load, change, report, LodaCore, connected, parseDsn, secret, PAGE_VERSION })`, {
  Request, WebView, console, FileManager: { local: () => manager }, Timer: { schedule: (ms, _, f) => setTimeout(f, Math.min(ms, 60)) }, UUID: { string: () => randomUUID().toUpperCase() },
  Keychain: { contains: (k) => secrets.has(k), get: (k) => secrets.get(k), set: (k, v) => secrets.set(k, v), remove: (k) => secrets.delete(k) }, Data: { fromString: (s) => ({ toBase64String: () => Buffer.from(s).toString("base64") }) },
});
const DO = {
  online: ({ name, args }) => app.online(name, args || []), sync: () => app.sync(), pull: () => app.pull(), load: () => app.load(), connected: () => app.connected(),
  put: ({ db }) => { app.change((x) => { Object.assign(x, db); }); return null; }, offline: ({ on }) => { net.offline = on; return null; }, report: () => app.report, asked: () => net.asked.splice(0),
  save: ({ no, name, tags }) => app.change((db) => app.LodaCore.saveOrder(db, no, name, tags)), remove: ({ no }) => app.change((db) => { delete db.orders[no]; return null; }), check: ({ packages }) => app.change((db) => app.LodaCore.saveCheck(db, packages, null)),
  shared: () => app.LodaCore.sharedItems(app.load()), exported: () => app.LodaCore.exportData(app.load()), dsn: ({ text }) => { try { return app.parseDsn(text).text; } catch (e) { return { error: e.message }; } },
  secret: ({ n }) => app.secret(n), version: () => app.PAGE_VERSION, meanwhile: () => { net.before = () => new Promise((ok) => { console.log(JSON.stringify({ meanwhile: true })); resume = ok; }); return null; }, go: () => { resume(); return undefined; },
};
let resume = null;
for await (const text of readline.createInterface({ input: process.stdin })) {
  const q = JSON.parse(text);
  Promise.resolve().then(() => DO[q.do](q)).then((r) => { if (r !== undefined) console.log(JSON.stringify({ r: r ?? null })); }, (e) => console.log(JSON.stringify({ crash: String(e && e.stack || e) })));
}
