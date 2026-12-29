// Asystent CFD: te same reguły co bot/cfd.py (simulate_day), liczone w przeglądarce na świecach 5-min.
// Sprawdzane testem zgodności z wynikami Pythona (tests/assist_parity.mjs). Nic tu nie składa zleceń.
(function (root) {
  'use strict';

  // Strategie z pozycją do 5 minut: wyjście zawsze na zamknięciu świecy wejścia
  const SCALP = ['szum5', 'last5'];

  // Minuta otwarcia sesji (UTC, ms) dla dnia, w którym wypada `t`, w strefie rynku.
  function sessionOpen(t, tz, open) {
    const f = new Intl.DateTimeFormat('en-US', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
    const part = ms => Object.fromEntries(f.formatToParts(new Date(ms)).map(p => [p.type, p.value]));
    const p = part(t);
    const guess = Date.UTC(+p.year, +p.month - 1, +p.day, open[0], open[1]);
    // przesunięcie strefy w tej chwili (bez zależności od strefy przeglądarki)
    const q = part(guess);
    const shown = Date.UTC(+q.year, +q.month - 1, +q.day, +q.hour, +q.minute);
    return guess - (shown - guess);
  }

  // Długość sesji w minutach dla dnia, w którym wypada openT (skrócone sesje z cfg.early_close).
  function sessMinFor(cfg, openT) {
    const d = new Intl.DateTimeFormat('en-CA', { timeZone: cfg.tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(openT));
    const c = (cfg.early_close && cfg.early_close[d]) || cfg.close;
    return (c[0] * 60 + c[1]) - (cfg.open[0] * 60 + cfg.open[1]);
  }

  // bars: [[t, o, h, l, c], ...] (5-min, od otwarcia); nClosed: ile pierwszych świec jest zamkniętych
  // (ostatnia może się jeszcze tworzyć – decyzje tylko na zamkniętych). cfg: parametry rynku z cfd.json (assist).
  function simulate(bars, prevClose, sigma, cfg, opt = {}) {
    const out = [];
    const n = bars.length;
    if (n < 2) return out;
    const nClosed = opt.nClosed == null ? n : opt.nClosed;
    const complete = !!opt.complete;
    const openT = opt.openT || bars[0][0];
    const BM = cfg.bar_min || 5;
    const sessMin = sessMinFor(cfg, openT);
    const off = i => Math.round((bars[i][0] - openT) / 60000);
    const O = i => bars[i][1], H = i => bars[i][2], L = i => bars[i][3], C = i => bars[i][4];
    const last = n - 1;
    const barAt = k => { if (k < 0) k += sessMin; for (let i = 0; i < n; i++) if (off(i) === k) return i; return null; };
    const cost = i => { const c = cfg.spread / 2 + cfg.slip; return off(i) < cfg.open_cost_min ? c * cfg.open_mult : c; };
    let eod = barAt(-BM);
    eod = eod != null ? eod : (complete ? last : n + 99);

    function run(d, i, sd, tr, lastI, entryPx) {
      const entry = entryPx == null ? O(i) : entryPx, stop = entry - d * sd, target = tr ? entry + d * sd * tr : null;
      const end = Math.min(lastI, n - 1);
      for (let j = i; j <= end; j++) {
        if (j === i && entryPx != null) {         // świeca wejścia zlecenia oczekującego: rosnąca O→L→H→C, spadająca O→H→L→C
          const against = (d > 0 && C(j) < O(j)) || (d < 0 && C(j) > O(j));
          const adverse = (d > 0 && L(j) <= stop) || (d < 0 && H(j) >= stop);
          if (d * (C(j) - stop) <= 0 || (adverse && against)) return { exitI: j, exit: stop, reason: 'stop' };
          if (target != null && d * (C(j) - target) >= 0) return { exitI: j, exit: target, reason: 'cel' };   // cel tylko po zamknięciu (ostrożnie)
          continue;
        }
        if ((d > 0 && L(j) <= stop) || (d < 0 && H(j) >= stop)) {
          const px = (d > 0 && O(j) >= stop) || (d < 0 && O(j) <= stop) ? stop : O(j);
          return { exitI: j, exit: px, reason: 'stop' };
        }
        if (target != null && ((d > 0 && H(j) >= target) || (d < 0 && L(j) <= target))) return { exitI: j, exit: target, reason: 'cel' };
      }
      if (end === lastI && (complete || lastI < n - 1)) return { exitI: end, exit: C(end), reason: 'czas' };
      return { exitI: null, exit: null, reason: '' };
    }
    function finish(t) {
      const cin = cost(t.entryI);
      if (t.exitI == null) {
        const cur = C(n - 1);
        t.open = true; t.now = cur;
        t.unrealR = (t.dir * (cur - t.entry) - cin - cost(n - 1)) / t.sd;
        return t;
      }
      t.r = Math.round(((t.dir * (t.exit - t.entry) - cin - cost(t.exitI)) / t.sd) * 1000) / 1000;
      return t;
    }
    function add(key, d, i, sd, tr, lastI, entryPx) {
      if (i == null || i > last || !(sd > 0)) return;
      const x = run(d, i, sd, tr, lastI, entryPx);
      const e = entryPx == null ? O(i) : entryPx;
      out.push(finish({ strategy: key, dir: d, entryI: i, entryT: bars[i][0], entry: e, stop: e - d * sd,
        target: tr ? e + d * sd * tr : null, sd, exitI: x.exitI, exitT: x.exitI != null ? bars[x.exitI][0] : null,
        exit: x.exit, reason: x.reason, r: null, open: false }));
    }

    // 1) ORB 5
    if (nClosed >= 1 && C(0) !== O(0) && n > 1) {
      const d = C(0) > O(0) ? 1 : -1;
      const sd = Math.abs(O(1) - (d > 0 ? L(0) : H(0)));
      const sd5 = Math.max(sd, 0.0005 * O(1));
      add('orb5', d, 1, sd5, 10, eod);
      // 1b) ORB 5 z modelem: ten sam sygnał, gdy model spodziewa się zysku (jak orb5m_score w bot/cfd.py)
      const m = cfg.orb5m_model, x = opt.orb5m || cfg.orb5m;
      const day = new Intl.DateTimeFormat('en-CA', { timeZone: cfg.tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(openT));
      if (m && x && day >= m.from) {
        const v = x.vol, g = O(0) / x.close - 1, dow = (new Date(day + 'T00:00:00Z').getUTCDay() + 6) % 7;      // 0 = poniedziałek
        const f = { kierunek: d, zmiennosc: v, zmiana_zm: x.dvol, zakres: (H(0) - L(0)) / O(0) / v, ruch: d * (O(1) / O(0) - 1) / v,
          luka: d * g / v, luka_abs: Math.abs(g) / v, wczoraj: d * x.ret1 / v, trend20: d * x.t20 / v, trend100: d * x.t100 / v,
          ryzyko: sd5 / O(1) / v, forma: x.form, d0: +(dow === 0), d1: +(dow === 1), d2: +(dow === 2), d3: +(dow === 3) };
        let score = m.b;
        for (const k in m.w) score += m.w[k][0] * (f[k] - m.w[k][1]) / m.w[k][2];
        if (score > 0) add('orb5m', d, 1, sd5, 10, eod);
      }
    }
    // 2) ORB 15 i ORB 30
    for (const [key, nb] of [['orb15', 3], ['orb30', 6]]) {
      if (n <= nb) continue;
      let hi = -Infinity, lo = Infinity;
      for (let k = 0; k < nb; k++) { hi = Math.max(hi, H(k)); lo = Math.min(lo, L(k)); }
      const lim = barAt(150) || last;
      for (let j = nb; j <= Math.min(lim, last); j++) {
        if (j >= nClosed) break;
        if (C(j) > hi || C(j) < lo) {
          const d = C(j) > hi ? 1 : -1;
          if (j + 1 <= last) add(key, d, j + 1, Math.max(Math.abs(O(j + 1) - (d > 0 ? lo : hi)), 0.0005 * O(j + 1)), 2, eod);
          break;
        }
      }
    }
    // 2b) zlecenia oczekujące za zakresem (wejście także w tworzącej się świecy)
    function pending(key, nb, ofs, sl, tgtR) {
      if (n <= nb) return;
      let hi = -Infinity, lo = Infinity;
      for (let k = 0; k < nb; k++) { hi = Math.max(hi, H(k)); lo = Math.min(lo, L(k)); }
      const lim = barAt(150) || last;
      for (let j = nb; j <= Math.min(lim, last); j++) {
        const up = H(j) >= hi + ofs, dn = L(j) <= lo - ofs;
        if (up && dn) return;
        if (up || dn) {
          const d = up ? 1 : -1, trig = up ? hi + ofs : lo - ofs;
          const e = up ? Math.max(O(j), trig) : Math.min(O(j), trig);
          const sd = sl != null ? sl : Math.max(Math.abs(e - (d > 0 ? lo : hi)), 0.0005 * e);
          add(key, d, j, sd, tgtR, eod, e);
          return;
        }
      }
    }
    for (const key of ['orb15d', 'orb15d2']) if (cfg[key]) { const [ofs, tgt, sl] = cfg[key]; pending(key, 3, ofs, sl, tgt / sl); }
    pending('orb30s', 6, 0, null, 2);
    // 3) luka
    if (prevClose) {
      const gap = O(0) / prevClose - 1;
      if (Math.abs(gap) >= 0.003 && n > 1) {
        const d = gap > 0 ? -1 : 1;
        const dist = Math.abs(O(1) - prevClose);
        const tEnd = barAt(55);
        if (dist > 0 && (O(1) - prevClose) * gap > 0) add('gap', d, 1, dist, 1.0, tEnd != null ? tEnd : (complete ? last : n + 99));
      }
    }
    // 4) momentum dnia
    if (prevClose) {
      const i10 = barAt(25), i1530 = barAt(-30);
      if (i10 != null && i1530 != null && i10 < nClosed) {
        const r1 = C(i10) / prevClose - 1;
        if (r1 !== 0) add('mom', r1 > 0 ? 1 : -1, i1530, 0.004 * O(i1530), null, eod);
      }
    }
    // 4b) pozycje do 5 minut (jak _scalp w bot/cfd.py)
    if (cfg.scalp_from && new Intl.DateTimeFormat('en-CA', { timeZone: cfg.tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(openT)) >= cfg.scalp_from) {
      const NB = 6, go = (key, d, i, x) => {
        let sd = 0;
        for (let q = i - NB; q < i; q++) sd += (H(q) - L(q)) / NB;
        const m = out.length;
        add(key, d, i, sd, null, i);
        if (out.length > m) Object.assign(out[m], x);
      };
      if (prevClose && sigma && Object.keys(sigma).length) {
        const up = Math.max(O(0), prevClose), dn = Math.min(O(0), prevClose);
        let was = 0;
        for (let j = 0; j < n; j++) {
          const k = off(j), s = sigma[String(k)];
          if (k < 25 || (k + BM) % 30 || s == null || j + 1 > last || j >= eod || j >= nClosed || j + 1 < NB) continue;
          const upper = up * (1 + s), lower = dn * (1 - s), z = C(j) > upper ? 1 : C(j) < lower ? -1 : 0;
          if (z && z !== was) go('szum5', z, j + 1, { upper, lower });
          was = z;
        }
      }
      if (eod >= NB && eod <= last && eod - 1 < nClosed && C(eod - 1) !== O(eod - NB)) go('last5', C(eod - 1) > O(eod - NB) ? 1 : -1, eod);
    }
    // 5) wyjście z szumu (i wersja z twardym stopem)
    const nd = cfg.noise_days || 14;
    for (const [nkey, hard, give] of [['noise', false, false], ['noise1r', true, false], ['noise1g', true, true]]) if (prevClose && sigma && Object.keys(sigma).length) {
      const op = O(0), up = Math.max(op, prevClose), dn = Math.min(op, prevClose);
      let acc = 0, pos = null, best = null;
      for (let j = 0; j < n; j++) {
        if (give && pos && j >= pos.entryI && j <= eod) {   // ochrona zysku: po +2R wyjście przy oddaniu połowy zysku
          const g0 = pos.dir * (best - pos.entry) / pos.sd;
          if (g0 >= 2) {
            const floor = pos.entry + pos.dir * 0.5 * g0 * pos.sd;
            if ((pos.dir > 0 && L(j) <= floor) || (pos.dir < 0 && H(j) >= floor)) {
              const gap = (pos.dir > 0 && O(j) < floor) || (pos.dir < 0 && O(j) > floor);
              pos.exitI = j; pos.exitT = bars[j][0]; pos.exit = gap ? O(j) : floor; pos.reason = 'ochrona zysku';
              out.push(finish(pos)); pos = null;
            }
          }
        }
        if (hard && pos && j >= pos.entryI && j <= eod && ((pos.dir > 0 && L(j) <= pos.stop) || (pos.dir < 0 && H(j) >= pos.stop))) {
          const gap = (pos.dir > 0 && O(j) < pos.stop) || (pos.dir < 0 && O(j) > pos.stop);
          pos.exitI = j; pos.exitT = bars[j][0]; pos.exit = gap ? O(j) : pos.stop; pos.reason = 'stop';
          out.push(finish(pos)); pos = null;
        }
        if (pos && j >= pos.entryI) best = pos.dir > 0 ? Math.max(best, H(j)) : Math.min(best, L(j));
        acc += (H(j) + L(j) + C(j)) / 3;
        const vwap = acc / (j + 1), k = off(j);
        if (k < 25 || (k + BM) % 30) continue;
        const s = sigma[String(k)];
        if (s == null || j + 1 >= n || j >= eod || j >= nClosed) continue;
        const upper = up * (1 + s), lower = dn * (1 - s);
        if (pos) {
          const line = pos.dir > 0 ? Math.max(upper, vwap) : Math.min(lower, vwap);
          if ((pos.dir > 0 && C(j) < line) || (pos.dir < 0 && C(j) > line)) {
            pos.exitI = j + 1; pos.exitT = bars[j + 1][0]; pos.exit = O(j + 1); pos.reason = 'powrót do szumu';
            out.push(finish(pos)); pos = null;
          }
        }
        if (!pos && (C(j) > upper || C(j) < lower)) {
          const d = C(j) > upper ? 1 : -1;
          const line = d > 0 ? Math.max(upper, vwap) : Math.min(lower, vwap);
          const sd = Math.max(Math.abs(O(j + 1) - line), 0.002 * O(j + 1));
          pos = { strategy: nkey, dir: d, entryI: j + 1, entryT: bars[j + 1][0], entry: O(j + 1), stop: O(j + 1) - d * sd,
            target: null, sd, exitI: null, exitT: null, exit: null, reason: '', r: null, open: false, upper, lower };
          best = O(j + 1);
        }
      }
      if (pos) {
        if (eod < n) { pos.exitI = eod; pos.exitT = bars[eod][0]; pos.exit = C(eod); pos.reason = 'czas'; }
        out.push(finish(pos));
      }
    }
    void nd;
    // 6) przecięcie EMA 14/50 z trendem EMA 200 (stan EMA z poprzednich sesji: opt.ema albo cfg.ema; jak _emax w bot/cfd.py)
    const st0 = opt.ema || cfg.ema;
    if (st0 && (st0.nd || 0) >= 3) {
      const st = { ...st0 }, E14 = [], E50 = [], E200 = [], ATR = [];
      for (let j = 0; j < n; j++) {
        const tr = Math.max(H(j) - L(j), Math.abs(H(j) - st.pc), Math.abs(L(j) - st.pc));
        st.e14 += 2 / 15 * (C(j) - st.e14); st.e50 += 2 / 51 * (C(j) - st.e50); st.e200 += 2 / 201 * (C(j) - st.e200);
        st.atr += 2 / 15 * (tr - st.atr); st.pc = C(j);
        E14.push(st.e14); E50.push(st.e50); E200.push(st.e200); ATR.push(st.atr);
      }
      const lastC = Math.min(last, nClosed - 1);          // sygnały tylko na zamkniętych świecach
      let j = 2, cnt = 0;
      while (j <= lastC && j < last && cnt < 3) {       // wejście na otwarciu następnej świecy, także tej, która się dopiero tworzy
        const k = off(j);
        if (k < 10) { j++; continue; }
        if (k >= sessMin - 30) break;
        let d = 0;
        if (E14[j] > E50[j] && E14[j - 1] <= E50[j - 1] && C(j) > E200[j]) d = 1;
        else if (E14[j] < E50[j] && E14[j - 1] >= E50[j - 1] && C(j) < E200[j]) d = -1;
        if (!d) { j++; continue; }
        const i = j + 1, sd = 1.5 * ATR[j];
        let q = null;
        for (let kk = j + 1; kk <= lastC; kk++) if (d * (E14[kk] - E50[kk]) < 0) { q = kk; break; }
        let x;
        if (q != null && q + 1 <= Math.min(eod, last)) {
          x = run(d, i, sd, null, q, null);
          if (x.reason === 'czas') x = { exitI: q + 1, exit: O(q + 1), reason: 'przecięcie EMA' };
        } else x = run(d, i, sd, null, eod, null);
        out.push(finish({ strategy: 'emax', dir: d, entryI: i, entryT: bars[i][0], entry: O(i), stop: O(i) - d * sd, target: null, sd,
          exitI: x.exitI, exitT: x.exitI != null ? bars[x.exitI][0] : null, exit: x.exit, reason: x.reason, r: null, open: false }));
        cnt++;
        if (q == null) break;
        j = q + 1;
      }
    }
    return out;
  }

  // Zapowiedź: jakiej ceny brakuje strategiom do sygnału, z tego, co wiadomo po ostatniej zamkniętej świecy.
  // Zwraca [{strategy, dir, level, at, touch}]: przy `touch` wystarczy dotknięcie, inaczej o chwili `at` świeca musi się
  // zamknąć za poziomem. Strategie bez poziomu ceny (ORB 5, luka, momentum) pomijamy. Zgodność z simulate: tests/ahead.mjs.
  function ahead(bars, prevClose, sigma, cfg, opt = {}) {
    const BM = cfg.bar_min || 5, openT = opt.openT || (bars[0] && bars[0][0]);
    const nc = Math.min(opt.nClosed == null ? bars.length : opt.nClosed, bars.length), out = [];
    if (!nc || opt.complete) return out;
    const b = bars.slice(0, nc), sessMin = sessMinFor(cfg, openT), k = Math.round((b[nc - 1][0] - openT) / 60e3) + BM;   // k: tworząca się świeca
    if (b[0][0] !== openT || k !== nc * BM || k >= sessMin - BM) return out;                                          // dziura w świecach albo koniec dnia
    // tuż po zamknięciu świecy następnej jeszcze nie ma, a sygnał już zapadł – dokładamy ją, żeby go nie zapowiadać drugi raz
    const c0 = b[nc - 1][4], full = nc < bars.length ? bars : [...bars, [openT + k * 60e3, c0, c0, c0, c0]];
    const done = simulate(full, prevClose, sigma, cfg, { ...opt, nClosed: nc }), sure = full === bars ? done : simulate(bars, prevClose, sigma, cfg, { ...opt, nClosed: nc });
    const open = s => done.some(t => t.strategy === s && t.exitI == null);
    const add = (strategy, dir, level, at, touch = false) => out.push({ strategy, dir, level, at, touch });
    const end = openT + (k + BM) * 60e3;
    // wybicia z zakresu: do 150. minuty, raz dziennie
    for (const [key, nb, ofs, touch] of [['orb15', 3, 0, false], ['orb30', 6, 0, false], ['orb30s', 6, 0, true],
      ...['orb15d', 'orb15d2'].filter(x => cfg[x]).map(x => [x, 3, cfg[x][0], true])]) {
      if (nc < nb || k > 150 || (touch ? sure : done).some(t => t.strategy === key)) continue;
      const hi = Math.max(...b.slice(0, nb).map(x => x[2])) + ofs, lo = Math.min(...b.slice(0, nb).map(x => x[3])) - ofs;
      if (touch && b.slice(nb).some(x => x[2] >= hi && x[3] <= lo)) continue;                                        // obie strony w jednej świecy = dziś bez gry
      add(key, 1, hi, end, touch); add(key, -1, lo, end, touch);
    }
    // szum: decyzja co pół godziny
    if (prevClose && sigma) {
      let q = Math.max(k, 25); while ((q + BM) % 30) q += BM;
      const s = sigma[String(q)], op = b[0][1];
      if (s != null && q < sessMin - BM) for (const key of ['noise', 'noise1r', 'noise1g']) if (!open(key)) {
        add(key, 1, Math.max(op, prevClose) * (1 + s), openT + (q + BM) * 60e3); add(key, -1, Math.min(op, prevClose) * (1 - s), openT + (q + BM) * 60e3);
      }
    }
    // pozycje do 5 minut: Szum 5 min tylko przy świeżym wyjściu za granicę, ostatnie 5 minut – cena z początku ostatnich 30 minut
    if (cfg.scalp_from && new Intl.DateTimeFormat('en-CA', { timeZone: cfg.tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(openT)) >= cfg.scalp_from) {
      let q = Math.max(k, 25); while ((q + BM) % 30) q += BM;
      const s = prevClose && sigma && sigma[String(q)], up = Math.max(b[0][1], prevClose), dn = Math.min(b[0][1], prevClose);
      if (s != null && s !== false && q < sessMin - BM) {
        const j = (q - 30) / BM, s0 = q >= 55 ? sigma[String(q - 30)] : null, c = s0 != null && b[j] ? b[j][4] : null;
        if (c == null || c <= up * (1 + s0)) add('szum5', 1, up * (1 + s), openT + (q + BM) * 60e3);
        if (c == null || c >= dn * (1 - s0)) add('szum5', -1, dn * (1 - s), openT + (q + BM) * 60e3);
      }
      if (k === sessMin - 2 * BM && nc >= 6) { add('last5', 1, b[nc - 5][1], end); add('last5', -1, b[nc - 5][1], end); }
    }
    // EMA: cena zamknięcia, przy której EMA 14 przetnie EMA 50 po właściwej stronie EMA 200
    const st = opt.ema || cfg.ema;
    if (st && (st.nd || 0) >= 3 && nc >= 2 && k >= 10 && k < sessMin - 30 && !open('emax') && done.filter(t => t.strategy === 'emax').length < 3) {
      let { e14, e50, e200 } = st;
      const pre = done.filter(t => t.strategy === 'emax').pop();
      let free = !pre;                                        // po zagraniu następne dopiero, gdy średnie raz przetną się w drugą stronę
      b.forEach((x, i) => {
        e14 += 2 / 15 * (x[4] - e14); e50 += 2 / 51 * (x[4] - e50); e200 += 2 / 201 * (x[4] - e200);
        if (pre && i >= pre.entryI && pre.dir * (e14 - e50) < 0) free = true;
      });
      const x = (e50 * (1 - 2 / 51) - e14 * (1 - 2 / 15)) / (2 / 15 - 2 / 51);
      if (free && e14 <= e50) add('emax', 1, Math.max(x, e200), end);
      if (free && e14 >= e50) add('emax', -1, Math.min(x, e200), end);
    }
    return out;
  }

  // Ticki → świece 5-min (sklejanie z już znanymi świecami).
  function addTick(bars, t, price, openT, BM = 5) {
    if (t < openT) return bars;
    const start = openT + Math.floor((t - openT) / (BM * 60000)) * BM * 60000;
    const b = bars[bars.length - 1];
    if (b && b[0] === start) { b[2] = Math.max(b[2], price); b[3] = Math.min(b[3], price); b[4] = price; }
    else if (!b || start > b[0]) bars.push([start, price, price, price, price]);
    return bars;
  }

  // Odsiew błędnych cen z notowań na żywo (28.12.2026: jedna taka cena wystrzeliła świecę w górę, a w XTB nic się nie działo).
  // W strumieniu trafiają się transakcje pakietowe i spóźnione, zawarte daleko od rynku. Cenę dalej niż `tol` od mediany
  // ostatnich przyjętych wstrzymujemy. Gdy rynek naprawdę skoczył, kolejne transakcje to potwierdzają (`need` z rzędu,
  // co najmniej `span` ms) i wtedy przechodzą wszystkie wstrzymane; jeśli cena wróciła, wstrzymane przepadają.
  function tickFilter({ tol = 0.001, need = 4, span = 3000, hold = true } = {}) {
    let ok = [], wait = [];
    const mid = () => ok.slice().sort((a, b) => a - b)[ok.length >> 1];
    const near = (a, b) => Math.abs(a / b - 1) <= tol;
    const take = x => { ok.push(x.p); if (ok.length > 5) ok.shift(); };
    return x => {                                       // x: {p, t}; zwraca transakcje do użycia (zwykle [x] albo [])
      if (!(x.p > 0)) return [];
      if (ok.length ? near(x.p, mid()) : !hold) { wait = []; take(x); return [x]; }
      if (wait.length && Math.abs(x.p / wait[wait.length - 1].p - 1) > 3 * tol) wait = [];     // szybki ruch też ma się potwierdzić
      wait.push(x);
      if (wait.length < need || Math.abs(x.t - wait[0].t) < span) return [];
      const out = wait; ok = []; wait = [];
      out.forEach(take);
      return out;
    };
  }

  // Świece 1-min do wykresu (nie do sygnałów): serwer (indeks) + transakcje ETF-u z przeglądarki przeliczone na indeks.
  function minuteBars(srv, etf, k, openT, closeT) {
    return mergeBars(srv || [], k > 0 ? etf || [] : [], k).filter(b => b[0] >= openT && b[0] < closeT);
  }
  // Brakujące minuty w środku wykresu: [[od, do], …] (ms)
  function minuteHoles(bars) {
    const out = [];
    for (let i = 1; i < bars.length; i++) if (bars[i][0] - bars[i - 1][0] > 2 * 60e3) out.push([bars[i - 1][0] + 60e3, bars[i][0]]);
    return out;
  }
  // Zagrania są liczone na świecach 5-min, więc ich czas to początek pięciominutówki. Na wykresie 1-min znacznik ma stać
  // przy minucie, w której cena naprawdę doszła do wejścia albo wyjścia. Zwraca [czas wejścia, czas wyjścia].
  function minuteOf(tr, bars, BM = 5) {
    const find = (t, px, from, atEnd) => {
      const w = bars.filter(b => b[0] >= Math.max(t, from) && b[0] < t + BM * 60e3);
      if (!w.length) return t;
      return (atEnd ? w[w.length - 1] : w.find(b => b[3] <= px && px <= b[2]) || w[0])[0];
    };
    const a = find(tr.entry_t, tr.entry, 0, false);
    return [a, tr.exit_t ? find(tr.exit_t, tr.exit, a, tr.reason === 'czas') : tr.exit_t];
  }

  // Świece z serwera (indeks) mają pierwszeństwo przed sklejonymi w przeglądarce. Wyjątek: ostatnia z serwera,
  // bo mogła być jeszcze niepełna w chwili eksportu. f: poprawka na zmianę przelicznika świec z przeglądarki.
  function mergeBars(srv, own, f = 1) {
    const m = new Map(srv.map(b => [b[0], b.slice(0, 5)])), end = srv.length ? srv[srv.length - 1][0] : -Infinity;
    for (const b of own) if (!m.has(b[0]) || b[0] === end) m.set(b[0], f === 1 ? b : [b[0], ...b.slice(1, 5).map(v => Math.round(v * f * 100) / 100)]);
    return [...m.values()].sort((x, y) => x[0] - y[0]);
  }

  // Przelicznik ETF → indeks: z bota (te same świece indeksu i ETF-u), a gdy go brak – z wczorajszych zamknięć.
  function scaleOf(cfg, prev, pc, now = Date.now()) {
    const s = cfg && cfg.scale;
    return s && s.value > 0 && now - Date.parse(s.at) < 6 * 864e5 ? s.value : prev / pc;
  }

  const api = { SCALP, simulate, ahead, addTick, tickFilter, mergeBars, minuteBars, minuteHoles, minuteOf, scaleOf, sessionOpen, sessMinFor };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.Assist = api;
})(typeof window !== 'undefined' ? window : globalThis);
