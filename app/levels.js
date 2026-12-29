// Poziomy, z których korzystają strategie CFD (prośba właściciela 28.12.2026): co i gdzie narysować na wykresie
// oraz jedno zdanie „ile brakuje do sygnału”. Tylko liczenie – rysuje app.js (Na żywo i Asystent zleceń).
// Granice szumu liczone tak samo jak w assist.js / bot/cfd.py; pilnuje tego tests/levels.mjs.
(function (root) {
  'use strict';

  const FAM = { noise: 'noise', noise1r: 'noise', noise1g: 'noise', szum5: 'noise', orb30: 'or30', orb30s: 'or30', orb15: 'or15', orb15d: 'or15',
    orb15d2: 'or15', orb5: 'or5', gap: 'gap', mom: 'mom', emax: 'ema' };
  // kolejność ważności, gdy na wykres nie wejdą wszystkie
  const ORDER = ['noise', 'or30', 'or15', 'or5', 'ema', 'gap', 'mom'];
  const MIN = 60e3;

  const families = ids => ORDER.filter(f => [...ids].some(id => FAM[id] === f));

  // Granice szumu na każde sprawdzenie w sesji: [{ t: chwila sprawdzenia, bar: świeca, na której zapada decyzja, up, dn }]
  function noiseChecks(s) {
    if (!s.bars.length || !s.prev || !s.sigma || !Object.keys(s.sigma).length) return [];
    const op = s.bars[0][1], up = Math.max(op, s.prev), dn = Math.min(op, s.prev), out = [];
    for (let k = 30 - s.barMin; k < s.sessMin - s.barMin; k += 30) {
      const sg = s.sigma[String(k)];
      if (sg == null) continue;
      out.push({ t: s.openT + (k + s.barMin) * MIN, bar: s.openT + k * MIN, up: up * (1 + sg), dn: dn * (1 - sg) });
    }
    return out;
  }

  // Zakres pierwszych n świec; null, dopóki się nie zamkną
  function range(s, n) {
    if (s.bars.length < n || s.now < s.openT + n * s.barMin * MIN) return null;
    const r = s.bars.slice(0, n);
    return { hi: Math.max(...r.map(b => b[2])), lo: Math.min(...r.map(b => b[3])) };
  }

  // s: { bars, prev, sigma, openT, sessMin, barMin, now, complete, dyn: {orb15d, orb15d2} }; ids: strategie; fams: które rodziny
  // → [{ fam, lines: [{ v, t0, t1, label, side, thin }], steps: [{ side, checks }], next }]
  function build(ids, s, fams) {
    const has = id => ids.has(id), t0 = s.openT, end = s.openT + s.sessMin * MIN, out = [];
    for (const fam of families(ids)) {
      if (fams && !fams.includes(fam)) continue;
      const g = { fam, ids: [...ids].filter(id => FAM[id] === fam), lines: [], checks: [], next: null };
      const box = (n, mins, name) => {
        const r = range(s, n);
        if (!r) return null;
        const t1 = Math.min(end, t0 + mins * MIN);
        g.lines.push({ v: r.hi, t0, t1, label: `${name} góra`, side: 1 }, { v: r.lo, t0, t1, label: `${name} dół`, side: -1 });
        g.until = t1; g.range = r;
        return r;
      };
      if (fam === 'noise') {
        g.checks = noiseChecks(s);
        g.next = s.complete ? null : g.checks.find(c => c.t > s.now) || null;
      } else if (fam === 'or30') box(6, 150, 'ORB 30');
      else if (fam === 'or5') box(1, 60, 'ORB 5');
      else if (fam === 'or15') {
        const r = box(3, 150, 'ORB 15');
        const dyn = ['orb15d', 'orb15d2'].filter(id => has(id) && s.dyn && s.dyn[id]);
        const ofs = [...new Set(dyn.map(id => s.dyn[id][0]))];
        if (r) for (const o of ofs) {
          g.lines.push({ v: r.hi + o, t0, t1: g.until, label: 'kupno od', side: 1, thin: dyn[0] }, { v: r.lo - o, t0, t1: g.until, label: 'sprzedaż od', side: -1, thin: dyn[0] });
        }
      } else if (fam === 'gap' && s.prev) {
        const up = s.bars.length && s.bars[0][1] >= s.prev;
        g.lines.push({ v: s.prev, t0, t1: t0 + 60 * MIN, label: 'cel luki: wczorajsze zamknięcie', side: up ? -1 : 1 });
      } else if (fam === 'mom' && s.prev) {
        const up = s.bars.length && s.bars[0][1] >= s.prev;
        g.lines.push({ v: s.prev, t0, t1: t0 + 30 * MIN, label: 'momentum: wczorajsze zamknięcie', side: up ? -1 : 1 });
      }
      out.push(g);
    }
    return out;
  }

  // Zakres cen, który ma się zmieścić na wykresie (sama świeca nie pokazałaby odległych granic). Zależy tylko od
  // włączonych strategii, nie od wyróżnionej – inaczej skala skakałaby pod myszą.
  function fit(ids, s) {
    const v = [], f = families(ids);
    if (f.includes('noise')) {
      const c = noiseChecks(s), i = c.findIndex(x => x.t > s.now);
      for (const x of s.complete || i < 0 ? c : c.slice(0, i + 1)) v.push(x.up, x.dn);
    }
    const op = s.bars.length ? s.bars[0][1] : null;
    if ((f.includes('gap') || f.includes('mom')) && s.prev && op && Math.abs(op / s.prev - 1) < 0.01) v.push(s.prev);
    return v.length ? { lo: Math.min(...v), hi: Math.max(...v) } : null;
  }

  // Zdanie pod wykresem. px: formatowanie ceny (z przesunięciem XTB), pts: formatowanie odległości, hm: godzina; trades: zagrania sesji
  function text(g, s, { px, pts, hm, trades }) {
    const cur = s.bars.length ? s.bars[s.bars.length - 1][4] : null;
    const pos = trades.find(t => t.open && t.strategy !== 'szum5' && g.ids.includes(t.strategy));
    if (g.fam === 'noise') {
      if (!g.checks.length) return 'brak danych o zwykłym ruchu dla tej sesji.';
      if (s.complete) return 'między liniami to zwykły ruch. Kropki to sprawdzenia co 30 min: świeca zamknięta nad górną linią = kupno, pod dolną = sprzedaż.';
      const n = g.next;
      if (!n) return 'nowych sprawdzeń w tej sesji już nie ma.';
      if (pos) {
        const tp = s.bars.reduce((a, b) => a + (b[2] + b[3] + b[4]) / 3, 0) / s.bars.length;
        const line = pos.dir > 0 ? Math.max(n.up, tp) : Math.min(n.dn, tp);
        return `pozycja ${pos.dir > 0 ? 'kupna' : 'sprzedaży'} trwa. O ${hm(n.t)} wyjście, jeśli cena będzie ${pos.dir > 0 ? 'pod' : 'nad'} ok. ${px(line)}.`;
      }
      const way = (d, line) => {
        const miss = d * (line - cur);
        return `${d > 0 ? 'kupno nad' : 'sprzedaż pod'} ${px(line)} (${miss > 0 ? `brakuje ${pts(miss)} pkt` : 'cena już tam jest'})`;
      };
      return `najbliższe sprawdzenie o ${hm(n.t)}: ${way(1, n.up)}, ${way(-1, n.dn)}.`;
    }
    if (g.fam === 'ema') return 'poziomami są linie EMA 14, 50 i 200: sygnał, gdy EMA 14 przetnie EMA 50 w stronę trendu EMA 200.';
    if (g.fam === 'gap') return 'gra tylko, gdy otwarcie jest co najmniej 0,3% od wczorajszego zamknięcia, i celuje w tę linię.';
    if (g.fam === 'mom') return `cena o ${hm(s.openT + 30 * MIN)} nad wczorajszym zamknięciem = kupno pod koniec sesji, pod nim = sprzedaż.`;
    if (!g.range) return 'linie pojawią się, gdy zamknie się zakres otwarcia.';
    if (g.fam === 'or5') return 'kierunek daje pierwsza świeca, a stop stoi na jej drugim końcu.';
    const how = [];
    if (g.ids.some(id => id === 'orb30' || id === 'orb15')) how.push('po zamknięciu świecy za linią');
    if (g.ids.includes('orb30s')) how.push('od razu przy dotknięciu linii');
    if (g.ids.some(id => id === 'orb15d' || id === 'orb15d2')) how.push('od razu na cienkiej linii');
    return `wejście ${how.join(' albo ')}, najpóźniej o ${hm(g.until)}. Stop po drugiej stronie zakresu${g.fam === 'or15' && g.ids.some(id => id !== 'orb15') ? ' (wersje dynamiczne mają własny, bliższy)' : ''}.`;
  }

  const NAME = { noise: 'Szum', or30: 'ORB 30', or15: 'ORB 15', or5: 'ORB 5', gap: 'Luka', mom: 'Momentum', ema: 'EMA 14/50' };
  const api = { FAM, NAME, families, noiseChecks, build, fit, text };
  root.Levels = api;
})(typeof window !== 'undefined' ? window : globalThis);
