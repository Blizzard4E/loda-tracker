/* Neon and Vercel, as app/neon.py and app/vercel.py do it on the PC, for Scriptable.
   NEON_SCHEMA, PAGE_VERSION, PAGE_CONFIG and PAGE_FILES come from ios/build.js. Messages in an Error with `safe` may be shown. */
const NEON = "loda-tracker-neon", READER = "loda_reader";
const plain = (words) => Object.assign(new Error(words), { safe: true });
const words = (e, other) => (e && e.safe ? e.message : other || "That didn't work. Try again.");
/* 122 random bits each, made by iOS */
const randomHex = (n) => { let s = ""; while (s.length < n) s += UUID.string().replace(/-/g, "").replace(/^(.{12}).(.{3}).(.{15})$/, "$1$2$3").toLowerCase(); return s.slice(0, n); };
const secret = (bytes) => { const A = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_", bits = [...randomHex(bytes * 2)].map((c) => parseInt(c, 16).toString(2).padStart(4, "0")).join(""); return bits.match(/.{6}/g).map((b) => A[parseInt(b, 2)]).join(""); };

/* ---------- Neon ---------- */
function parseDsn(text) {
  const m = /postgres(?:ql)?:\/\/[^\s'"]+/.exec(text || "");
  if (!m) throw plain("That isn't a connection string. It starts with postgresql://");
  const u = /^postgres(?:ql)?:\/\/(?:([^:@/]*)(?::([^@/]*))?@)?([^/?#:@]*)(?::\d+)?(?:\/([^?#]*))?/.exec(m[0]) || [], [, user, password, host, name] = u;
  if (!/^[a-z0-9.-]+\.neon\.tech$/.test(host || "")) throw plain("That connection string isn't from Neon. The address in it ends with neon.tech");
  if (!user || !password || !name) throw plain("That connection string isn't complete. Copy the whole line again.");
  if (/^\*+$/.test(password)) throw plain("The password in it is hidden. Click Show password in Neon, then copy it again.");
  return { user, password, name, host: host.replace("-pooler.", "."), get text() { return `postgresql://${this.user}:${this.password}@${this.host}/${this.name}`; } };
}
const connected = () => Keychain.contains(NEON);
const savedDsn = () => { if (!connected()) throw plain("Connect Neon first."); return parseDsn(Keychain.get(NEON)); };

function explain(code, message) {
  if (/^28/.test(code) || /password|authentication/i.test(message)) return "Neon didn't accept that password. Copy the connection string again and paste the whole line.";
  if (code === "3D000" || /database .* does not exist/.test(message)) return "That database no longer exists in Neon. Copy the connection string again.";
  if (code === "42P01") return "The backup is gone from your Neon database. Disconnect, then connect again to make a new one.";
  if (code === "42501") return "That Neon login isn't allowed to set up the backup. Use the database owner's connection string.";
  if (code === "53100") return "Your Neon database is full. Free up space in Neon, or connect a new project.";
  return `Neon refused the request${/^\w{5}$/.test(code) ? ` (code ${code})` : ""}.`;
}
/* One question, or several that all happen or none: [[text, values], ...]. Returns the rows of each. */
async function sql(dsn, questions, patience) {
  let r, answer;
  try {
    r = new Request(`https://${dsn.host}/sql`);
    r.method = "POST"; r.timeoutInterval = patience || 25;
    r.headers = { "Content-Type": "application/json", "Neon-Connection-String": dsn.text };
    r.onRedirect = () => null; // the login goes to Neon only
    const all = questions.map(([query, params]) => ({ query, params: params || [] }));
    r.body = JSON.stringify(all.length === 1 ? all[0] : { queries: all });
    answer = await r.loadJSON();
  } catch (e) { throw plain("Neon can't be reached. Check the internet connection and try again."); } // never the words of this one: they can hold the login
  const results = questions.length === 1 ? [answer] : answer && answer.results;
  if (!Array.isArray(results) || results.length !== questions.length || !results.every((x) => x && Array.isArray(x.rows))) throw plain(explain(String((answer && answer.code) || ""), String((answer && answer.message) || "")));
  return results.map((x) => x.rows);
}
const json = (x) => (typeof x === "string" ? JSON.parse(x) : x);

const MARK = "(to_char(saved_at AT TIME ZONE 'UTC', 'YYYYMMDDHH24MISSUS') || md5(data::text))";
async function readBackup(dsn, patience) {
  const [row] = (await sql(dsn, [[`SELECT data::text AS data, ${MARK} AS mark, to_char(saved_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') AS saved_at FROM public.loda_backup WHERE id = 1`]], patience))[0];
  return row ? { data: json(row.data), mark: row.mark, saved_at: row.saved_at } : null;
}
/* The backup and the shared items, in one statement. Only over the copy that was read (`mark`): if another device saved
   meanwhile, or is saving now, nothing is written and the answer is 0. mark null: only if there is none yet. */
const writeBackup = (data, items, mark, anyway) => [`WITH saved AS (${mark && !anyway ? `UPDATE public.loda_backup SET data = $1::jsonb, saved_at = now() WHERE id = 1 AND ${MARK} = $3 RETURNING 1`
  : `INSERT INTO public.loda_backup VALUES (1, $1::jsonb, now()) ON CONFLICT (id) DO ${anyway ? "UPDATE SET data = excluded.data, saved_at = excluded.saved_at" : "NOTHING"} RETURNING 1`}),
  gone AS (DELETE FROM public.loda_items WHERE EXISTS (SELECT 1 FROM saved) AND no NOT IN (SELECT x->>'no' FROM jsonb_array_elements($2::jsonb) x)),
  put AS (INSERT INTO public.loda_items SELECT x->>'no', x->'item', ARRAY(SELECT jsonb_array_elements_text(x->'tags')) FROM jsonb_array_elements($2::jsonb) x WHERE EXISTS (SELECT 1 FROM saved)
    ON CONFLICT (no) DO UPDATE SET item = excluded.item, tags = excluded.tags)
  SELECT count(*)::int AS saved FROM saved`, [JSON.stringify(data), JSON.stringify(items), ...(mark && !anyway ? [mark] : [])]];

const isoNow = () => LodaCore.now();
const neonState = (changes) => change((db) => { db.neon = Object.assign({}, db.neon, changes); });
let line = Promise.resolve(); // one thing at a time with the database
const inLine = (work) => { const r = line.then(work); line = r.catch(() => {}); return r; };

/* Take in what other devices saved, then save the result. */
async function syncNow(dsn, patience) {
  for (let n = 0; n < 5; n++) {
    const there = await readBackup(dsn, patience);
    if (there) change((db) => LodaCore.mergeOnline(db, there.data)); // safe to stop after this: it only made this device newer
    const db = load(), data = LodaCore.exportData(db, there && there.data);
    if (!data.sync_id) data.sync_id = randomHex(16);
    if (there && LodaCore.same(data, there.data)) return neonState({ backed_up_at: isoNow(), error: null });
    const [row] = (await sql(dsn, [writeBackup(data, LodaCore.sharedItems(db), there && there.mark)], patience))[0];
    if (Number(row.saved) === 1) return change((now) => { now.synced = LodaCore.agreed(data); now.neon = Object.assign({}, now.neon, { backed_up_at: isoNow(), error: null }); });
    await pause(300 + Math.random() * 700); // another device was first: look again
  }
  throw plain("Another device is saving at the same time. It tries again after the next change or check.");
}
/* Never throws: orders and checks must work the same whatever happens here. */
const sync = (patience) => inLine(async () => {
  if (!connected()) return false;
  try { await syncNow(savedDsn(), patience); note("Neon: in step"); return true; }
  catch (e) { const why = words(e, "The backup didn't work this time."); note(`Neon: ${why}`); neonState({ error: why }); return false; }
});
/* For a widget: only look, quickly. */
const pull = (patience) => inLine(async () => {
  try { const there = connected() && (await readBackup(savedDsn(), patience)); if (there) change((db) => LodaCore.mergeOnline(db, there.data)); } catch (e) { /* the widget shows what is here */ }
});

const hasReader = async (dsn) => (await sql(dsn, [["SELECT 1 AS one FROM pg_catalog.pg_roles WHERE rolname = $1", [READER]]]))[0].length > 0;
async function stopSharingSql(dsn) {
  return [["UPDATE public.loda_shares SET revoked = now() WHERE revoked IS NULL"], ["UPDATE public.loda_backup SET data = data #- '{settings,vercel}'"],
    ...((await hasReader(dsn)) ? [[`REVOKE ALL ON FUNCTION public.get_share(text) FROM ${READER}`], [`ALTER ROLE ${READER} NOLOGIN PASSWORD '${secret(33)}'`]] : [])];
}
const stopSharing = async (dsn) => sql(dsn, await stopSharingSql(dsn));
/* A fresh login for the sharing page, that can run get_share and nothing else. */
async function allowPage(dsn) {
  const password = secret(33);
  await sql(dsn, [[`${(await hasReader(dsn)) ? "ALTER" : "CREATE"} ROLE ${READER} LOGIN NOINHERIT PASSWORD '${password}'`], [`GRANT USAGE ON SCHEMA public TO ${READER}`], [`GRANT EXECUTE ON FUNCTION public.get_share(text) TO ${READER}`]]);
  return `postgresql://${READER}:${password}@${dsn.host.replace(".", "-pooler.")}/${dsn.name}?sslmode=verify-full`;
}
async function shares(dsn) {
  const [rows] = await sql(dsn, [["SELECT id, all_tags, to_json(tags)::text AS tags, to_char(created AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') AS created FROM public.loda_shares WHERE revoked IS NULL ORDER BY loda_shares.created DESC, id"]]);
  return rows.map((r) => ({ ...r, tags: json(r.tags) }));
}
async function addShare(dsn, tags, all) {
  tags = [...new Set(tags || [])].sort();
  if (!!all === tags.length > 0) throw plain("Pick at least one tag, or All tags.");
  await syncNow(dsn); // so the link never shows an older state
  if (!tags.every((t) => t in load().tags)) throw plain("Your tags just changed on another device. Pick them again.");
  const id = secret(24);
  await sql(dsn, [["INSERT INTO public.loda_shares (id, all_tags, tags) VALUES ($1, $2::boolean, ARRAY(SELECT jsonb_array_elements_text($3::jsonb)))", [id, String(!!all), JSON.stringify(tags)]]]);
  return id;
}
const endShare = (dsn, id) => sql(dsn, [["UPDATE public.loda_shares SET revoked = now() WHERE id = $1 AND revoked IS NULL", [id]]]);

let newDsn = null; // pasted, waiting for "merge, online or this one?"
async function neonConnect(text, choice) {
  if (connected()) throw plain("Neon is already connected.");
  const dsn = text !== null && text !== undefined ? parseDsn(text) : newDsn;
  if (!dsn || ![undefined, null, "combine", "restore", "replace"].includes(choice)) throw plain("Paste the connection string again.");
  const made = (await sql(dsn, [["SELECT (to_regclass('public.loda_backup') IS NOT NULL)::text AS made"]]))[0][0].made === "true", there = made ? await readBackup(dsn) : null;
  if (there && !choice) {
    LodaCore.checked(there.data);
    newDsn = dsn;
    const db = load();
    return { exists: there.saved_at, online: LodaCore.amount(there.data.orders, there.data.tags), here: LodaCore.amount(db.orders, db.tags) };
  }
  if (files.fileExists(at("data.json"))) files.writeString(at("data.before-neon.json"), files.readString(at("data.json")));
  await sql(dsn, NEON_SCHEMA.map((q) => [q]));
  if (choice === "restore") change((db) => LodaCore.takeOnly(db, there.data));
  else if (choice === "combine") { change((db) => { db.synced = null; }); await syncNow(dsn); }
  else {
    const db = change((x) => { x.vercel = null; return x; }), data = Object.assign(LodaCore.exportData(db), { sync_id: randomHex(16) }); // new, so other devices don't take what is missing for deleted
    await sql(dsn, [...(await stopSharingSql(dsn)), writeBackup(data, LodaCore.sharedItems(db), null, true)]);
    change((x) => { x.synced = LodaCore.agreed(data); });
  }
  Keychain.set(NEON, dsn.text);
  neonState({ backed_up_at: isoNow(), error: null });
  newDsn = null;
  return { ok: true };
}
async function neonDisconnect(all) {
  if (!connected()) return;
  const dsn = savedDsn();
  if (all) {
    const reader = await hasReader(dsn);
    await sql(dsn, [...(await stopSharingSql(dsn)), ["DROP FUNCTION public.get_share(text)"], ["DROP TABLE public.loda_backup, public.loda_items, public.loda_shares"]]);
    if (reader) await sql(dsn, [[`REVOKE ALL ON SCHEMA public FROM ${READER}`], [`DROP ROLE ${READER}`]]).catch(() => {}); // used by something else too; it is already locked out
  } else if (load().vercel) await stopSharing(dsn); // if this fails the links still work, so stay connected and say so
  Keychain.remove(NEON);
  change((db) => { db.neon = null; db.synced = null; db.vercel = null; });
}

/* ---------- Vercel ---------- */
const VERCEL = "https://api.vercel.com", PAGE_NAME = "loda-share-", PAGE_SECRET = "LODA_READER_URL";
const REGIONS = { "us-east-1": "iad1", "us-east-2": "cle1", "us-west-2": "pdx1", "eu-central-1": "fra1", "eu-west-2": "lhr1", "ap-southeast-1": "sin1", "ap-southeast-2": "syd1", "sa-east-1": "gru1" };
async function vercelClient(token) {
  token = String(token || "").trim();
  if (!/^[\w.-]{20,300}$/.test(token)) throw plain("That isn't a Vercel token. Copy the whole token and paste it here.");
  const call = async (method, path, body, query, ok = [200, 201, 202, 204]) => {
    const q = Object.entries({ ...query, ...(call.team ? { teamId: call.team } : {}) }).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
    const r = new Request(VERCEL + path + (q ? `?${q}` : ""));
    r.method = method; r.timeoutInterval = 60; r.onRedirect = () => null;
    r.headers = { Authorization: `Bearer ${token}`, ...(body ? { "Content-Type": "application/json" } : {}) };
    if (body) r.body = JSON.stringify(body);
    let text;
    try { text = await r.loadString(); } catch (e) { if (!(r.response && r.response.statusCode === 204)) throw plain("Vercel can't be reached. Check the internet connection and try again."); }
    const code = r.response.statusCode;
    let answer = {};
    try { answer = JSON.parse(text) || {}; } catch (e) { /* no words, or not ours */ }
    if (ok.includes(code)) return answer;
    if (code === 401 || code === 403) throw plain("Vercel didn't accept that token. Make a new one and paste it here.");
    if (code === 402 || code === 429) throw plain("Your Vercel account has reached a limit. Check it on vercel.com, then try again.");
    throw plain(`Vercel refused the request (code ${code}).`);
  };
  const { user } = await call("GET", "/v2/user", null, {}, [200, 403]);
  if (user) call.team = user.defaultTeamId || null;
  else { // a token for one team can't read the user
    const [team] = (await call("GET", "/v2/teams")).teams || [];
    if (!team) throw plain("That token can't create projects. Make a new one with access to your account.");
    call.team = team.id;
  }
  return call;
}
/* The built page. It is packed in this script; a hidden web page unpacks it, as Scriptable itself can't. */
async function pageFiles(host) {
  const web = new WebView();
  await web.loadHTML("<!doctype html><title>unpack</title>");
  await web.evaluateJavaScript(`window.__files = null; (async () => {
    if (!window.DecompressionStream) { window.__files = "old"; return; }
    const raw = Uint8Array.from(atob(${JSON.stringify(PAGE_FILES)}), (c) => c.charCodeAt(0));
    window.__files = await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream("gzip"))).text().then((t) => JSON.stringify(JSON.parse(t).map(([file, text]) => {
      const bytes = new TextEncoder().encode(text); let s = "";
      for (let i = 0; i < bytes.length; i += 8192) s += String.fromCharCode(...bytes.subarray(i, i + 8192));
      return { file, data: btoa(s), encoding: "base64" };
    })));
  })().catch(() => { window.__files = "bad"; }); 1`, false);
  let text = null;
  for (let i = 0; i < 100 && !text; i++) { await pause(200); text = await web.evaluateJavaScript("window.__files", false); }
  if (!text || text === "bad" || text === "old") throw plain(text === "old" ? "Setting up the sharing page needs iOS 16.4 or newer. You can also do it on your PC." : "The sharing page is missing from this copy of Loda Tracker. Get the script again.");
  const region = (Object.entries(REGIONS).find(([k]) => host.includes(`.${k}.`)) || [])[1];
  const config = JSON.stringify(region ? { ...PAGE_CONFIG, regions: [region] } : PAGE_CONFIG);
  return [...JSON.parse(text), { file: "vercel.json", data: Data.fromString(config).toBase64String(), encoding: "base64" }];
}
const visit = async (url) => { // like any visitor, without a login
  const r = new Request(url);
  r.timeoutInterval = 30; r.onRedirect = () => null; r.headers = { "Cache-Control": "no-cache" };
  try { return { text: await r.loadString(), code: r.response.statusCode, headers: Object.fromEntries(Object.entries(r.response.headers || {}).map(([k, v]) => [k.toLowerCase(), v])) }; } catch (e) { return null; }
};
const pageOpens = async (url) => { const r = await visit(`${url}/s/check`); return !!r && r.code === 200 && r.text.includes("<title>Shared orders</title>") && (r.headers["content-security-policy"] || "").includes("default-src 'none'"); };
async function until(test, seconds) { for (const end = Date.now() + seconds * 1000; ;) { if (await test()) return true; if (Date.now() > end) return false; await pause(2000); } }
async function dataArrives(url, dsn) { // a real link, for a moment; with no tagged orders there is nothing to try with
  if (!LodaCore.sharedItems(load()).length) return true;
  const id = await addShare(dsn, [], true);
  try { return await until(async () => { const r = await visit(`${url}/api/share?id=${id}`); try { return r.code === 200 && JSON.parse(r.text).items.length > 0; } catch (e) { return false; } }, 30); }
  finally { await endShare(dsn, id); }
}
async function pageAddress(call, project) {
  const names = ((await call("GET", `/v9/projects/${project}/domains`)).domains || []).filter((d) => d.name.endsWith(".vercel.app") && !d.redirect).map((d) => d.name);
  return names.length ? "https://" + names.sort((a, b) => a.length - b.length)[0] : null;
}
async function findPages(call) {
  const found = [];
  for (const p of (await call("GET", "/v9/projects", null, { search: PAGE_NAME, limit: 100 })).projects || []) {
    if (!/^loda-share-[0-9a-f]{6}$/.test(p.name || "") || !((await call("GET", `/v9/projects/${p.id}/env`)).envs || []).some((e) => e.key === PAGE_SECRET)) continue;
    const url = await pageAddress(call, p.id);
    if (url) found.push({ project: p.id, name: p.name, url });
  }
  return found;
}
async function deploy(call, project, name, page) {
  const { id } = await call("POST", "/v13/deployments", { name, project, target: "production", files: page, projectSettings: { framework: null } });
  let now = "";
  const built = await until(async () => { now = (await call("GET", `/v13/deployments/${id}`)).readyState; return ["READY", "ERROR", "CANCELED"].includes(now); }, 300);
  if (!built || now !== "READY") throw plain("Vercel couldn't put the page online. Try again later.");
}
async function setUpPage(call, dsn, reuse) {
  const page = await pageFiles(dsn.host);
  let project, name;
  if (reuse) {
    const old = (await findPages(call)).find((p) => p.project === reuse);
    if (!old) throw plain("That page is no longer in your Vercel account. Connect again.");
    ({ project, name } = old);
  } else {
    name = PAGE_NAME + randomHex(6);
    project = (await call("POST", "/v11/projects", { name, framework: null, ssoProtection: { deploymentType: "prod_deployment_urls_and_all_previews" } })).id;
  }
  try {
    const made = (await call("POST", `/v10/projects/${project}/env`, { key: PAGE_SECRET, value: await allowPage(dsn), type: "sensitive", target: ["production"] }, reuse ? { upsert: "true" } : {})).created || {};
    if ((Array.isArray(made) ? made[0] || {} : made).type !== "sensitive") throw plain("Vercel didn't store the database login as a secret, so the setup was stopped.");
    await deploy(call, project, name, page);
    const url = await pageAddress(call, project);
    if (!url) throw plain("Vercel gave the page no address. Try again later.");
    if (!(await until(() => pageOpens(url), 20))) {
      await call("PATCH", `/v9/projects/${project}`, { ssoProtection: null }); // it asks visitors to log in
      if (!(await until(() => pageOpens(url), 40))) throw plain("The page is online but doesn't open without a Vercel login, so the setup was undone.");
    }
    if (!(await dataArrives(url, dsn))) throw plain("The page is online but can't read from Neon, so the setup was undone. Try again.");
    return { url, project, team: call.team, page: PAGE_VERSION };
  } catch (e) {
    for (const undo of [() => stopSharing(dsn), () => !reuse && call("DELETE", `/v9/projects/${project}`)]) try { await undo(); } catch (x) { note("sharing page: undoing a step failed"); }
    throw e;
  }
}

/* ---------- what the screens can ask for: the same names and answers as in app/main.py ---------- */
let heldToken = null; // only while choosing between pages
const needPage = () => { const v = load().vercel; if (!v) throw plain("Connect Vercel first."); return v; };
const ONLINE = {
  neon_connect: neonConnect,
  neon_cancel: async () => { newDsn = null; },
  neon_disconnect: neonDisconnect,
  async vercel_connect(token, choice) {
    const dsn = savedDsn();
    await syncNow(dsn);
    if (load().vercel) throw plain("The sharing page is already connected.");
    const call = await vercelClient(token || heldToken), pages = choice ? [] : await findPages(call);
    heldToken = null;
    if (pages.length) { heldToken = token; return { pages }; }
    const v = await setUpPage(call, dsn, choice && choice !== "new" ? choice : null);
    change((db) => { db.vercel = v; });
    await syncNow(dsn).catch(() => {}); // the backup remembers the address, for other devices
  },
  async vercel_update(token) {
    const v = needPage(), dsn = savedDsn(), page = await pageFiles(dsn.host), call = await vercelClient(token);
    call.team = v.team || call.team;
    const project = await call("GET", `/v9/projects/${v.project}`, null, {}, [200, 404]);
    if (!project.name) throw plain("That page isn't in this Vercel account. Use a token from the account you connected.");
    await deploy(call, v.project, project.name, page);
    if (!(await until(() => pageOpens(v.url), 40))) throw plain("The page was updated, but it doesn't open yet. Check it in a few minutes.");
    change((db) => { db.vercel = { ...v, page: PAGE_VERSION }; });
    await syncNow(dsn).catch(() => {});
  },
  async vercel_disconnect(token) {
    const v = load().vercel;
    if (!v) return;
    const dsn = savedDsn();
    await stopSharing(dsn);
    change((db) => { db.vercel = null; });
    await syncNow(dsn).catch(() => {});
    if (!token) return;
    try { const call = await vercelClient(token); call.team = v.team || call.team; await call("DELETE", `/v9/projects/${v.project}`, null, {}, [200, 204, 404]); }
    catch (e) { return { ok: true, note: `All links are off, but the page wasn't deleted. ${words(e)} You can also delete the project on vercel.com.` }; }
  },
  list_shares: async () => ({ shares: load().vercel ? await shares(savedDsn()) : [] }),
  add_share: async (tags, all) => { needPage(); return { id: await addShare(savedDsn(), tags, all === true) }; },
  end_share: async (id) => { await endShare(savedDsn(), id); },
};
const online = (name, args) => inLine(async () => {
  try { return (await ONLINE[name](...args)) || { ok: true }; } catch (e) { note(`${name}: ${words(e)}`); return { error: words(e) }; }
});
