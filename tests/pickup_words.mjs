// The words of app/ui/pickup.js. Run by test_pickups.py.
import assert from "node:assert/strict";
import "../app/ui/pickup.js";
const { stages, expected, next } = globalThis.LodaPickup;
const say = (now, from, to, time = null, sure = true, stage = "transit") => { const e = expected({ stage, pickup: { from, to, time, sure } }, now, "en-US"); return e && [e.line, e.time]; };
assert.deepEqual(say("2026-12-30 17:00", "2026-12-31", "2026-12-31", "14:00"), ["Tomorrow, about 2:00 PM", "about 2:00 PM"]);
assert.deepEqual(say("2026-12-31 13:59", "2026-12-31", "2026-12-31", "14:00"), ["Today, about 2:00 PM", "about 2:00 PM"]);
assert.deepEqual(say("2026-12-31 14:00", "2026-12-31", "2026-12-31", "14:00"), ["Any time now", "waiting for Loda's message"]);
assert.deepEqual(say("2027-01-01 08:00", "2026-12-31", "2026-12-31", "14:00"), ["Later than expected", ""]);
assert.deepEqual(say("2026-12-30 17:00", "2027-01-02", "2027-01-04", null, false), ["About Jan 2–4 (guess)", ""]);
assert.deepEqual(say("2026-12-30 17:00", "2026-12-28", "2027-01-02", null, false), ["About Dec 30 – Jan 2 (guess)", ""]);
assert.deepEqual(say("2026-12-30 17:00", "2026-12-28", "2026-12-30", null, false), ["Today (guess)", ""]);
assert.equal(say("2026-12-30 17:00", "2026-12-31", "2026-12-31", "14:00", true, "ready"), null);
assert.equal(expected({ stage: "transit" }), null);
assert.deepEqual(["china", "transit", "arrived", "ready", "picked"].map((stage) => stages({ stage, latest: {} }).left), ["3 stages to pickup", "2 stages to pickup", "1 stage to pickup", "Pick it up now", "Picked up"]);
assert.equal(stages({ stage: "china" }).at, 0);
assert.equal(stages({ stage: "missing" }), null);
const p = (no, stage, from) => ({ no, stage, latest: {}, pickup: from && { from } });
assert.deepEqual(next([p("A", "picked"), p("B", "transit"), p("C", "transit", "2027-01-02"), p("D", "missing"), p("E", "transit", "2026-12-31"), p("F", "ready")]).map((i) => i.no), ["F", "E", "C", "B"]);
