// Zgodność asystenta (app/assist.js) z Pythonem (bot/cfd.py): te same zagrania na zapisanych sesjach.
// Użycie: node tests/assist_parity.mjs <katalog z danymi: cfd.json i replay/*.json>
import fs from "fs";
await import("../app/assist.js");
const A = globalThis.Assist;
const dir = process.argv[2] || "app/data";
const cfd = JSON.parse(fs.readFileSync(`${dir}/cfd.json`, "utf8"));
let n = 0, bad = [];
for (const m of cfd.markets) {
  const f = `${dir}/replay/${m.id}.json`;
  if (!fs.existsSync(f) || !m.assist) continue;
  for (const s of JSON.parse(fs.readFileSync(f, "utf8")).sessions) {
    const openT = A.sessionOpen(s.bars[0][0], m.assist.tz, m.assist.open);
    const got = A.simulate(s.bars, s.prev_close, s.sigma, m.assist, { complete: true, openT, ema: s.ema, orb5m: s.orb5m }).filter(t => t.r != null);
    const key = t => `${t.strategy}|${t.dir}|${t.entry_t ?? t.entryT}|${t.exit_t ?? t.exitT}`;
    const want = new Map(s.bots.map(b => [key(b), b]));
    const have = new Map(got.map(t => [key(t), t]));
    for (const [k, b] of want) { n++; const t = have.get(k); if (!t) bad.push(`${m.id} ${s.date} brak ${k}`); else if (Math.abs(t.r - b.r) > 0.002) bad.push(`${m.id} ${s.date} ${k} r ${t.r} ≠ ${b.r}`); }
    for (const k of have.keys()) if (!want.has(k)) bad.push(`${m.id} ${s.date} nadmiarowe ${k}`);
  }
}
if (!n) { console.error("brak sesji do porównania"); process.exit(1); }
if (bad.length) { console.error(`❌ ${bad.length} różnic na ${n} zagraniach:\n` + bad.slice(0, 20).join("\n")); process.exit(1); }
console.log(`✅ asystent = Python: ${n} zagrań identycznych`);
