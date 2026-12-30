/* How far a package is from pickup, in words. The PC and phone screens, the iPhone widgets and the sharing
   page all use this file. Android's widgets are drawn by Kotlin: PickupWords in Widgets.kt says the same. */
(() => {
  "use strict";
  const NAMES = ["China", "On way", "Arrived", "Ready", "Picked"];
  const AT = { china: 1, transit: 2, arrived: 3, ready: 4, picked: 5 };
  const two = (n) => String(n).padStart(2, "0");
  const today = () => { const d = new Date(); return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`; };
  const utc = (day) => { const [y, m, d] = day.split("-").map(Number); return new Date(Date.UTC(y, m - 1, d)); };
  const shift = (day, n) => new Date(utc(day).getTime() + n * 864e5).toISOString().slice(0, 10);

  /* {at: how many of the five stages it has reached, left: words}, or null for one Loda doesn't show */
  function stages(i) {
    if (!AT[i.stage]) return null;
    const at = i.stage === "china" && !i.latest ? 0 : AT[i.stage];
    const left = at === 0 ? "Not in storage yet" : at === 4 ? "Pick it up now" : at === 5 ? "Picked up" : `${4 - at} stage${at === 3 ? "" : "s"} to pickup`;
    return { at, left };
  }

  /* i.pickup is what store.py (or core.js) expects: {from, to, time, sure}. now: "2026-12-30 17:00".
     Returns {day, time, line, guess}, or null. */
  function expected(i, now = today(), locale = undefined) {
    const p = i.pickup;
    if (!p || !["china", "transit", "arrived"].includes(i.stage)) return null;
    const day = now.slice(0, 10), clock = now.slice(11, 16);
    const say = (words, time = "", line = words) => ({ day: words, time, line, guess: !p.sure });
    if (p.to < day) return say("Later than expected");
    if (p.to === day && p.time && clock >= p.time) return say("Any time now", "waiting for Loda's message");
    const from = p.from < day ? day : p.from;
    const date = (d) => utc(d).toLocaleDateString(locale, { month: "short", day: "numeric", timeZone: "UTC" });
    if (from === p.to) {
      const words = from === day ? "Today" : from === shift(day, 1) ? "Tomorrow" : date(from);
      const time = p.time ? `about ${new Date(`2000-01-01T${p.time}:00Z`).toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit", timeZone: "UTC" })}` : "";
      return say(words, time, p.sure ? words + (time && `, ${time}`) : `${words} (guess)`);
    }
    const month = from.slice(0, 7) === p.to.slice(0, 7) && /\d$/.test(date(from));
    const words = month ? `${date(from)}–${Number(p.to.slice(8))}` : `${date(from)} – ${date(p.to)}`;
    return say(words, "", `About ${words} (guess)`);
  }

  /* closest to pickup first; picked up and unknown ones are left out */
  const order = (i) => [i.stage === "ready" ? "0" : "1", (i.pickup || {}).from || "9", String(9 - stages(i).at), i.no].join(" ");
  const next = (items) => items.filter((i) => stages(i) && i.stage !== "picked").sort((a, b) => (order(a) < order(b) ? -1 : 1));

  globalThis.LodaPickup = { NAMES, stages, expected, next };
})();
