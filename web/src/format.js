import "../../app/ui/pickup.js"; // the words are the app's own

// Times come without a zone and are Cambodia time already: show them as written, wherever the reader is.
export function when(text, withTime = true) {
  const m = /^(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d))?/.exec(text || "");
  if (!m) return "";
  const d = new Date(Date.UTC(+m[1], m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0)));
  const day = d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
  if (!withTime || !m[4]) return day;
  return `${day}, ${d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "UTC" })}`;
}

const STAGES = {
  china: "At China warehouse",
  transit: "On the way",
  arrived: "Arrived in Cambodia",
  ready: "Ready for pickup",
  picked: "Picked up",
};
export const stage = (s) => (Object.hasOwn(STAGES, s) ? { label: STAGES[s], color: s } : { label: "Waiting for update", color: "wait" });

export const eventName = (e) =>
  e === "Load and send to" ? "Loaded and sent on" : e.charAt(0).toUpperCase() + e.slice(1);

const { NAMES, stages, expected: pickup } = globalThis.LodaPickup;
export { NAMES, stages };
/** When it should be ready, seen from Cambodia, wherever the reader is. */
export const soon = (item) => pickup(item, new Date().toLocaleString("sv-SE", { timeZone: "Asia/Phnom_Penh" }).slice(0, 16), "en-US");

const expected = (e) => e.event.startsWith("Expected");

/** Newest first. An estimate is only shown while it is still ahead. */
export function timeline(item) {
  const last = item.latest;
  const ready = soon(item);
  const ahead = ready ? [{ name: "Ready for pickup", time: ready.line, kind: "goal" }] : [];
  return ahead.concat((item.timeline || [])
    .filter((e) => !expected(e) || item.eta)
    .map((e) => ({
      name: eventName(e.event),
      time: expected(e) ? `${when(e.time, false)} (estimate)` : when(e.time),
      kind: expected(e) ? "estimate" : last && e.time === last.time && e.event === last.event ? "now" : "done",
    }))
    .reverse());
}

/** A tag's own colour behind white text, darkened only as far as the text needs (contrast 4.5). */
export function solidColor(color) {
  const part = (i) => parseInt(color.slice(i, i + 2), 16);
  const rgb = [part(1), part(3), part(5)];
  const light = (k) => rgb.map((v) => { const x = (v * k) / 100 / 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; })
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  let k = 100;
  while (1.05 / (light(k) + 0.05) < 4.5) k -= 1;
  return `rgb(${rgb.map((v) => Math.round((v * k) / 100)).join(" ")})`;
}

/** Every tag seen on the items, once, by name. */
export function tagsOf(items) {
  const seen = new Map(items.flatMap((i) => i.tags).map((t) => [t.name + t.color, t]));
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}
