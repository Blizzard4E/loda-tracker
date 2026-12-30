// Puts everything into one file for Scriptable: "Loda Tracker.js" (the app).
const fs = require("node:fs"), path = require("node:path"), zlib = require("node:zlib"), crypto = require("node:crypto");
const read = (f) => fs.readFileSync(path.join(__dirname, f), "utf8").replace(/\r\n/g, "\n");
const head = (glyph) => `// Variables used by Scriptable.\n// These must be at the very top of the file. Do not edit.\n// icon-color: orange; icon-glyph: ${glyph};\n// Made by ios/build.js: change the files it reads instead.\n`;
const write = (name, text) => { fs.writeFileSync(path.join(__dirname, name), text); console.log(name, Math.round(text.length / 1024) + " KB"); };
const phone = "../android/app/src/main/phone/", lodaPage = `const LODA_PAGE = ${JSON.stringify(read("../app/loda_page.js"))};\n`;

const inline = (code) => code.replace(/<\/script/gi, "<\\/script");
const icon = `data:image/png;base64,${fs.readFileSync(path.join(__dirname, "../app/ui/icon.png")).toString("base64")}`;
const css = ["../app/ui/style.css", phone + "phone.css", "screens.css"].map(read).join("\n").replace(/url\("?icon\.png"?\)/g, `url("${icon}")`);
const ready = 'window.dispatchEvent(new Event("pywebviewready"));', phoneJs = read(phone + "phone.js");
if (phoneJs.split(ready).length !== 2) throw new Error("phone.js no longer starts the way this expects");
const scripts = ["/*STATE*/", read("core.js"), read("page.js"), read("../app/ui/pickup.js"), read("../app/ui/app.js"), phoneJs.replace(ready, ""), read("screens.js")];
const html = `<!doctype html><html lang="en" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>Loda Tracker</title><style>${css}</style></head>
<body><div id="app"><div class="starting"><span class="brand-mark"></span>Starting</div></div><div id="overlay"></div>${scripts.map((s) => `<script>${inline(s)}</script>`).join("\n")}</body></html>`;
/* the database's rules are the PC's own, one statement at a time */
const [, schema] = /^SCHEMA = """\n([\s\S]*?)"""/m.exec(read("../app/neon.py")), statements = schema.split(/;\n(?=CREATE|REVOKE|$)/).map((q) => q.trim()).filter(Boolean);
if (statements.length !== 6) throw new Error("the database rules in neon.py changed: look at how they are split");
/* the sharing page, packed; its version is counted as in vercel.page_version() */
const dist = path.join(__dirname, "../web/dist"), walk = (d) => { const all = fs.readdirSync(d, { withFileTypes: true }).sort((a, b) => (a.name < b.name ? -1 : 1)); return [...all.filter((e) => e.isFile()).map((e) => path.join(d, e.name)), ...all.filter((e) => e.isDirectory()).flatMap((e) => walk(path.join(d, e.name)))]; };
const pageMark = crypto.createHash("sha256"), pageParts = [];
for (const f of walk(dist)) {
  const name = path.relative(dist, f).replace(/\\/g, "/"), raw = Buffer.from(fs.readFileSync(f, "latin1").replace(/\r\n/g, "\n"), "latin1");
  pageMark.update(Buffer.concat([Buffer.from(`${name} ${raw.length} `), raw]));
  if (name !== "vercel.json") { if (!Buffer.from(raw.toString("utf8")).equals(raw)) throw new Error(`${name} is not text`); pageParts.push([name, raw.toString("utf8")]); }
}
const page = `const NEON_SCHEMA = ${JSON.stringify(statements)};\nconst PAGE_VERSION = ${JSON.stringify(pageMark.digest("hex").slice(0, 16))};\nconst PAGE_CONFIG = ${JSON.stringify(JSON.parse(read("../web/dist/vercel.json")))};\nconst PAGE_FILES = ${JSON.stringify(zlib.gzipSync(JSON.stringify(pageParts), { level: 9 }).toString("base64"))};\n`;
const version = { version: read("../app/version.txt").trim(), build: "Scriptable" };
write("Loda Tracker.js", `${head("box")}${lodaPage}const VERSION = ${JSON.stringify(version)};\nconst PAGE_HTML = ${JSON.stringify(html)};\n${read("core.js").replace(/^if \(typeof module.*\n/m, "")}\n${page}${read("online.js")}\n${read("../app/ui/pickup.js")}\n${read("tracker.js")}`);
