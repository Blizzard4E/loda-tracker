// Scriptable's Request for the tests: Neon's web address is played by the test's own Postgres, Vercel by tests/fake_vercel.py.
import pg from "../web/node_modules/pg/lib/index.js";
export const net = { port: 0, vercel: "", sites: "", offline: false, before: null, asked: [] };
export async function neon(url, headers, body) {
  if (!/^https:\/\/ep-test-1\.ap-southeast-1\.aws\.neon\.tech\/sql$/.test(url)) throw new Error("wrong address " + url);
  const u = new URL(headers["Neon-Connection-String"]), many = body.queries;
  const c = new pg.Client({ host: "localhost", port: +net.port, user: u.username, password: decodeURIComponent(u.password), database: u.pathname.slice(1) });
  c.on("error", () => {});
  try {
    await c.connect();
    if (many) await c.query("BEGIN");
    const out = [];
    for (const q of many || [body]) out.push({ rows: (await c.query({ text: q.query, values: q.params, queryMode: "extended" })).rows }); // extended: one statement each, as Neon
    if (many) await c.query("COMMIT");
    return many ? { results: out } : out[0];
  } catch (e) { return { message: e.message, code: e.code }; } finally { await c.end().catch(() => {}); }
}
export class Request {
  constructor(url) { this.url = url; this.method = "GET"; this.headers = {}; }
  async loadJSON() {
    if (net.offline) throw new Error("offline MARKER " + this.headers["Neon-Connection-String"]);
    const body = JSON.parse(this.body);
    net.asked.push(body);
    if (net.before && /UPDATE public.loda_backup SET data = \$1/.test(body.query || "")) { const f = net.before; net.before = null; await f(); }
    return JSON.parse(JSON.stringify(await neon(this.url, this.headers, body)));
  }
  async loadString() {
    if (net.offline) throw new Error("offline");
    const api = this.url.startsWith("https://api.vercel.com/"), url = api ? this.url.replace("https://api.vercel.com", net.vercel) : `${net.sites}?${encodeURIComponent(this.url)}`;
    const r = await fetch(url, { method: this.method, headers: this.headers, body: this.body, redirect: "manual" });
    this.response = { statusCode: r.status, headers: Object.fromEntries(r.headers) };
    return r.text();
  }
}
