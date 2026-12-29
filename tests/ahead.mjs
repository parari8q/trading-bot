// Zapowiedzi (Assist.ahead) kontra prawdziwe sygnały (Assist.simulate) na zapisanych sesjach, świeca po świecy:
// sygnał pojawia się wtedy i tylko wtedy, gdy następna świeca spełni warunek z zapowiedzi.
// Użycie: node tests/ahead.mjs <katalog z danymi: cfd.json i replay/*.json>
import fs from "fs";
await import("../app/assist.js");
const A = globalThis.Assist, dir = process.argv[2] || "app/data", LVL = ["orb15", "orb30", "orb30s", "orb15d", "orb15d2", "noise", "noise1r", "noise1g", "emax", "szum5", "last5"];
const cfd = JSON.parse(fs.readFileSync(`${dir}/cfd.json`, "utf8"));
let hits = 0, steps = 0; const bad = [], seen = new Set();
for (const m of cfd.markets) {
  const f = `${dir}/replay/${m.id}.json`;
  if (!fs.existsSync(f) || !m.assist) continue;
  for (const s of JSON.parse(fs.readFileSync(f, "utf8")).sessions) {
    const a = m.assist, openT = A.sessionOpen(s.bars[0][0], a.tz, a.open), base = { openT, ema: s.ema, orb5m: s.orb5m };
    if (s.bars.some((b, i) => b[0] !== openT + i * 5 * 60e3)) continue;
    for (let n = 1; n + 1 < s.bars.length; n++) {
      const pre = A.ahead(s.bars.slice(0, n), s.prev_close, s.sigma, a, { ...base, nClosed: n });
      const x = s.bars[n], end = x[0] + 5 * 60e3;                    // świeca, której zapowiedź jeszcze nie widziała
      const want = new Set(pre.filter(p => p.touch ? (p.dir > 0 ? x[2] >= p.level : x[3] <= p.level) : p.at === end && (p.dir > 0 ? x[4] > p.level : x[4] < p.level)).map(p => `${p.strategy}|${p.dir}`));
      // zlecenia oczekujące: dotknięcie obu stron w jednej świecy = brak gry
      for (const k of LVL) if (pre.some(p => p.strategy === k && p.touch) && want.has(`${k}|1`) && want.has(`${k}|-1`)) { want.delete(`${k}|1`); want.delete(`${k}|-1`); }
      const sim = A.simulate(s.bars.slice(0, n + 2), s.prev_close, s.sigma, a, { ...base, nClosed: n + 1 });
      const got = new Set(sim.filter(t => LVL.includes(t.strategy) && t.entryI === (["orb30s", "orb15d", "orb15d2"].includes(t.strategy) ? n : n + 1)).map(t => `${t.strategy}|${t.dir}`));
      // odwrócenie pozycji Szumu i EMA w tej samej świecy, w której zamyka się poprzednia, nie jest zapowiadane
      for (const t of sim) if (t.exitI === n + 1 || t.exitI === n) for (const d of [1, -1]) if (/noise|emax/.test(t.strategy)) { got.delete(`${t.strategy}|${d}`); want.delete(`${t.strategy}|${d}`); }
      steps++;
      for (const k of want) { if (got.has(k)) { hits++; seen.add(k.split("|")[0]); } else bad.push(`${m.id} ${s.date} świeca ${n}: zapowiedź bez sygnału ${k}`); }
      for (const k of got) if (!want.has(k)) bad.push(`${m.id} ${s.date} świeca ${n}: sygnał bez zapowiedzi ${k}`);
    }
  }
}
if (!hits) { console.error("brak sygnałów do porównania"); process.exit(1); }
if (bad.length) { console.error(`❌ ${bad.length} różnic, ${hits} zgodnych:\n` + bad.slice(0, 20).join("\n")); process.exit(1); }
console.log(`✅ zapowiedzi = sygnały: ${hits} sygnałów w ${steps} świecach (${[...seen].join(", ")})`);
