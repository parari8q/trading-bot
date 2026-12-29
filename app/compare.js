// Porównanie własnych transakcji CFD (dziennik w przeglądarce) z zagraniami strategii z cfd.json.
// Tylko obliczenia, bez wyglądu – sprawdzane w tests/compare.mjs. Godziny są w czasie polskim.
(function (root) {
  'use strict';
  const MIN = 60e3, EARLY = 5, FRESH = 15;             // minuty: ile przed sygnałem i ile po nim to wciąż „zgodnie z sygnałem”
  const CAP = 80;                                      // tyle ostatnich zagrań strategii zapisuje bot/cfd.py („recent”)
  const PLTZ = 'Europe/Warsaw';
  const SETUP = { 'Wybicie z 5 min': ['orb5', 'orb5m'], 'Wybicie z 15 min': ['orb15', 'orb15d', 'orb15d2'], 'Wybicie z 30 min': ['orb30s', 'orb30'],
    'Zamknięcie luki': ['gap'], 'Wyjście z szumu': ['noise1r', 'noise1g', 'noise'], 'Momentum dnia': ['mom'], 'Przecięcie EMA': ['emax'], 'Szybkie 5 min': ['szum5', 'last5'] };
  const has = x => x != null && x !== '';
  const plDay = ms => new Intl.DateTimeFormat('en-CA', { timeZone: PLTZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(ms));

  function tzOffset(ms) {
    const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone: PLTZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
      .formatToParts(new Date(ms)).map(x => [x.type, x.value]));
    return Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute) - Math.floor(ms / MIN) * MIN;
  }
  // Data i godzina wpisane w dzienniku → chwila w ms (null, gdy brak godziny)
  function when(date, time) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date || '') || !/^\d{2}:\d{2}/.test(time || '')) return null;
    const g = Date.parse(`${date}T${time.slice(0, 5)}:00Z`);
    return g - tzOffset(g - tzOffset(g));
  }

  // Zagrania wszystkich strategii rynku: historia + bieżąca sesja; „from” = od kiedy dana strategia ma pełne dane.
  function book(m) {
    const seen = new Map(), from = {};
    for (const s of m.strategies || []) {
      const rec = s.recent || [];
      for (const x of rec) seen.set(`${s.id}|${x.entry_t}`, { strategy: s.id, dir: x.dir, entry_t: x.entry_t, exit_t: x.exit_t, entry: x.entry, stop: x.stop, r: x.r, reason: x.reason, date: x.date, open: x.r == null });
      if (rec.length) from[s.id] = rec.length >= CAP ? rec[rec.length - 1].date : '';       // '' = cała historia, uzupełniane niżej
    }
    const first = [...seen.values()].map(x => x.date).sort()[0];
    for (const k of Object.keys(from)) from[k] = from[k] || first;
    const t = m.today;
    for (const x of (t && t.trades) || []) {
      const k = `${x.strategy}|${x.entry_t}`;
      if (!seen.has(k)) seen.set(k, { strategy: x.strategy, dir: x.dir, entry_t: x.entry_t, exit_t: x.exit_t, entry: x.entry, stop: x.stop, r: x.open ? null : x.r, reason: x.reason, date: t.date, open: !!x.open });
    }
    const list = [...seen.values()], days = list.map(x => x.date).sort();
    // dzień jest rozstrzygnięty, gdy bot policzył już całą sesję; początek = najpóźniejszy z początków (lista ma limit na strategię)
    const last = t ? (t.complete ? t.date : null) : null;
    return { list, from, start: Object.values(from).sort().pop() || null, done: last || days.filter(d => !t || d < t.date).pop() || null };
  }

  // Wynik własnego zagrania w R: po opłatach, jeśli znamy wielkość pozycji.
  function mine(t) {
    const d = t.dir === 'short' ? -1 : 1, risk = Math.abs(t.entry - t.stop);
    if (!has(t.exit) || !(risk > 0)) return null;
    return (d * (t.exit - t.entry) - (+t.qty > 0 ? (+t.fees || 0) / +t.qty : 0)) / risk;
  }

  /* Do czego pasuje zagranie z dziennika. rank(strategia) → 0 sprawdzona, 1 w testach, 2 nie przeszła testu. Wynik v:
     match – wejście przy sygnale, late – sygnał był dużo wcześniej, ale pozycja strategii jeszcze trwała,
     against – strategie miały wtedy pozycję tylko w drugą stronę, none – żadnego sygnału,
     time – brak godziny wejścia, wait – bot nie policzył jeszcze tej sesji, old – sesja starsza niż dane, gone – sygnału asystenta nie ma u bota. */
  function match(t, b, rank) {
    if (!b || !t.date_in) return { v: 'old' };
    const d = t.dir === 'short' ? -1 : 1, at = when(t.date_in, t.time_in);
    const lag = x => (at == null ? null : Math.round((at - x.entry_t) / MIN));
    if (t.sig && t.sig.s) {                             // wpis zrobiony przyciskiem przy sygnale – wiadomo, o które zagranie chodzi
      const x = b.list.find(y => y.strategy === t.sig.s && y.entry_t === t.sig.t);
      if (x) return x.dir !== d ? { v: 'against', tr: x, lag: lag(x) } : { v: lag(x) > FRESH ? 'late' : 'match', tr: x, lag: lag(x) };
      const day = plDay(t.sig.t);
      return { v: !b.done || day > b.done ? 'wait' : b.from[t.sig.s] && day < b.from[t.sig.s] ? 'old' : 'gone', lag: null };
    }
    const day = b.list.filter(x => x.date === t.date_in);
    if (at == null) {
      if (b.start && t.date_in < b.start) return { v: 'old' };
      return { v: 'time' };
    }
    const setup = SETUP[t.setup] || [];
    const alive = x => at >= x.entry_t - EARLY * MIN && (x.exit_t == null || at <= x.exit_t + EARLY * MIN);
    const near = x => Math.abs(at - x.entry_t - (FRESH - EARLY) / 2 * MIN) <= (FRESH + EARLY) / 2 * MIN;
    const cand = day.filter(x => x.dir === d && (near(x) || alive(x))).map(x => ({ x, k: [setup.includes(x.strategy) ? 0 : 1, rank(x.strategy) === 2 ? 1 : 0, near(x) ? 0 : 1, rank(x.strategy), Math.abs(at - x.entry_t)] }))
      .sort((p, q) => { for (let i = 0; i < p.k.length; i++) if (p.k[i] !== q.k[i]) return p.k[i] - q.k[i]; return 0; });
    if (cand.length) { const x = cand[0].x; return { v: near(x) ? 'match' : 'late', tr: x, lag: lag(x) }; }
    if (b.start && t.date_in < b.start) return { v: 'old' };
    const opp = day.filter(x => x.dir === -d && rank(x.strategy) !== 2 && alive(x)).sort((p, q) => rank(p.strategy) - rank(q.strategy) || q.entry_t - p.entry_t)[0];
    if (opp) return { v: 'against', tr: opp, lag: lag(opp) };
    return { v: !b.done || t.date_in > b.done ? 'wait' : 'none' };
  }

  // Podsumowanie zamkniętych zagrań: rows = [{t, c}] (zagranie i wynik match). Średnie liczone tylko tam, gdzie znamy oba wyniki.
  const mean = a => (a.length ? a.reduce((s, x) => s + x, 0) / a.length : null);
  function groups(rows, rank) {
    const G = { signal: [], weak: [], late: [], own: [] };
    for (const { t, c } of rows) {
      const r = mine(t);
      if (r == null) continue;
      const k = c.v === 'match' ? (rank(c.tr.strategy, t.symbol) === 2 ? 'weak' : 'signal') : c.v === 'late' ? 'late' : c.v === 'none' || c.v === 'against' ? 'own' : null;
      if (k) G[k].push({ r, s: k !== 'own' && c.tr.r != null ? c.tr.r : null });
    }
    return Object.fromEntries(Object.entries(G).map(([k, a]) => { const both = a.filter(x => x.s != null);
      return [k, { n: a.length, avg: mean(a.map(x => x.r)), sum: a.reduce((s, x) => s + x.r, 0), both: both.length, mine: mean(both.map(x => x.r)), strat: mean(both.map(x => x.s)) }]; }));
  }
  // Co dałoby branie każdego sygnału danej strategii od dnia `since` (tylko zakończone zagrania)
  function every(b, sid, since) {
    const a = b.list.filter(x => x.strategy === sid && x.r != null && x.date >= since);
    return { n: a.length, sum: a.reduce((s, x) => s + x.r, 0), avg: mean(a.map(x => x.r)), full: !!b.from[sid] && b.from[sid] <= since };
  }

  const api = { when, book, match, mine, groups, every, FRESH };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.Compare = api;
})(typeof window !== 'undefined' ? window : globalThis);
