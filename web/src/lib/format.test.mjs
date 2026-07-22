// Minimal logic checks for format.ts. Run: node web/src/lib/format.test.mjs
// (requires the TS to be transformed first; see the run command below).
import assert from "node:assert";
import { pct, hours, reasonLine, seenLabel, rosterSortKey } from "./format.compiled.mjs";

assert.equal(pct(0.83), "83%");
assert.equal(pct(0.666), "67%");
assert.equal(hours(5400), "1.5h");   // >= 1h → hours with one decimal
assert.equal(hours(3600), "1.0h");   // exactly 1h → hours
assert.equal(hours(1080), "18m");    // 18 min → minutes, not "0.3h"
assert.equal(hours(360), "6m");      // 6 min → minutes, not "0.1h"
assert.equal(hours(3599), "60m");    // just under an hour still reads in minutes
assert.equal(hours(0), "0m");        // zero → "0m"

const base = {
  uid: 1, day: "2026-07-21", name: "X", role: "CSR", score: 80, mode: "coaching",
  calibrated: false, target: null, verdict: null, coaching: null, adherence: 0.8,
  confidence: 0.9, engagement: 0.5, needs_context: false, attention: false,
  data_completeness: 0.9, low_conf: false, persist: false, active: true,
  flags: [], buckets: { on_task: 100, meeting: 0, neutral: 0, distract: 0, idle: 0 }, top: [],
};

assert.equal(seenLabel({ ...base, active: true }), "now");
assert.equal(seenLabel({ ...base, active: false }), "—");

// low-confidence rows sort to the bottom
assert.ok(rosterSortKey({ ...base, low_conf: true }) > rosterSortKey({ ...base, score: 10 }));
// persistent problems float above a merely-low score
assert.ok(rosterSortKey({ ...base, score: 60, persist: true }) < rosterSortKey({ ...base, score: 40 }));
// a heavy-distracting day produces a distracting reason line
assert.equal(
  reasonLine({ ...base, flags: [], coaching: null, buckets: { on_task: 40, meeting: 0, neutral: 0, distract: 40, idle: 20 } }),
  "40% distracting"
);

console.log("format.ts logic OK");
