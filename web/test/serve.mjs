// Stands in for Vercel on this computer: serves dist/ with the rewrites and headers of vercel.json, and runs api/share.mjs.
// LODA_READER_URL=... [LODA_DIST=folder] node web/test/serve.mjs [port]    prints the address it listens on
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { pathToFileURL } from "node:url";

const dist = path.resolve(process.env.LODA_DIST || path.join(import.meta.dirname, "../dist"));
const config = JSON.parse(fs.readFileSync(path.join(dist, "vercel.json"), "utf8"));
const { default: share } = await import(pathToFileURL(path.join(dist, "api/share.mjs")));
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml" };

http.createServer((req, res) => {
  for (const h of config.headers[0].headers) res.setHeader(h.key, h.value);
  const url = new URL(req.url, "http://localhost").pathname;
  if (url === "/api/share") return share(req, res);
  const name = url === "/" || /^\/s\/[^/]+$/.test(url) ? "/index.html" : path.posix.normalize(url);
  const file = path.join(dist, name);
  if (!file.startsWith(dist) || !TYPES[path.extname(file)] || !fs.existsSync(file)) { res.statusCode = 404; return res.end(); }
  res.setHeader("Content-Type", TYPES[path.extname(file)]);
  res.end(fs.readFileSync(file));
}).listen(+(process.argv[2] || 0), "127.0.0.1", function () { console.log(`http://127.0.0.1:${this.address().port}`); });
