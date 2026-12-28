// Poziomy na wykresie (app/levels.js) = te, na których grają strategie (app/assist.js, zgodny z bot/cfd.py).
// Użycie: node tests/levels.mjs <katalog z danymi: cfd.json i replay/*.json>
import fs from "fs";
await import("../app/assist.js"); await import("../app/levels.js");
const A = globalThis.Assist, L = globalThis.Levels;
const dir = process.argv[2] || "app/data";
const cfd = JSON.parse(fs.readFileSync(`${dir}/cfd.json`, "utf8"));
let noise = 0, orb = 0; const bad = [];
const near = (a, b) => Math.abs(a - b) < 1e-6;
for (const m of cfd.markets) {
  const f = `${dir}/replay/${m.id}.json`, a = m.assist;
  if (!fs.existsSync(f) || !a) continue;
  for (const s of JSON.parse(fs.readFileSync(f, "utf8")).sessions) {
    const openT = A.sessionOpen(s.bars[0][0], a.tz, a.open), end = s.bars.at(-1)[0] + a.bar_min * 60e3;
    const ses = { bars: s.bars, prev: s.prev_close, sigma: s.sigma, openT, sessMin: A.sessMinFor(a, openT), barMin: a.bar_min, complete: true, now: end, dyn: a };
    const g = Object.fromEntries(L.build(new Set(Object.keys(L.FAM)), ses).map((x) => [x.fam, x]));
    for (const t of A.simulate(s.bars, s.prev_close, s.sigma, a, { complete: true, openT, ema: s.ema })) {
      const fam = L.FAM[t.strategy], id = `${m.id} ${s.date} ${t.strategy}`;
      if (fam === "noise") {
        noise++;
        const c = g.noise.checks.find((x) => x.t === t.entryT);
        if (!c || !near(c.up, t.upper) || !near(c.dn, t.lower)) bad.push(`${id}: granice ${c && [c.up, c.dn]} ≠ ${[t.upper, t.lower]}`);
      } else if (t.strategy === "orb30s" || t.strategy.startsWith("orb15d")) {   // zlecenie oczekujące: wejście na linii albo dalej (luka)
        orb++;
        const ln = g[fam].lines.filter((x) => x.side === t.dir && (fam === "or30" || x.thin))[0];
        if (!ln || t.dir * (t.entry - ln.v) < -1e-6) bad.push(`${id}: wejście ${t.entry} przed linią ${ln && ln.v}`);
      }
    }
  }
}
if (!noise || !orb) { console.error("brak sesji do porównania"); process.exit(1); }
if (bad.length) { console.error(`❌ ${bad.length} różnic:\n` + bad.slice(0, 20).join("\n")); process.exit(1); }
console.log(`✅ poziomy na wykresie = poziomy strategii: Szum ${noise}, ORB ${orb} wejść`);
