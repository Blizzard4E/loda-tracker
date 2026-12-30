/* What app/store.py does on the PC, for the iPad: orders, tags, check results and the view the screens show.
   Runs in Scriptable and in the page. `db` is plain JSON: {orders, tags, latest, settings, errors,
   synced (what this device and Neon last both had), neon (when that was), vercel (the sharing page)}. */
const LodaCore = (() => {
  "use strict";
  const STEPS = [["Chinese warehouse receipt", "china"], ["QC inspection and storage", "china"], ["Sent to overseas warehouse", "transit"],
    ["declare at customs", "transit"], ["Customs release", "transit"], ["Expected to arrive in Cambodia", "transit"],
    ["Arrived at the terminal, to be shipped", "arrived"], ["Load and send to", "arrived"], ["Overseas warehouse receipt", "arrived"],
    ["Self pickup", "picked"], ["Customer has receipt", "picked"]];
  const STAGES = { china: "At China warehouse", transit: "On the way", arrived: "Arrived in Cambodia", ready: "Ready for pickup", picked: "Picked up", missing: "Not in Loda", unchecked: "Not checked yet" };
  const STATE_STAGE = { "Waiting for storage": "china", "Warehousing": "china", "Has been sent overseas": "transit", "Signed overseas": "arrived", "Overseas has been released": "picked" };
  const PALETTE = ["#e5484d", "#f76b15", "#ffb224", "#e2c044", "#a3c94a", "#4cc38a", "#12a594", "#05a2c2", "#3e9ff0", "#3e63dd", "#6e56cf",
    "#8e4ec6", "#ab4aba", "#d6409f", "#e93d82", "#ff7f7f", "#c2864a", "#978365", "#6b8e23", "#d4a017", "#7fa7ff", "#8b8d98"];
  const PICKUP = /\bYour order\s*:\s*([A-Z0-9-]+)\s*,\s*box number\s*:\s*(Z\d+)\s+has arrived at\s+([^,]+),\s*please set the pick[- ]?up method\b/i;
  const NOT_RECEIVED = "Waiting for storage", KEEP_ERRORS = 20;

  const two = (n) => String(n).padStart(2, "0");
  const stamp = (d, between) => `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}${between}${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`;
  const now = () => stamp(new Date(), "T"), lodaNow = () => stamp(new Date(), " ");
  const empty = () => ({ orders: {}, tags: {}, latest: {}, settings: { theme: "dark", filter: {}, login_failures: 0 }, errors: [] });
  const starts = (event, words) => event.toLowerCase().startsWith(words.toLowerCase());

  function autoColor(name) {
    let n = 0;
    for (const ch of name.toLowerCase()) n = (Math.imul(n, 31) + ch.codePointAt(0)) >>> 0;
    return PALETTE[n % PALETTE.length];
  }
  const newId = () => "xxxxxxxx-xxxx-4xxx-8xxx-xxxxxxxxxxxx".replace(/x/g, () => Math.floor(Math.random() * 16).toString(16));

  /* ---------- one package ---------- */
  const readySince = (p) => (p.pickup_notice ? p.pickup_notice.time : p.ready_since);
  const collected = (timeline) => { const t = lodaNow(); return timeline.some((e) => e.time <= t && (starts(e.event, "self pickup") || starts(e.event, "customer has receipt"))); };
  const realSteps = (p) => JSON.stringify((p.timeline || []).filter((e) => !e.event.startsWith("Expected")).map((e) => [e.time, e.event]));

  function describe(p) {
    const tl = p.timeline || [], t = lodaNow();
    const real = tl.filter((e) => !e.event.startsWith("Expected") && e.time <= t);
    const est = tl.find((e) => e.event.startsWith("Expected")), latest = real[real.length - 1] || null;
    const step = latest && STEPS.find(([name]) => starts(latest.event, name.slice(0, 18)));
    const card = STATE_STAGE[p.state];
    let stage = step ? step[1] : null;
    if (card === "picked" || collected(real)) stage = "picked";
    else if (readySince(p)) stage = "ready";
    else if (card === "arrived") stage = "arrived";
    else stage = stage || card || "transit";
    return {
      stage, step: latest ? tl.indexOf(latest) + 1 : 0, steps_total: STEPS.length, latest,
      pickup_notice: stage === "ready" ? p.pickup_notice || null : null, ready_since: stage === "ready" ? readySince(p) : null,
      eta: est && est.time > t && ["china", "transit"].includes(stage) ? est.time.slice(0, 10) : null,
      shipment: (tl.find((e) => e.shipment) || {}).shipment || null,
    };
  }

  /* store.expected_pickups */
  const MESSAGE_AFTER = 225, ARRIVAL = "Overseas warehouse receipt";
  const TRIP_DAYS = [["Sent to overseas warehouse", 4, 6], ["QC inspection and storage", 4, 7], ["Chinese warehouse receipt", 4, 7]];
  function expectedPickups(packages) {
    const stepTime = (p, name) => ((p.timeline || []).find((e) => starts(e.event, name.slice(0, 18))) || {}).time;
    const minutes = (t) => Number(t.slice(11, 13)) * 60 + Number(t.slice(14, 16)), dayNo = (t) => Date.parse(`${t.slice(0, 10)}T00:00:00Z`) / 864e5;
    const toDay = (n) => new Date(n * 864e5).toISOString().slice(0, 10);
    const came = packages.map((p) => [p, stepTime(p, ARRIVAL)]).filter(([, t]) => t), usual = came.map(([, t]) => minutes(t)).sort((a, b) => a - b);
    const trips = TRIP_DAYS.map(([name, least, most]) => {
      const days = came.filter(([p]) => stepTime(p, name)).map(([p, t]) => dayNo(t) - dayNo(stepTime(p, name)));
      return days.length >= 3 ? [name, Math.min(...days), Math.max(...days)] : [name, least, most];
    });
    const out = {};
    for (const p of packages) {
      if (!["china", "transit", "arrived"].includes(describe(p).stage)) continue;
      const arrived = stepTime(p, ARRIVAL), day = arrived || ((p.timeline || []).find((e) => e.event.startsWith("Expected")) || {}).time;
      if (day) {
        let at = arrived ? minutes(arrived) : usual.length ? usual[Math.floor((usual.length - 1) / 2)] : null;
        if (at !== null) at = Math.min(Math.floor((at + MESSAGE_AFTER) / 30) * 30, 1410);
        out[p.no] = { from: day.slice(0, 10), to: day.slice(0, 10), time: at === null ? null : `${two(Math.floor(at / 60))}:${two(at % 60)}`, sure: true };
        continue;
      }
      const trip = trips.find(([name]) => stepTime(p, name));
      if (trip) { const first = dayNo(stepTime(p, trip[0])); out[p.no] = { from: toDay(first + trip[1]), to: toDay(first + trip[2]), time: null, sure: false }; }
    }
    return out;
  }

  /* ---------- a finished check ---------- */
  const finished = (db) => Object.fromEntries((db.latest.packages || []).filter((p) => collected(p.timeline || [])).map((p) => [p.no, p]));

  function addPickups(packages, messages) {
    if (!messages) return;
    const found = new Map();
    for (const [body, time] of messages) {
      const m = PICKUP.exec(String(body).replace(/\s+/g, " ").trim());
      if (!m || !/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(time)) continue;
      const no = m[1].toUpperCase(), box = m[2].toUpperCase(), key = `${no} ${box}`;
      if (!found.has(key) || found.get(key).time < time) found.set(key, { no, box, place: m[3].trim(), time });
    }
    for (const p of packages) {
      if (p.state === NOT_RECEIVED || describe(p).stage === "picked") continue;
      const boxes = p.timeline.filter((e) => e.shipment).map((e) => e.shipment.toUpperCase());
      const mine = [...found.values()].filter((n) => n.no === p.no.toUpperCase() && (!boxes.length || boxes.includes(n.box)) && n.time >= (p.record_time || ""));
      if (mine.length === 1) p.pickup_notice = { box: mine[0].box, place: mine[0].place, time: mine[0].time };
    }
  }

  /* Returns how many packages are new or changed. */
  function saveCheck(db, seen, messages) {
    const done = finished(db), prev = Object.fromEntries((db.latest.packages || []).map((p) => [p.no, p])), at = now();
    const packages = seen.map((p) => (p.timeline === null ? Object.assign({}, done[p.no], { state: p.state, record_time: p.record_time }) : p));
    addPickups(packages, messages);
    let different = 0;
    for (const p of packages) {
      const old = prev[p.no], notice = old && old.pickup_notice, same = old && p.record_time === old.record_time && p.state !== NOT_RECEIVED;
      if (notice && !p.pickup_notice && same && p.timeline.every((e) => !e.shipment || e.shipment.toUpperCase() === notice.box)) p.pickup_notice = notice;
      else if (same && old.ready_since && !p.pickup_notice) p.ready_since = old.ready_since;
      if (readySince(p) && describe(p).stage === "picked") { delete p.pickup_notice; delete p.ready_since; }
      const changed = !old || realSteps(old) !== realSteps(p) || old.state !== p.state || readySince(old) !== readySince(p)
        || (notice && JSON.stringify(notice) !== JSON.stringify(p.pickup_notice));
      if (changed) different += 1;
      p.changed_at = changed ? at : old.changed_at || at;
      if (!db.orders[p.no]) db.orders[p.no] = { name: "", tags: [], added: at, auto: true };
    }
    db.latest = { checked_at: at, packages };
    return different;
  }

  function addError(db, reason, step, report) {
    db.errors.unshift({ id: now(), at: now(), reason, step, report, kind: "failed", seen: false });
    db.errors.length = Math.min(db.errors.length, KEEP_ERRORS);
  }

  /* ---------- changes from the screens ---------- */
  function tagId(db, name) {
    const known = Object.keys(db.tags).find((i) => db.tags[i].name === name);
    if (known) return known;
    const i = newId();
    db.tags[i] = { name, color: autoColor(name) };
    return i;
  }
  function saveOrder(db, no, name, tags, oldNo) {
    no = String(no || "").trim().toUpperCase().replace("NO:", "").trim();
    if (!no) return { error: "tracking number is empty" };
    if (oldNo && oldNo !== no) delete db.orders[oldNo];
    const o = db.orders[no] || { name: "", tags: [], added: now() };
    if (name !== null && name !== undefined) o.name = name.trim();
    if (tags) o.tags = [...new Set(tags.map((x) => x.trim()).filter(Boolean))].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase())).map((x) => tagId(db, x));
    db.orders[no] = o;
    return { ok: true, no };
  }
  function renameTag(db, i, name) {
    name = String(name || "").trim();
    if (!name) return { error: "Enter a name." };
    if (!db.tags[i]) return { error: "That tag no longer exists." };
    if (Object.keys(db.tags).some((k) => k !== i && db.tags[k].name === name)) return { error: `You already have a tag called ${name}.` };
    db.tags[i].name = name;
    return { ok: true };
  }
  function setTagColor(db, i, color) {
    if (!db.tags[i]) return { error: "That tag no longer exists." };
    if (color && !/^#[0-9a-f]{6}$/i.test(color)) return { error: "That isn't a colour." };
    db.tags[i].color = color || autoColor(db.tags[i].name);
    return { ok: true };
  }

  /* ---------- in step with the copy in Neon: the same rules as in store.py ---------- */
  const DATA_VERSION = 2, isMap = (x) => !!x && typeof x === "object" && !Array.isArray(x), copy = (x) => JSON.parse(JSON.stringify(x));
  const sorted = (x) => (Array.isArray(x) ? x.map(sorted) : isMap(x) ? Object.fromEntries(Object.keys(x).sort().map((k) => [k, sorted(x[k])])) : x === undefined ? null : x);
  const same = (a, b) => JSON.stringify(sorted(a)) === JSON.stringify(sorted(b));
  const unfilled = (x) => !x || (typeof x === "object" && !Object.keys(x).length);

  /* store._merge */
  function merge(base, mine, theirs) {
    const out = {};
    for (const k of new Set([...Object.keys(theirs), ...Object.keys(mine)])) {
      const [b, m, t] = [base[k] ?? null, mine[k] ?? null, theirs[k] ?? null];
      const v = same(m, t) || same(t, b) ? m : same(m, b) ? t : isMap(m) && isMap(t) ? merge(isMap(b) ? b : {}, m, t)
        : m === null || (b === null && unfilled(m)) ? t : m;
      if (v !== null) out[k] = v;
    }
    return out;
  }

  /* store._one_tag_per_name */
  function oneTagPerName(t, theirs) {
    const moved = {}, names = {};
    for (const i of Object.keys(t).sort((a, b) => (a in theirs ? 0 : 1) - (b in theirs ? 0 : 1) || (a < b ? -1 : 1))) {
      const name = t[i].name;
      if (!Object.hasOwn(names, name)) names[name] = i;
      else if (!(i in theirs)) moved[i] = names[name];
      else {
        let n = 2;
        while (Object.values(t).some((x) => x.name === `${name} (${n})`)) n += 1;
        t[i].name = `${name} (${n})`;
        names[t[i].name] = i;
      }
    }
    for (const i of Object.keys(moved)) delete t[i];
    return moved;
  }

  const amount = (o, t) => ({ orders: Object.keys(o).length, named: Object.values(o).filter((x) => x.name).length, tagged: Object.values(o).filter((x) => (x.tags || []).length).length, tags: Object.keys(t).length });
  const fuller = (a, b) => { const x = a.named + a.tagged + a.tags, y = b.named + b.tagged + b.tags; return x > y || (x === y && a.orders > b.orders); };

  /* store._checked. An Error with `safe` may be shown as it is. */
  const refuse = (words) => { throw Object.assign(new Error(words), { safe: true }); };
  function checked(data) {
    if (isMap(data) && data.version > DATA_VERSION) refuse("That backup was saved by a newer Loda Tracker. Install the latest version on this device too.");
    const good = isMap(data) && data.version === DATA_VERSION && [data.orders, data.tags, data.latest, data.settings].every(isMap)
      && Object.values(data.tags).every((t) => isMap(t) && typeof t.name === "string" && /^#[0-9a-f]{6}$/i.test(t.color))
      && Object.values(data.orders).every((o) => isMap(o) && Array.isArray(o.tags) && o.tags.every((t) => t in data.tags))
      && (data.latest.packages || []).every((p) => isMap(p) && typeof p.no === "string" && Array.isArray(p.timeline));
    if (!good) refuse("The online backup is damaged, so it can't be used.");
    return data;
  }
  const agreed = (data) => ({ sync_id: data.sync_id ?? null, orders: data.orders, tags: data.tags, vercel: data.settings.vercel ?? null });

  /* Changes made on two sides since `base`, put together. No order is left without its tags. */
  function combine(base, mine, theirs, theirsFirst) {
    const [t, o] = theirsFirst ? [merge({}, theirs.tags, mine.tags), merge({}, theirs.orders, mine.orders)]
      : [merge(base.tags || {}, mine.tags, theirs.tags), merge(base.orders || {}, mine.orders, theirs.orders)];
    const orders = copy(o), known = { ...mine.tags, ...theirs.tags };
    for (const no of Object.keys(mine.orders)) { // new to each other: keep both's tags
      if (theirs.orders[no] && !(base.orders || {})[no]) orders[no].tags = [...new Set([...theirs.orders[no].tags, ...mine.orders[no].tags])];
    }
    const used = new Set(Object.values(orders).flatMap((x) => x.tags));
    return { orders, tags: copy({ ...Object.fromEntries(Object.entries(known).filter(([i]) => used.has(i))), ...t }) };
  }

  /* store.merge_online: bring what another device saved into `db`, and remember that copy as what both know. */
  function mergeOnline(db, data) {
    checked(data);
    data = copy(data);
    const base = db.synced && db.synced.sync_id === (data.sync_id ?? null) ? db.synced : {}, joining = !Object.keys(base).length;
    const { orders, tags } = combine(base, db, data, joining && fuller(amount(data.orders, data.tags), amount(db.orders, db.tags)));
    const moved = oneTagPerName(tags, data.tags);
    for (const o of Object.values(orders)) o.tags = [...new Set(o.tags.map((i) => moved[i] || i))];
    db.orders = orders; db.tags = tags;
    if ((data.latest.checked_at || "") > (db.latest.checked_at || "")) {
      const known = Object.fromEntries((db.latest.packages || []).map((p) => [p.no, p.pickup_notice]));
      db.latest = { ...data.latest, packages: (data.latest.packages || []).map((p) => (known[p.no] && known[p.no].time === p.ready_since ? { ...p, pickup_notice: known[p.no] } : p)) };
    }
    if (same(db.vercel, base.vercel) || (!db.vercel && joining)) db.vercel = data.settings.vercel ?? null;
    const f = db.settings.filter || {};
    if (moved[f.tag]) f.tag = moved[f.tag];
    db.synced = agreed(data);
  }

  /* Only the online copy, in place of what is here. */
  function takeOnly(db, data) {
    checked(data);
    data = copy(data);
    Object.assign(db, { orders: data.orders, tags: data.tags, latest: data.latest, vercel: data.settings.vercel ?? null, synced: agreed(data) });
    db.settings.filter = {};
    if (data.settings.theme) db.settings.theme = data.settings.theme;
  }

  /* store.export_data. `theirs`: the settings of the other devices are passed on untouched. */
  function exportData(db, theirs) {
    const packages = (db.latest.packages || []).map((p) => {
      const out = Object.fromEntries(["no", "state", "record_time", "changed_at", "timeline", "ready_since"].filter((k) => p[k] !== undefined).map((k) => [k, p[k]]));
      if (p.pickup_notice) out.ready_since = p.pickup_notice.time; // that it is ready, not where or which box
      return out;
    });
    const data = { version: DATA_VERSION, checked_at: db.latest.checked_at || null, orders: db.orders, tags: db.tags, latest: { ...db.latest, packages },
      settings: { ...(theirs ? theirs.settings : { theme: db.settings.theme }), vercel: db.vercel ?? null } };
    if (theirs && theirs.sync_id) data.sync_id = theirs.sync_id;
    return copy(data);
  }
  /* store.shared_items: tagged orders only, and Loda's words never as they are. */
  function sharedItems(db) {
    const event = (e) => ({ time: e.time, event: (STEPS.find(([n]) => starts(e.event, n.slice(0, 18))) || ["Status update"])[0] });
    return view(db).items.filter((i) => i.tags.length).map((i) => ({ no: i.no, tags: i.tags, item: {
      ...Object.fromEntries(["no", "name", "stage", "step", "steps_total", "eta", "changed_at", "pickup"].map((k) => [k, i[k] ?? null])), latest: i.latest ? event(i.latest) : null, timeline: i.timeline.map(event) } }));
  }

  /* ---------- what the screens and widgets show ---------- */
  function view(db) {
    const found = Object.fromEntries((db.latest.packages || []).map((p) => [p.no, p]));
    const pickups = expectedPickups(db.latest.packages || []);
    const byName = (a, b) => db.tags[a].name.toLowerCase().localeCompare(db.tags[b].name.toLowerCase());
    const items = Object.entries(db.orders).map(([no, o]) => {
      const p = found[no], item = { no, name: o.name || "", added: o.added, tags: (o.tags || []).filter((t) => db.tags[t]).sort(byName) };
      return p ? Object.assign(item, describe(p), { state: p.state, timeline: p.timeline || [], changed_at: p.changed_at, record_time: p.record_time, pickup: pickups[no] || null })
        : Object.assign(item, { stage: db.latest.checked_at ? "missing" : "unchecked", step: 0, steps_total: STEPS.length, timeline: [] });
    });
    const counts = Object.fromEntries(Object.keys(STAGES).map((k) => [k, items.filter((i) => i.stage === k).length]));
    const used = new Set(items.flatMap((i) => i.tags));
    return { items, counts, stages: STAGES, checked_at: db.latest.checked_at || null, last_run: null, tags: Object.keys(db.tags).sort(byName).map((i) => ({ ...db.tags[i], id: i, used: used.has(i) })) };
  }
  /* the same as phoneGroup() in phone.js and group_of() in mobile.py */
  const groupOf = (i) => (["ready", "picked"].includes(i.stage) ? i.stage : ["missing", "unchecked"].includes(i.stage) || (i.stage === "china" && !i.latest) ? "outside" : "way");

  return { empty, now, describe, finished, saveCheck, addError, saveOrder, renameTag, setTagColor, view, groupOf, autoColor, same, copy, amount, checked, agreed, combine, mergeOnline, takeOnly, exportData, sharedItems };
})();
if (typeof module !== "undefined") module.exports = LodaCore;
