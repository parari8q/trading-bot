// Porównanie własnych transakcji ze strategiami (app/compare.js). Użycie: node tests/compare.mjs [cfd.json]
import fs from "fs";
import assert from "node:assert/strict";
await import("../app/compare.js");
const C = globalThis.Compare;
const T = (d, h) => C.when(d, h), D = "2026-12-22";
assert.equal(T("2026-12-22", "15:35"), Date.UTC(2026, 11, 22, 14, 35));   // czas zimowy
assert.equal(T("2026-07-01", "15:35"), Date.UTC(2026, 6, 1, 13, 35));     // czas letni
assert.equal(T("2026-12-22", ""), null);

const tr = (dir, a, b, r = 1, date = D) => ({ date, dir, entry_t: T(date, a), exit_t: T(date, b), entry: 100, stop: 100 - dir * 10, r, reason: "czas" });
const m = { strategies: [
  { id: "good", recent: [tr(1, "16:00", "18:00", 2), tr(1, "16:00", "17:00", 1, "2026-12-01")] },
  { id: "weak", recent: [tr(1, "16:02", "16:30", -1), tr(1, "20:00", "21:00", -1)] },
  { id: "gap", recent: [tr(-1, "15:35", "16:25", 0.5)] }],
  today: { date: "2026-12-23", complete: false, trades: [{ strategy: "good", dir: 1, entry_t: T("2026-12-23", "16:00"), exit_t: null, entry: 100, stop: 90, open: true, r: null }] } };
const b = C.book(m), rank = s => (s === "weak" ? 2 : 0);
const go = (x) => { const c = C.match({ symbol: "US100", dir: "long", date_in: D, entry: 100, stop: 90, ...x }, b, rank); return [c.v, c.tr?.strategy, c.lag].filter(y => y != null).join(); };
assert.equal(go({ time_in: "16:04" }), "match,good,4");                   // sprawdzona przed słabą, choć słaba bliżej
assert.equal(go({ time_in: "15:55" }), "match,good,-5");
assert.equal(go({ time_in: "15:54" }), "against,gap,19");
assert.equal(go({ time_in: "16:15" }), "match,good,15");
assert.equal(go({ time_in: "17:00" }), "late,good,60");
assert.equal(go({ time_in: "18:30" }), "none");
assert.equal(go({ time_in: "20:05" }), "match,weak,5");
assert.equal(go({ time_in: "15:50", dir: "short" }), "match,gap,15");
assert.equal(go({ time_in: "17:30", dir: "short" }), "against,good,90");
assert.equal(go({}), "time");
assert.equal(go({ date_in: "2026-11-01", time_in: "16:00" }), "old");
assert.equal(go({ date_in: "2026-12-23", time_in: "16:03" }), "match,good,3");
assert.equal(go({ date_in: "2026-12-23", time_in: "15:40" }), "wait");    // sesja jeszcze trwa
assert.equal(go({ date_in: "2026-12-26", time_in: "15:40" }), "wait");
assert.equal(go({ time_in: "16:40", sig: { s: "weak", t: T(D, "16:02") } }), "late,weak,38");
assert.equal(go({ time_in: "16:40", sig: { s: "good", t: T(D, "19:00") } }), "gone");
// wynik po opłatach i grupy
assert.equal(C.mine({ dir: "short", entry: 100, stop: 110, exit: 80, qty: 2, fees: 10 }), 1.5);
assert.equal(C.mine({ entry: 100, stop: 90, exit: null }), null);
const rows = [["16:04", 120], ["17:00", 90], ["20:05", 90], ["18:30", 110]].map(([time_in, exit]) => { const t = { symbol: "US100", dir: "long", date_in: D, time_in, entry: 100, stop: 90, exit }; return { t, c: C.match(t, b, rank) }; });
const g = C.groups(rows, rank);
assert.deepEqual(["signal", "late", "weak", "own"].map(k => [g[k].n, g[k].avg, g[k].strat]), [[1, 2, 2], [1, -1, 2], [1, -1, -1], [1, 1, null]]);
assert.deepEqual(C.every(b, "good", D), { n: 1, sum: 2, avg: 2, full: true });
let n = 0;
if (process.argv[2]) for (const mk of JSON.parse(fs.readFileSync(process.argv[2], "utf8")).markets) {
  // prawdziwe dane: każde zagranie strategii wpisane jako własne musi się samo odnaleźć i dać zbliżony wynik
  const bk = C.book(mk), hm = ms => new Date(ms).toLocaleTimeString("pl-PL", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Warsaw" });
  for (const x of bk.list) { const c = C.match({ dir: x.dir > 0 ? "long" : "short", date_in: x.date, time_in: hm(x.entry_t), sig: { s: x.strategy, t: x.entry_t } }, bk, () => 0);
    assert.equal(c.v + c.tr.strategy, "match" + x.strategy); 
    const f = C.match({ dir: x.dir > 0 ? "long" : "short", date_in: x.date, time_in: hm(x.entry_t) }, bk, () => 0);
    assert.ok(f.v === "match" && f.lag === 0 && f.tr.dir === x.dir, JSON.stringify([x, f])); n++; }
}
console.log(`Porównanie transakcji: OK (${n} zagrań z danych)`);
