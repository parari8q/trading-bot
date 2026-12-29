// Aplikacja „Trading na niby” – statyczna strona czytająca pliki z data/ (eksport: python -m bot.cli export).
const $view = document.getElementById('view');
const $fresh = document.getElementById('fresh');
const cache = {};
const STRAT_COLOR = { A_reversal: '#4c9aff', B_breakout: '#f2c14e', C_reclaim: '#b18cff' };
const STRAT_LETTER = { A_reversal: 'A', B_breakout: 'B', C_reclaim: 'C' };
const ROLE = { champion: '👑 mistrz', challenger: '🥊 pretendent', retired: 'emerytowana' };
const REASON = { stop: 'stop loss', signal: 'sygnał wyjścia', time: 'limit czasu', trail: 'stop kroczący' };

// Różnica „kontrakt terminowy − indeks” z bota (co ~15 min). XTB wycenia US100/US30 według kontraktu,
// więc z nią ceny w apce wyglądają jak w XTB bez ręcznego wpisywania.
const BASIS = {};
async function load(name) {
  if (!cache[name]) {
    cache[name] = fetch(`data/${name}`, { cache: 'no-cache' }).then(r => {
      if (!r.ok) throw new Error(`${name}: ${r.status}`);
      return r.json();
    }).then(j => {
      if (name === 'cfd.json') for (const m of j.markets || []) if (m.assist && m.assist.basis) BASIS[m.id] = m.assist.basis;
      // emerytowane wersje już nie grają – nie pokazujemy ich w aplikacji (decyzja właściciela 24.12.2026);
      // ich historia zostaje w repozytorium (state/ledger, state/portfolios, changelog)
      if (name === 'variants.json' && Array.isArray(j)) return j.filter(v => v.role !== 'retired');
      return j;
    }).catch(e => { delete cache[name]; throw e; });
  }
  return cache[name];
}

// --- formatowanie ---------------------------------------------------------------------------
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (x, d = 2) => x == null ? '–' : x.toLocaleString('pl-PL', { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (x, d = 1) => x == null ? '–' : `<span class="${x >= 0 ? 'up' : 'down'}">${x > 0 ? '+' : ''}${num(x, d)}%</span>`;
const cur = m => m === 'GPW' ? 'zł' : m === 'DE' ? '€' : '$';
const dmy = s => s ? `${s.slice(8, 10)}.${s.slice(5, 7)}` : '–';
const dmyy = s => s ? `${s.slice(8, 10)}.${s.slice(5, 7)}.${s.slice(0, 4)}` : '–';
const md = s => esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/`(.+?)`/g, '<code>$1</code>');
const badge = v => `<span class="badge ${v.role}">${ROLE[v.role] || v.role}</span>` + (v.experimental ? ' <span class="badge exp">🧪 eksperyment</span>' : '');

function spark(points, w = 120, h = 32, base = 1000) {
  if (!points || points.length < 2) return '<span class="muted small">brak danych</span>';
  const ys = points.map(p => p[1]);
  const lo = Math.min(base, ...ys), hi = Math.max(base, ...ys), span = hi - lo || 1;
  const x = i => (i / (points.length - 1)) * (w - 2) + 1;
  const y = v => h - 1 - ((v - lo) / span) * (h - 2);
  const d = ys.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
  const col = ys[ys.length - 1] >= base ? 'var(--up)' : 'var(--down)';
  return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
    <line x1="0" x2="${w}" y1="${y(base)}" y2="${y(base)}" stroke="var(--line)" stroke-dasharray="3 3"/>
    <path d="${d}" fill="none" stroke="${col}" stroke-width="1.6"/></svg>`;
}

function equityChart(points, base = 1000) {
  if (!points || points.length < 2) return '<p class="muted">Brak danych o kapitale.</p>';
  const w = 800, h = 220, padL = 48, padB = 22;
  const ys = points.map(p => p[1]);
  const lo = Math.min(base, ...ys) * 0.995, hi = Math.max(base, ...ys) * 1.005, span = hi - lo || 1;
  const x = i => padL + (i / (points.length - 1)) * (w - padL - 8);
  const y = v => 8 + (1 - (v - lo) / span) * (h - padB - 8);
  const d = ys.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
  const ticks = [lo, base, hi].map(v => `<text x="${padL - 6}" y="${y(v) + 4}" text-anchor="end" fill="var(--muted)" font-size="11">${Math.round(v)}</text>`).join('');
  const n = points.length;
  const xl = [0, Math.floor(n / 2), n - 1].map((i, j) => `<text x="${x(i)}" y="${h - 4}" text-anchor="${['start', 'middle', 'end'][j]}" fill="var(--muted)" font-size="11">${dmy(points[i][0])}</text>`).join('');
  const col = ys[n - 1] >= base ? 'var(--up)' : 'var(--down)';
  return `<svg viewBox="0 0 ${w} ${h}" width="100%" role="img" aria-label="Kapitał na niby">
    <line x1="${padL}" x2="${w - 8}" y1="${y(base)}" y2="${y(base)}" stroke="var(--line)" stroke-dasharray="4 4"/>
    ${ticks}${xl}<path d="${d}" fill="none" stroke="${col}" stroke-width="2"/></svg>`;
}

// --- pasek świeżości danych -------------------------------------------------------------------
// --- raport kwartalny spółki: ostrzeżenie o możliwej luce --------------------------------------
const EARN_DAYS = 10;
let EARN = {};
const loadEarn = async () => { EARN = await load('earnings.json').catch(() => ({})); };
// najbliższy raport: { days, soon, when } albo null; dni liczone według daty na giełdzie spółki
function earnInfo(sym) {
  const e = EARN[sym]; if (!e || !e.length) return null;
  const eu = /\.(WA|DE)$/.test(sym), today = tzDate(Date.now(), eu ? 'Europe/Warsaw' : 'America/New_York'), last = e[e.length - 1];
  if (last < today) return null;
  const days = Math.max(0, Math.round((Date.parse(e[0]) - Date.parse(today)) / 864e5));
  return { days, soon: days <= EARN_DAYS, when: e.length > 1 ? `między ${dmy(e[0])} a ${dmy(last)}` : dmy(e[0]), range: e.length > 1, eu };
}
const earnIn = i => i.range ? `wyniki ${i.when}` : i.days === 0 ? `wyniki dziś (${i.when})` : i.days === 1 ? `wyniki jutro (${i.when})` : `wyniki za ${i.days} dni (${i.when})`;
const earnBox = sym => { const i = earnInfo(sym); return i && i.soon ? `<p class="why earn">⚠️ <b>Uwaga, ${earnIn(i)}.</b> Po raporcie kurs może otworzyć się z luką i przeskoczyć stop loss.${i.eu ? ' Termin wg Yahoo jest przybliżony, sprawdź go w kalendarzu spółki.' : ''}</p>` : ''; };
const earnTag = sym => { const i = earnInfo(sym); return i && i.soon ? `<div class="small earntag">⚠️ ${earnIn(i)}</div>` : ''; };

async function renderFresh() {
  try {
    const m = await load('meta.json');
    const gen = new Date(m.generated_utc);
    const genTxt = gen.toLocaleString('pl-PL', { timeZone: 'Europe/Warsaw', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
    const ageH = (Date.now() - gen.getTime()) / 36e5;
    const parts = [`Notowania: GPW <b>${dmy(m.data.GPW)}</b> · USA <b>${dmy(m.data.US)}</b>`,
      `aktualizacja <b>${genTxt}</b>` + (ageH > 30 ? ` <span class="warn">(${Math.round(ageH)} h temu)</span>` : '')];
    if (m.vix) parts.push(`VIX <b>${num(m.vix.value, 1)}</b> (${m.vix.week_change_pct > 0 ? '+' : ''}${num(m.vix.week_change_pct, 0)}% w tydz.)`);
    const lag = Object.keys(m.lagging || {});
    if (lag.length) parts.push(`<span class="warn">czekamy na najnowszą sesję: ${lag.join(', ')}</span>`);
    $fresh.innerHTML = parts.join(' · ');
  } catch (e) { $fresh.innerHTML = '<span class="warn">Brak danych – eksport jeszcze nie działał.</span>'; }
}


// pasek „Dziś”: najważniejsze w jednym miejscu (CFD, akcje, nauka)
async function todayStrip(nSig, live) {
  const c = await load('cfd.json').catch(() => null);
  const idx = await load('puzzles/index.json').catch(() => null);
  const tiles = [];
  if (c && c.markets) {
    const ST = { 'trwa': '🟢', 'przed otwarciem': '⏳', 'zamknięta': '⚪' };
    const line = m => { const trs = m.today?.trades || []; const r = trs.reduce((s, x) => s + (x.open ? (x.notes?.unreal_r || 0) : (x.r || 0)), 0);
      return `${ST[m.session] || ''} ${esc(m.xtb)}: ${trs.length ? `${trs.length} zagr. ${rr(r)}` : 'bez zagrań'}`; };
    tiles.push(`<a class="tcard" href="#/cfd"><div class="k">⚡ CFD na żywo</div><div class="s" style="line-height:1.6;color:var(--text)">${c.markets.map(line).join('<br>')}</div></a>`);
  }
  const meta = await load('meta.json').catch(() => null);
  if (meta && meta.breadth) {
    const b = meta.breadth, word = x => x >= 60 ? 'mocno' : x >= 40 ? 'mieszanie' : 'słabo';
    tiles.push(`<div class="tcard" title="Jaka część spółek jest nad swoją średnią z 200 sesji (trend długi) i 50 sesji (trend średni)"><div class="k">🌡️ Kondycja rynku</div>
      <div class="s" style="line-height:1.6;color:var(--text)">${Object.entries(b).map(([k, x]) => `${k}: <b>${word(x.above200_pct)}</b> <span class="muted">· ${num(x.above200_pct, 0)}% nad śr. 200 · ${num(x.above50_pct, 0)}% nad śr. 50</span>`).join('<br>')}</div></div>`);
  }
  const mt = await window.MARKET.homeTile();
  if (mt) tiles.push(mt);
  const jr = jrLoad(), jOpen = jr.filter(x => x.exit == null || x.exit === '');
  tiles.push(`<a class="tcard" href="#/variants/dziennik"><div class="k">📒 Mój dziennik</div><div class="v">${jr.length ? `${jOpen.length} otwarte` : 'Zacznij zapisywać'}</div>
    <div class="s">${jr.length ? `${jr.length - jOpen.length} zamkniętych zagrań` : 'swoje zagrania: wynik w R, błędy, kalendarz'}</div></a>`);
  tiles.push(`<a class="tcard" href="#/" onclick="document.getElementById('sig')?.scrollIntoView({behavior:'smooth'});return false"><div class="k">📊 Akcje A/B/C</div><div class="v">${nSig ? `${nSig} sygn. mistrzów` : 'bez sygnałów'}</div><div class="s">GPW i USA, na następną sesję</div></a>`);
  const sc = idx ? pzScore(idx) : null;
  tiles.push(`<a class="tcard" href="#/nauka"><div class="k">🎓 Nauka</div><div class="v">${sc ? `Zadania ${sc.n}/${sc.total}` : 'Zadania'}</div>
    <div class="s">long czy short? · zagraj sesję</div></a>`);
  return `<div class="today">${tiles.join('')}</div>`;
}

// --- Pulpit: na górze wynik dnia, co gra teraz i jedno zdanie (ustalenia z właścicielem 24.12.2026) ----------
const zlTxt = x => `${x > 0 ? '+' : x < 0 ? '−' : ''}${num(Math.abs(x), 2)} zł`;
const zlSpan = x => `<span class="${x > 0 ? 'up' : x < 0 ? 'down' : 'muted'}">${zlTxt(x)}</span>`;
function homeTop(c, variants, nSig) {
  const F = FEATURED, featV = id => id in (F.akcje || {});
  let featSum = 0, allSum = 0;
  const playing = [], extra = { n: 0 };
  // CFD: dzisiejsza (albo ostatnia) sesja każdego rynku – zamknięte zagrania + niezrealizowany wynik otwartych
  const cfdDays = new Set();
  for (const m of (c?.markets || [])) {
    const t = m.today;
    if (!t) continue;
    cfdDays.add(t.date);
    const name = Object.fromEntries(m.strategies.map(x => [x.id, x.short]));
    for (const x of t.trades || []) {
      const v = x.open ? (x.notes?.unreal_pnl || 0) : (x.pnl || 0);
      allSum += v;
      if (isFeatCfd(x.strategy, m.id)) featSum += v;
      if (x.open) {
        if (isFeatCfd(x.strategy, m.id)) playing.push({ href: `#/cfd/${m.id}`, what: `${name[x.strategy] || x.strategy} · ${m.xtb} ${x.dir > 0 ? '⬆ kupno' : '⬇ sprzedaż'}`, v, r: x.notes?.unreal_r });
        else extra.n++;
      }
    }
  }
  // Akcje: zmiana kapitału wersji od poprzedniej sesji
  let stockDay = null;
  for (const v of variants.filter(v => v.role !== 'retired')) {
    const eq = v.equity || [];
    if (eq.length < 2) continue;
    const d = eq[eq.length - 1][1] - eq[eq.length - 2][1];
    stockDay = eq[eq.length - 1][0];
    allSum += d;
    if (featV(v.id)) featSum += d;
    for (const p of v.positions || []) {
      if (featV(v.id)) playing.push({ href: `#/chart/${encodeURIComponent(p.symbol)}`, what: `${p.name} · ${v.id}`, pct: p.change_pct });
      else extra.n++;
    }
  }
  const up = playing.filter(x => (x.v ?? x.pct ?? 0) > 0).length;
  const sessOn = (c?.markets || []).filter(m => m.session === 'trwa').map(m => m.xtb);
  const sentence = [
    sessOn.length ? `Trwa sesja (${sessOn.join(', ')}).` : 'Rynki CFD teraz zamknięte.',
    playing.length ? `Gra ${playing.length} ${playing.length === 1 ? 'pozycja' : playing.length < 5 ? 'pozycje' : 'pozycji'} wybranych strategii, ${up} na plusie.` : 'Wybrane strategie nie mają teraz otwartych pozycji.',
    nSig ? `Akcje: ${nSig} ${nSig === 1 ? 'sygnał' : nSig < 5 ? 'sygnały' : 'sygnałów'} na następną sesję.` : 'Akcje: bez nowych sygnałów.',
  ].join(' ');
  const when = [...cfdDays].sort().slice(-1)[0];
  const feat = [...Object.entries(F.cfd || {}), ...Object.entries(F.akcje || {})];
  const short = {};
  for (const m of (c?.markets || [])) for (const x of m.strategies) short[x.id] = x.short;
  return `<section class="hometop">
    <div class="today">
      <div class="tcard"><div class="k">💰 Wynik dnia na niby</div><div class="v">${zlSpan(featSum)}</div>
        <div class="s">wybrane strategie${when ? ` · CFD ${dmy(when)}` : ''}${stockDay ? ` · akcje ${dmy(stockDay)}` : ''}<br><span class="muted">wszystkie strategie: ${zlTxt(allSum)}</span></div></div>
      <div class="tcard"><div class="k">▶️ Co gra teraz</div>
        ${playing.length ? `<div class="playlist">${playing.slice(0, 6).map(x => `<div class="row spread"><a href="${x.href}">${esc(x.what)}</a><span>${x.v != null ? zlSpan(x.v) : pct(x.pct)}</span></div>`).join('')}</div>${playing.length > 6 ? `<div class="s muted">+ ${playing.length - 6} więcej</div>` : ''}` : '<div class="v muted">nic</div>'}
        ${extra.n ? `<div class="s muted">+ ${extra.n} u pozostałych strategii</div>` : ''}</div>
    </div>
    <p class="daysent">${esc(sentence)}</p>
    ${feat.length ? `<details class="small"><summary>Dlaczego na wierzchu te strategie: ${feat.map(([id]) => esc(short[id] || id)).join(', ')}</summary>
      <ul>${feat.map(([id, why]) => `<li>${esc(why)}</li>`).join('')}</ul>
      <p class="muted">Wybrane według wyników na latach danych (zarabiają nawet przy 3× wyższych kosztach), nie według ostatnich dni. Strategie CFD są sprawdzone tylko na Nasdaq 100 (US100): na S&P 500 test na 8 latach wypadł słabo, a dla Dow Jones nie ma długich darmowych danych. Pozostałe strategie dalej grają na niby – są niżej i w zakładce Strategie.</p></details>` : ''}
  </section>`;
}

async function viewHome() {
  const [signals, variants] = await Promise.all([load('signals.json'), load('variants.json'), loadEarn(), loadFeatured()]);
  const live = await load('live.json').catch(() => null);
  const cfd = await load('cfd.json').catch(() => null);
  const active = variants.filter(v => v.role !== 'retired');
  // ten sam sygnał u kilku wersji = jedna karta z listą wersji
  const grouped = {};
  for (const s of signals) {
    const k = `${s.symbol}|${s.strategy}|${s.limit}`;
    const g = (grouped[k] ||= { ...s, variants: [], champion: false });
    g.variants.push(s.variant);
    if (s.role === 'champion' && !s.experimental) { g.champion = true; g.experimental = false; }
  }
  const main = Object.values(grouped).filter(s => s.champion);
  const other = Object.values(grouped).filter(s => !s.champion);
  const card = s => `<div class="card ${s.experimental ? 'exp' : ''}">
      <div class="row spread"><h3>🟢 KUP ${esc(s.name)}</h3><span class="badge" style="color:${STRAT_COLOR[s.strategy]}">${s.variants.join(' · ')}</span></div>
      <dl class="kv"><dt>Limit</dt><dd>${num(s.limit)} ${cur(s.market)}</dd>
        <dt>Stop loss</dt><dd>${num(s.stop)} ${cur(s.market)} (${pct(s.stop_pct)})</dd>
        <dt>Strategia</dt><dd>${esc(s.strategy_name)}</dd></dl>
      ${earnBox(s.symbol)}
      ${s.why ? `<p class="why">💡 ${esc(s.why)}</p>` : ''}
      <div class="row" style="margin-top:10px"><a class="btn" href="#/chart/${encodeURIComponent(s.symbol)}">Pokaż na wykresie</a></div></div>`;
  // otwarte pozycje: spółka -> wersje
  const pos = {};
  for (const v of active) for (const p of v.positions) {
    const k = p.symbol; (pos[k] ||= { ...p, variants: [] }).variants.push(v.id);
  }
  const posRows = Object.values(pos).sort((a, b) => (b.change_pct ?? 0) - (a.change_pct ?? 0)).map(p => `
    <tr class="click" onclick="location.hash='#/chart/${encodeURIComponent(p.symbol)}'">
      <td>${esc(p.name)}${earnTag(p.symbol)}</td><td class="hide-sm">${p.variants.join(', ')}</td><td class="hide-sm">${dmy(p.entry_date)}</td>
      <td class="num">${num(p.entry_price)} ${cur(p.market)}</td><td class="num">${num(p.last_close)}</td>
      <td class="num">${pct(p.change_pct)}</td><td class="num">${num(p.stop)}</td></tr>`).join('');
  const STATUS = { below: '🔴 kurs zszedł do SL', near: '🟠 blisko SL (<2%)', ok: '🟢 ok' };
  const anyOpen = live && Object.values(live.markets).some(m => m.open);
  const liveHtml = !live ? '' : `
    <h2>Teraz w trakcie sesji <span class="muted small">(${Object.entries(live.markets).map(([m, x]) => `${m}: ${x.open ? 'otwarta' : 'zamknięta'}${x.last_time ? `, dane z ${timePL(x.last_time)}` : ''}${x.delay_min ? `, opóźn. ~${x.delay_min} min` : ''}`).join(' · ')})</span></h2>
    ${live.provisional.length ? `<p class="small muted">Wstępne sygnały: powstałyby, gdyby sesja zamknęła się po obecnej cenie. Potwierdzenie dopiero po zamknięciu.</p>
      <div class="grid">${live.provisional.map(s => `<div class="card exp"><div class="row spread"><h3>⏳ ${esc(s.name)}</h3><span class="badge" style="color:${STRAT_COLOR[s.strategy]}">${s.variants.join(' · ')}</span></div>
        <dl class="kv"><dt>Teraz</dt><dd>${num(s.price)} ${cur(s.market)}</dd><dt>Stop (wstępnie)</dt><dd>${num(s.stop)}</dd><dt>Strategia</dt><dd>${esc(s.strategy_name)}</dd></dl>
        ${earnBox(s.symbol)}${s.why ? `<p class="why">💡 ${esc(s.why)}</p>` : ''}<div class="row" style="margin-top:10px"><a class="btn" href="#/chart/${encodeURIComponent(s.symbol)}">Wykres</a></div></div>`).join('')}</div>`
      : `<p class="muted small">${anyOpen ? 'Na razie żadna strategia nie daje wstępnego sygnału.' : 'Brak wstępnych sygnałów.'}</p>`}
    ${live.positions.length ? `<div class="tablewrap" style="margin-top:10px"><table><thead><tr><th>Pozycja na niby</th><th>Wersja</th><th class="num">Teraz</th><th class="num">Od wejścia</th><th class="num">SL</th><th>Stan</th></tr></thead><tbody>
      ${live.positions.map(p => `<tr class="click" onclick="location.hash='#/chart/${encodeURIComponent(p.symbol)}'"><td>${esc(p.name)}${earnTag(p.symbol)}</td><td>${p.variant}</td><td class="num">${num(p.price)}</td><td class="num">${pct(p.change_pct)}</td><td class="num">${num(p.stop)}</td><td>${STATUS[p.status]}</td></tr>`).join('')}</tbody></table></div>` : ''}`;
  $view.innerHTML = homeTop(cfd, variants, main.length) + `
    <details class="sect"><summary><h2>Rynek, dziennik i nauka</h2></summary>${await todayStrip(main.length, live)}</details>
    <div data-ai="brief"></div>
    ${liveHtml ? `<details class="sect"><summary><h2>Akcje w trakcie sesji</h2></summary>${liveHtml}</details>` : ''}
    <h2 id="sig">Akcje: sygnały na następną sesję</h2>
    ${main.length ? `<div class="grid">${main.map(card).join('')}</div>` : '<p class="muted">Mistrzowie nie mają dziś sygnałów.</p>'}
    ${other.length ? `<details class="sect" ${isSmall() ? '' : 'open'}><summary><h2>Sygnały pretendentów i eksperymentów (${other.length}) <span class="muted small">tylko na niby</span></h2></summary><div class="grid">${other.map(card).join('')}</div></details>` : ''}
    <details class="sect"><summary><h2>Wszystkie otwarte pozycje akcji na niby</h2></summary>
    ${posRows ? `<div class="tablewrap"><table><thead><tr><th>Spółka</th><th class="hide-sm">Wersje</th><th class="hide-sm">Wejście</th><th class="num">Cena</th><th class="num">Teraz</th><th class="num">Zmiana</th><th class="num">SL</th></tr></thead><tbody>${posRows}</tbody></table></div>` : '<p class="muted">Brak otwartych pozycji.</p>'}</details>`;
}

// --- Wykresy ---------------------------------------------------------------------------------
let chart = null;
function disposeChart() {
  if (chart) { klinecharts.dispose(document.getElementById('kchart')); chart = null; }
  window.removeEventListener('resize', onResize);
}
function onResize() { chart && chart.resize(); }

const SEGNAME = { WIG20: 'WIG20', mWIG40: 'mWIG40', US: 'S&P 500', SP500: 'S&P 500', INDEX: '📈 indeks', IPO: '🆕 debiut', NDX: 'Nasdaq 100', DAX: 'DAX' };
const SEGF = { all: ['Wszystkie', () => true], idx: ['Indeksy', s => s.segment === 'INDEX'], ipo: ['Debiuty', s => s.segment === 'IPO'], ndx: ['Nasdaq 100', s => !!s.ndx], dax: ['DAX', s => s.segment === 'DAX'], wig20: ['WIG20', s => s.segment === 'WIG20'], mwig40: ['mWIG40', s => s.segment === 'mWIG40'],
  us: ['USA (S&P 500)', s => s.segment === 'US' || s.segment === 'SP500'] };
async function viewSymbols() {
  const list = await load('symbols.json');
  const signals = await load('signals.json');
  const hot = new Set(signals.map(s => s.symbol));
  let seg = localStorage.getItem('sym-seg') || 'all';
  if (!SEGF[seg]) seg = 'all';
  const rows = q => list.filter(s => SEGF[seg][1](s) && (!q || (s.name + ' ' + s.ticker).toLowerCase().includes(q)))
    .sort((a, b) => ((b.segment === 'INDEX') - (a.segment === 'INDEX')) || ((b.segment === 'IPO') - (a.segment === 'IPO')) || (hot.has(b.symbol) - hot.has(a.symbol)) || a.name.localeCompare(b.name, 'pl'))
    .map(s => `<tr class="click" onclick="location.hash='#/chart/${encodeURIComponent(s.symbol)}'">
      <td>${hot.has(s.symbol) ? '🟢 ' : ''}<b>${esc(s.ticker)}</b></td><td>${esc(s.name)}</td><td>${esc(SEGNAME[s.segment] || s.segment)}</td>
      <td class="num">${num(s.close)} ${s.segment === 'INDEX' ? 'pkt' : cur(s.market)}</td><td class="num">${pct(s.change_pct, 2)}</td><td class="num">${s.segment === 'INDEX' ? '' : s.signals}</td></tr>`).join('');
  const count = k => list.filter(SEGF[k][1]).length;
  $view.innerHTML = `${window.MARKET.seg('spolki')}<h2>Wykresy <span class="muted small">${list.filter(s => s.segment !== 'INDEX').length} spółek i ${list.filter(s => s.segment === 'INDEX').length} indeksów</span></h2>
    <div class="seg" id="segf">${Object.entries(SEGF).map(([k, [l]]) => `<a href="#/chart" data-k="${k}" class="${k === seg ? 'on' : ''}">${l} <span class="muted small">${count(k)}</span></a>`).join('')}</div>
    <input type="search" id="q" placeholder="Szukaj spółki (np. Orlen, PKO, Nvidia, AAPL)…" autocomplete="off">
    <p class="muted small">🟢 = sygnał na następną sesję. Ostatnia kolumna: liczba sygnałów strategii w ostatnich 3 latach. Spółki z S&P 500 spoza głównej listy mają notowania dzienne (bez świec z bieżącej sesji).</p>
    <div class="tablewrap symlist"><table><thead><tr><th>Symbol</th><th>Spółka</th><th>Indeks</th><th class="num">Kurs</th><th class="num">Dzień</th><th class="num">Sygnały</th></tr></thead><tbody id="rows">${rows('')}</tbody></table></div>`;
  const q = document.getElementById('q');
  const redraw = () => { document.getElementById('rows').innerHTML = rows(q.value.trim().toLowerCase()); applySort(q.closest('#view').querySelector('table')); };
  q.addEventListener('input', redraw);
  document.querySelectorAll('#segf a').forEach(x => x.onclick = ev => { ev.preventDefault(); seg = x.dataset.k; localStorage.setItem('sym-seg', seg);
    document.querySelectorAll('#segf a').forEach(y => y.classList.toggle('on', y === x)); redraw(); });
}

// --- sortowanie tabel: klik w nagłówek kolumny (drugi klik odwraca kolejność) -----------------
function cellValue(td) {
  const s = (td?.dataset.v ?? td?.textContent ?? '').trim();
  const m = s.replace(/\u00a0/g, ' ').match(/^[^\d+\-−–]*([+\-−]?\d[\d ]*(?:,\d+)?)/);
  if (m && /^[^a-ząćęłńóśźż]*$/i.test(s.replace(/zł|\$|%|szt\.?|dni?|R|SL|×/g, ''))) {
    const n = parseFloat(m[1].replace(/ /g, '').replace(',', '.').replace('−', '-'));
    if (!Number.isNaN(n)) {
      const d = s.match(/^(\d{2})\.(\d{2})\.(\d{4})/);
      return d ? +`${d[3]}${d[2]}${d[1]}` : n;
    }
  }
  const d = s.match(/(\d{2})\.(\d{2})\.(\d{4})/);
  if (d) return +`${d[3]}${d[2]}${d[1]}`;
  return s.replace(/^[^\p{L}\d]+/u, '').toLowerCase();
}
function applySort(table) {
  if (!table || table.dataset.sortCol == null) return;
  const col = +table.dataset.sortCol, dir = +table.dataset.sortDir;
  const body = table.tBodies[0]; if (!body) return;
  const rows = [...body.rows];
  rows.sort((r1, r2) => {
    const a = cellValue(r1.cells[col]), b = cellValue(r2.cells[col]);
    if (a === '' || a === '–') return 1; if (b === '' || b === '–') return -1;
    return (typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b), 'pl')) * dir;
  });
  rows.forEach(r => body.appendChild(r));
  table.querySelectorAll('th').forEach((th, i) => th.dataset.sort = i === col ? (dir > 0 ? 'asc' : 'desc') : '');
}
document.addEventListener('click', e => {
  const th = e.target.closest('thead th');
  if (!th) return;
  const table = th.closest('table');
  const col = [...th.parentNode.children].indexOf(th);
  const same = +table.dataset.sortCol === col && table.dataset.sortCol != null;
  table.dataset.sortCol = col;
  table.dataset.sortDir = same ? -table.dataset.sortDir : (th.classList.contains('num') ? -1 : 1);
  applySort(table);
});

// Czytelność przy wielu wskaźnikach: każdy ma swój stały kolor i cienką linię, wskaźniki w osobnych panelach
// (wolumen, RSI, MACD) mają niską stałą wysokość i powiększają wykres zamiast ściskać świece,
// a pod wykresem jest legenda z kolorem i jednym zdaniem, co dany wskaźnik pokazuje.
const IND = {
  ema200: { label: 'EMA 200', color: '#ff9800', pane: 'candle_pane', desc: 'średnia z 200 świec – nad nią trend wzrostowy, pod nią spadkowy',
    create: { name: 'EMA', calcParams: [200], styles: { lines: [{ color: '#ff9800', size: 2 }] } } },
  ma20: { label: 'Średnia 20', color: '#42a5f5', pane: 'candle_pane', desc: 'średnia z 20 świec – krótki trend; cena daleko od niej często wraca',
    create: { name: 'MA', calcParams: [20], styles: { lines: [{ color: '#42a5f5', size: 1 }] } } },
  boll: { label: 'Bollinger', color: '#9e9e9e', pane: 'candle_pane', desc: 'pasmo ±2 odchylenia wokół średniej 20 – szerokie = nerwowo, wąskie = cisza przed ruchem',
    create: { name: 'BOLL', styles: { lines: [{ color: '#9e9e9e', size: 1, style: 'dashed', dashedValue: [3, 3] }, { color: 'rgba(0,0,0,0)', size: 0 }, { color: '#9e9e9e', size: 1, style: 'dashed', dashedValue: [3, 3] }] } } },
  vol: { label: 'Wolumen', color: '#607d8b', h: 70, desc: 'ile akcji przeszło z rąk do rąk – ruch na dużym wolumenie jest bardziej wiarygodny',
    create: { name: 'VOL', calcParams: [] } },
  rsi: { label: 'RSI 14', color: '#ab47bc', h: 80, desc: 'siła ruchu 0–100: powyżej 70 „wykupiony”, poniżej 30 „wyprzedany” (u nas samo w sobie ≈ losowe)',
    create: { name: 'RSI', calcParams: [14], styles: { lines: [{ color: '#ab47bc', size: 1 }] } } },
  macd: { label: 'MACD', color: '#26a69a', h: 90, desc: 'różnica średnich 12 i 26 – przecięcie linii sygnału to zmiana tempa ruchu',
    create: { name: 'MACD' } },
};
const DRAW = { segment: 'Linia trendu', horizontalStraightLine: 'Poziom', rayLine: 'Półprosta', parallelStraightLine: 'Kanał', fibonacciLine: 'Fibonacci', simpleAnnotation: 'Notatka' };
const indState = JSON.parse(localStorage.getItem('ind') || '{"ema200":true,"vol":true}');
const panes = {};

function setIndicator(key, on) {
  const def = IND[key];
  if (on) {
    // createIndicator zwraca id wskaźnika (nie panelu) – usuwamy po id, inaczej przycisk nie wyłącza wskaźnika
    const h = def.h ? Math.round(def.h * (isSmall() ? 0.8 : 1)) : null;
    panes[key] = chart.createIndicator({ ...def.create, ...(def.pane ? { paneId: def.pane } : {}) }, !!def.pane);
    const ind = h && panes[key] ? (chart.getIndicators({ id: panes[key] }) || [])[0] : null;
    if (ind && ind.paneId) chart.setPaneOptions({ id: ind.paneId, height: h, minHeight: 40 });
  } else if (panes[key]) {
    chart.removeIndicator({ id: panes[key] });
    delete panes[key];
  }
  indState[key] = on;
  localStorage.setItem('ind', JSON.stringify(indState));
  fitIndicators();
}
// Wykres rośnie o wysokość paneli wskaźników (świece zachowują swoje miejsce) + legenda pod wykresem.
function fitIndicators() {
  const el = document.getElementById('kchart');
  if (!el || !chart) return;
  if (!el.dataset.base) el.dataset.base = String(el.clientHeight);
  const extra = Object.keys(IND).filter(k => indState[k] && IND[k].h && panes[k]).reduce((s, k) => s + Math.round(IND[k].h * (isSmall() ? 0.8 : 1)), 0);
  el.style.height = `${+el.dataset.base + extra}px`;
  chart.resize();
  const lg = document.getElementById('indlegend');
  if (lg) {
    const on = Object.keys(IND).filter(k => indState[k]);
    lg.innerHTML = on.length ? on.map(k => `<span class="indl" data-ind="${k}" title="Kliknij, żeby ukryć"><i style="background:${IND[k].color}"></i><b>${IND[k].label}</b> – ${IND[k].desc}</span>`).join('')
      + (on.length > 2 ? ' <button class="btn small" id="indclear">Ukryj wszystkie</button>' : '') : '';
  }
}

// Sygnały i transakcje są dzienne. Na innych interwałach znacznik trafia do świecy, w której wypada ten dzień:
// W1 – tydzień z tym dniem; H4…M5 – sygnał na ostatniej świecy dnia (liczony na zamknięciu), kupno na pierwszej świecy dnia wejścia.
const MKT_TZ = { GPW: 'Europe/Warsaw', US: 'America/New_York' };
function markerLocator(f, bars, p) {
  const tz = MKT_TZ[f.market] || 'Europe/Warsaw';
  if (p === 'D1' || p === 'W1') {
    return (date, _which) => { const t = Date.parse(date + 'T00:00:00Z'); let best = null; for (const b of bars) { if (b[0] <= t) best = b; else break; } return best; };
  }
  const byDay = {};
  const fmt = new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' });
  for (const b of bars) { const d = fmt.format(new Date(b[0])); (byDay[d] ||= []).push(b); }
  return (date, which) => { const l = byDay[date]; return l ? (which === 'first' ? l[0] : l[l.length - 1]) : null; };
}
function drawMarkers(f, show, bars = curBars, p = 'D1') {
  chart.removeOverlay({ groupId: 'auto' });
  if (!bars.length) return;
  const at = markerLocator(f, bars, p);
  const placed = [];
  if (show.signals) for (const s of f.signals) {
    const b = at(s.date, 'last'); if (!b) continue;
    const c = STRAT_COLOR[s.strategy];
    placed.push({ s, t: b[0] });
    chart.createOverlay({ name: 'simpleAnnotation', groupId: 'auto', lock: true, extendData: STRAT_LETTER[s.strategy],
      points: [{ timestamp: b[0], value: b[2] }],
      styles: { text: { backgroundColor: c, borderColor: c, color: '#0f1419' }, line: { color: c }, polygon: { color: c } } });
  }
  chartPlaced = placed;
  const entryLabel = {};
  for (const t of f.trades) (entryLabel[t.entry_date] ||= new Set()).add(t.variant);
  const done = new Set();
  if (show.trades) for (const t of f.trades) {
    const eb = at(t.entry_date, 'first');
    if (eb && !done.has(t.entry_date)) chart.createOverlay({ name: 'simpleAnnotation', groupId: 'auto', lock: true, extendData: `kup ${[...entryLabel[t.entry_date]].join(', ')}`,
      points: [{ timestamp: eb[0], value: t.entry_price }],
      styles: { text: { backgroundColor: '#26a69a', borderColor: '#26a69a', color: '#fff' }, line: { color: '#26a69a' }, polygon: { color: '#26a69a' } } });
    done.add(t.entry_date);
    if (t.open) {
      const sb = eb || bars[0];
      chart.createOverlay({ name: 'priceLine', groupId: 'auto', lock: true, points: [{ timestamp: sb[0], value: t.stop }],
        styles: { line: { color: '#ef5350', style: 'dashed' }, text: { color: '#ef5350' } } });
    } else if (t.exit_date) {
      const xb = at(t.exit_date, 'last'); if (!xb) continue;
      const col = t.pnl_pln >= 0 ? '#26a69a' : '#ef5350';
      chart.createOverlay({ name: 'simpleAnnotation', groupId: 'auto', lock: true,
        extendData: `sprzedaż ${t.variant} ${t.pnl_pln >= 0 ? '+' : ''}${Math.round(t.pnl_pln)} zł`,
        points: [{ timestamp: xb[0], value: t.exit_price }],
        styles: { text: { backgroundColor: col, borderColor: col, color: '#fff' }, line: { color: col }, polygon: { color: col } } });
    }
  }
}
let chartPlaced = [];
window.__markerLocator = markerLocator; // do testów

const PERIODS = {
  M5: { type: 'minute', span: 5, ms: 5 * 6e4, src: 'intraday' }, M15: { type: 'minute', span: 15, ms: 15 * 6e4, src: 'intraday' },
  M30: { type: 'minute', span: 30, ms: 30 * 6e4, src: 'intraday30' }, H1: { type: 'hour', span: 1, ms: 36e5, src: 'intraday30' },
  H4: { type: 'hour', span: 4, ms: 4 * 36e5, src: 'intraday30' }, D1: { type: 'day', span: 1 }, W1: { type: 'week', span: 1 },
};
const RANGES = { '1d': { label: '1 dzień', ms: 864e5 }, '5d': { label: '5 dni', ms: 5 * 864e5 }, '1m': { label: '1 mies.', ms: 31 * 864e5 },
  '3m': { label: '3 mies.', ms: 92 * 864e5 }, '1y': { label: '1 rok', ms: 366 * 864e5 }, all: { label: 'Wszystko', ms: Infinity } };
const timePL = iso => new Date(iso).toLocaleString('pl-PL', { timeZone: 'Europe/Warsaw', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });

function aggregate(bars, keyOf) {
  const out = [];
  for (const b of bars) {
    const k = keyOf(b[0]);
    const last = out[out.length - 1];
    if (last && last[0] === k) { last[2] = Math.max(last[2], b[2]); last[3] = Math.min(last[3], b[3]); last[4] = b[4]; last[5] += b[5] || 0; }
    else out.push([k, b[1], b[2], b[3], b[4], b[5] || 0]);
  }
  return out;
}
function intradaySource(f, p) {
  const def = PERIODS[p];
  if (def.src === 'intraday30') return f.intraday30 && f.intraday30.length ? f.intraday30 : f.intraday;
  return f.intraday;
}
function periodAvailable(f, p) {
  if (p === 'D1' || p === 'W1') return true;
  const src = intradaySource(f, p);
  return !!(src && src.length);
}
function barsFor(f, p) {
  let daily = f.bars;
  if (f.live && f.live.new_session) {
    const t = Date.parse(f.live.session + 'T00:00:00Z');
    daily = [...daily, [t, f.live.open, f.live.high, f.live.low, f.live.price, f.live.volume]];
  }
  if (p === 'D1') return daily;
  if (p === 'W1') return aggregate(daily, t => t - ((new Date(t).getUTCDay() + 6) % 7) * 864e5);
  const src = intradaySource(f, p) || [];
  const ms = PERIODS[p].ms;
  const srcMs = src.length > 1 ? src[1][0] - src[0][0] : ms;
  return ms <= srcMs ? src : aggregate(src, t => Math.floor(t / ms) * ms);
}
let curBars = [], curPeriod = 'D1';
function applyRange(key) {
  if (!chart || !curBars.length) return;
  const r = RANGES[key];
  const lastT = curBars[curBars.length - 1][0];
  const n = curBars.filter(b => b[0] > lastT - r.ms).length;
  const w = document.getElementById('kchart').clientWidth - 70;
  chart.setBarSpace(Math.max(1, Math.min(40, w / Math.max(n, 5))));
  chart.scrollToRealTime();
}
let chartMeta = null, chartSignals = [];
const isSmall = () => window.matchMedia('(max-width: 700px)').matches;
function focusSignal(key, fromChart = true) {
  const el = document.querySelector(`.sig[data-key="${key}"]`);
  document.querySelectorAll('.sig.hit').forEach(x => x.classList.remove('hit'));
  if (el) el.classList.add('hit');
  const s = chartSignals.find(x => `${x.t}-${x.strategy}` === key);
  const box = document.getElementById('sigbox');
  if (!s || !box) return;
  const st = chartMeta?.strategies?.[s.strategy];
  box.innerHTML = `<div class="row spread"><h3><span class="dot" style="background:${STRAT_COLOR[s.strategy]}"></span>${STRAT_LETTER[s.strategy]} · ${esc(st?.name || s.strategy)}</h3>
      <button id="sigclose" aria-label="Zamknij">✕</button></div>
    <p class="small muted">Sygnał z ${dmyy(s.date)} przy kursie ${num(s.price)} · wersje ${s.variants.join(', ')}</p>
    <p class="why">💡 <b>Dlaczego tutaj:</b> ${esc(s.why)}</p>
    <details><summary class="small"><b>Na czym polega ta strategia</b></summary>${howList(st)}</details>
    <div class="row" style="margin-top:8px"><button data-ask="sig|${esc(location.hash.split('/')[2])}|${key}">💬 Zapytaj</button><a class="btn" href="#/variants">Wszystkie strategie</a>${el ? '<button id="siglist">Na liście sygnałów ↓</button>' : ''}</div>`;
  box.hidden = false;
  box.querySelector('#sigclose').onclick = () => { box.hidden = true; };
  const lb = box.querySelector('#siglist'); if (lb) lb.onclick = () => el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  if (fromChart) box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}
async function mountChart(f, p, show) {
  disposeChart();
  chart = klinecharts.init('kchart', { timezone: 'Europe/Warsaw' });
  chart.setStyles('dark');
  chart.setStyles({ grid: { horizontal: { color: '#1e262f' }, vertical: { color: '#1e262f' } },
    candle: { bar: { upColor: '#26a69a', downColor: '#ef5350', upBorderColor: '#26a69a', downBorderColor: '#ef5350', upWickColor: '#26a69a', downWickColor: '#ef5350' } } });
  window.appChart = chart; // do testów
  // wartości świecy i wskaźników tylko po najechaniu/dotknięciu – na stałe zasłaniały świece (legenda jest pod wykresem)
  chart.setStyles({ candle: { tooltip: { showRule: 'follow_cross' } }, indicator: { tooltip: { showRule: 'follow_cross' } } });
  curBars = barsFor(f, p);
  curPeriod = p;
  const kbars = curBars.map(b => ({ timestamp: b[0], open: b[1], high: b[2], low: b[3], close: b[4], volume: b[5] }));
  chart.setSymbol({ ticker: f.ticker, pricePrecision: 2, volumePrecision: 0 });
  chart.setPeriod({ type: PERIODS[p].type, span: PERIODS[p].span });
  await new Promise(resolve => chart.setDataLoader({
    getBars: ({ type, callback }) => { callback(type === 'init' ? kbars : [], false); resolve(); },
  }));
  for (const k of Object.keys(panes)) delete panes[k];
  const kc = document.getElementById('kchart');
  if (kc) { kc.style.height = ''; delete kc.dataset.base; }
  for (const k of Object.keys(IND)) if (indState[k]) setIndicator(k, true);
  fitIndicators();
  const lg = document.getElementById('indlegend');
  if (lg) lg.onclick = e => {
    if (e.target.id === 'indclear') { for (const k of Object.keys(IND)) if (indState[k]) setIndicator(k, false); }
    else { const it = e.target.closest('.indl'); if (it) setIndicator(it.dataset.ind, false); }
    document.querySelectorAll('#indbar button[data-ind]').forEach(b => b.classList.toggle('on', !!indState[b.dataset.ind]));
  };
  if (f.signals) drawMarkers(f, show, curBars, p);
  // klik w kolumnę świecy z sygnałem (w znacznik A/B/C nad nią albo w samą świecę) → opis sygnału pod wykresem
  const kel = document.getElementById('kchart');
  chartSignals = f.signals;
  kel.onpointerdown = kel.onpointerup = null;
  if (f.signals && f.signals.length) {
    // dotknięcie / klik (bez przesuwania) w kolumnę świecy z sygnałem → okienko z wyjaśnieniem pod wykresem
    let down = null;
    kel.onpointerdown = e => { down = { x: e.clientX, y: e.clientY, t: Date.now() }; };
    kel.onpointerup = e => {
      if (!down || !chart || !show.signals || window.MARKET.isPicking()) return;
      const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y), dt = Date.now() - down.t;
      down = null;
      if (moved > 16 || dt > 900) return;
      // trafienie palcem bywa niedokładne: bierzemy najbliższy sygnał w promieniu ~28 px (w poziomie)
      const r = kel.getBoundingClientRect(), x = e.clientX - r.left;
      let best = null, bestD = e.pointerType === 'mouse' ? 14 : 28;
      for (const { s, t: st } of chartPlaced) {
        const px = chart.convertToPixel([{ timestamp: st, value: 0 }], { paneId: 'candle_pane' });
        const sx = (Array.isArray(px) ? px[0] : px)?.x;
        if (sx == null) continue;
        const d = Math.abs(sx - x);
        if (d < bestD) { bestD = d; best = s; }
      }
      if (best) focusSignal(`${best.t}-${best.strategy}`);
    };
  }
  window.addEventListener('resize', onResize);
  window.MARKET.lines();
  applyRange(p === 'D1' ? '3m' : p === 'W1' ? 'all' : (p === 'M5' || p === 'M15') ? '1d' : '1m');
}

async function viewChart(sym) {
  const [f, meta] = await Promise.all([load(`symbols/${sym}.json`), load('meta.json'), loadEarn()]);
  const earn = earnInfo(sym);
  chartMeta = meta;
  const show = JSON.parse(localStorage.getItem('marks') || '{"signals":true,"trades":true}');
  const sigs = [...f.signals].reverse();
  const trades = f.trades;
  $view.innerHTML = `
    <div class="row spread"><h2>${esc(f.name)} <span class="muted">${esc(f.ticker)} · ${esc(f.segment)}</span></h2>
      <a class="btn" href="#/chart">← wszystkie spółki</a></div>
    ${earn ? (earnBox(sym) || `<p class="small muted">📅 Najbliższe wyniki kwartalne: ${earn.when}${earn.eu ? ' (termin przybliżony)' : ''}</p>`) : ''}
    <div class="toolbar scroll" id="perbar">${Object.keys(PERIODS).map(p => `<button data-per="${p}" ${periodAvailable(f, p) ? '' : 'disabled title="Brak danych z sesji dla tej spółki"'}>${p}</button>`).join('')}
      <span class="sep"></span><button id="indtoggle">Wskaźniki ▾</button><button id="alBtn">🔔 Alert</button></div>
    <div class="toolbar" id="indbar" ${isSmall() ? 'hidden' : ''}>${Object.entries(IND).map(([k, d]) => `<button data-ind="${k}" class="${indState[k] ? 'on' : ''}">${d.label}</button>`).join('')}
      <span class="sep"></span>
      <button data-mark="signals" class="${show.signals ? 'on' : ''}">Sygnały strategii</button>
      <button data-mark="trades" class="${show.trades ? 'on' : ''}">Transakcje na niby</button></div>
    <div id="kchart" class="chartbox"></div>
    <div id="indlegend" class="indlegend small"></div>
    <div id="alBox" class="card sigbox" hidden></div>
    <div id="sigbox" class="card sigbox" hidden></div>
    ${f.live ? `<p class="small muted">Teraz: <b>${num(f.live.price)} ${f.currency}</b> ${pct(f.live.change_pct, 2)} · ${timePL(f.live.time)}${f.live.delay_min ? ` (opóźnienie ok. ${f.live.delay_min} min)` : ''}</p>` : ''}
    <p class="small muted">Dotknij znacznika A/B/C (albo świecy pod nim), żeby zobaczyć, dlaczego strategia dała sygnał.</p>
    <details class="drawbox" ${isSmall() ? '' : 'open'}><summary class="small muted">✏️ Rysowanie na wykresie</summary>
      <div class="toolbar">${Object.entries(DRAW).map(([k, l]) => `<button data-draw="${k}">${l}</button>`).join('')}
      <button data-draw="clear">Usuń rysunki</button></div></details>
    <div class="legend">${Object.entries(STRAT_LETTER).map(([k, l]) => `<span><span class="dot" style="background:${STRAT_COLOR[k]}"></span>${l} – ${{ A: 'odbicie', B: 'wybicie', C: 'powrót nad średnią 20' }[l]}</span>`).join('')}
      <span>Czerwona przerywana linia = stop loss otwartej pozycji</span></div>
    ${trades.length ? `<h2>Transakcje na niby <span class="muted small">(dotknij, żeby zapytać)</span></h2><div class="tablewrap"><table><thead><tr><th>Wersja</th><th>Wejście</th><th class="num">Cena</th><th>Wyjście</th><th class="num">Cena</th><th class="num">Wynik</th><th>Powód</th></tr></thead><tbody>
      ${trades.map(t => `<tr class="click" data-ask="stock|${esc(encodeURIComponent(sym))}|${t.variant}|${t.entry_date}"><td>${t.variant}</td><td>${dmyy(t.entry_date)}</td><td class="num">${num(t.entry_price)}</td>
        <td>${t.open ? '<i>otwarta</i>' : dmyy(t.exit_date)}</td><td class="num">${t.open ? num(t.last_close) : num(t.exit_price)}</td>
        <td class="num">${t.open ? pct(t.change_pct) : `${pct((t.exit_price / t.entry_price - 1) * 100)} (${num(t.pnl_pln)} zł)`}</td>
        <td>${t.open ? `SL ${num(t.stop)}` : (REASON[t.reason] || esc(t.reason))}</td></tr>`).join('')}</tbody></table></div>` : ''}
    <h2>Dlaczego strategia dała sygnał <span class="muted small">(ostatnie 3 lata; kliknij znacznik A/B/C na wykresie, by przejść do opisu, albo opis, by przewinąć wykres)</span></h2>
    <div class="siglist">${sigs.length ? sigs.map(s => `<div class="sig" data-t="${s.t}" data-key="${s.t}-${s.strategy}">
      <div class="row spread"><b><span class="dot" style="background:${STRAT_COLOR[s.strategy]}"></span>${dmyy(s.date)} · ${STRAT_LETTER[s.strategy]} (${s.variants.join(', ')})</b><span>${num(s.price)} ${f.currency}</span></div>
      <div class="small">${esc(s.why)}</div></div>`).join('') : '<p class="muted">Brak sygnałów w tym okresie.</p>'}</div>`;

  let per = localStorage.getItem('per') || 'D1';
  if (!periodAvailable(f, per)) per = 'D1';
  const markPeriod = () => document.querySelectorAll('[data-per]').forEach(b => b.classList.toggle('on', b.dataset.per === per));
  await mountChart(f, per, show);
  markPeriod();
  window.MARKET.chartAlerts(f);
  document.getElementById('perbar').addEventListener('click', async e => {
    const b = e.target.closest('button'); if (!b || b.disabled) return;
    if (b.dataset.per) { per = b.dataset.per; localStorage.setItem('per', per); await mountChart(f, per, show); markPeriod(); }
  });
  window.addEventListener('resize', onResize);

  document.getElementById('indtoggle').addEventListener('click', () => {
    const bar = document.getElementById('indbar'); bar.hidden = !bar.hidden;
  });
  document.getElementById('indbar').addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.ind) { const on = !indState[b.dataset.ind]; setIndicator(b.dataset.ind, on); b.classList.toggle('on', on); }
    if (b.dataset.mark) { show[b.dataset.mark] = !show[b.dataset.mark]; b.classList.toggle('on', show[b.dataset.mark]);
      localStorage.setItem('marks', JSON.stringify(show)); drawMarkers(f, show, curBars, curPeriod); }
  });
  $view.querySelectorAll('[data-draw]').forEach(b => b.addEventListener('click', () => {
    if (b.dataset.draw === 'clear') chart.removeOverlay({ groupId: 'draw' });
    else chart.createOverlay({ name: b.dataset.draw, groupId: 'draw', ...(b.dataset.draw === 'simpleAnnotation' ? { extendData: prompt('Tekst notatki:') || 'notatka' } : {}) });
  }));
  $view.querySelectorAll('.sig').forEach(el => el.addEventListener('click', async () => {
    if (per !== 'D1') { per = 'D1'; localStorage.setItem('per', per); await mountChart(f, per, show); markPeriod(); }
    focusSignal(el.dataset.key, false);
    chart.scrollToTimestamp(Number(el.dataset.t), 300);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }));
}

// --- Strategie -------------------------------------------------------------------------------
const howList = s => s && s.how && s.how.length ? `<ul class="howlist">${s.how.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : '';
const CHANGE_WORDS = { trail_atr: 'odległość stopu kroczącego (× ATR)', stop_atr: 'początkowy stop (× ATR)', vix_mode: 'filtr nerwowości rynku (VIX)',
  vix_level: 'próg VIX', meta_filter: 'model jakości sygnałów', include_mwig40: 'spółki z mWIG40', include_sp500: 'spółki z S&P 500',
  market_filter: 'filtr rynku', markets: 'rynki', ma_len: 'długość średniej', z_entry: 'próg spadku względem rynku', max_days: 'maks. liczba sesji' };
const VARIANT_NOTE = {
  meta_filter: 'Model jakości (prosta regresja uczona na wcześniejszych sygnałach) ocenia każdy sygnał i bierze tylko lepszą połowę.',
  vix_mode: 'Filtr VIX: wejścia tylko przy określonym poziomie nerwowości rynku amerykańskiego (indeks VIX).',
  include_mwig40: 'Większa baza: oprócz WIG20 także średnie spółki z mWIG40 (wyższy koszt transakcji).',
  include_sp500: 'Większa baza: także cały S&P 500 (rachunek w USD).',
  trail_atr: 'Inna odległość stopu kroczącego – luźniejszy stop daje pozycji więcej miejsca na wahania.',
};
function variantDiff(v) {
  if (!v.changes || v.changes === '-') return 'To podstawowa wersja strategii (pierwszy mistrz).';
  const keys = Object.keys(VARIANT_NOTE).filter(k => v.changes.includes(k));
  const words = v.changes.replace(/[a-z_0-9]+(?=:)/g, k => CHANGE_WORDS[k] || k)
    .replace(/\bTrue\b/g, 'tak').replace(/\bFalse\b/g, 'nie').replace(/\boff\b/g, 'wyłączony')
    .replace(/stress_only/g, 'tylko nerwowy rynek').replace(/calm_only/g, 'tylko spokojny rynek');
  return `Różnica względem mistrza: ${esc(words)}.` + (keys.length ? ' ' + keys.map(k => esc(VARIANT_NOTE[k])).join(' ') : '');
}

function shortDiff(v) {
  if (!v.changes || v.changes === '-') return v.origin || 'wersja podstawowa';
  return v.changes.replace(/[a-z_0-9]+(?=:)/g, k => CHANGE_WORDS[k] || k)
    .replace(/\bTrue\b/g, 'tak').replace(/\bFalse\b/g, 'nie').replace(/\boff\b/g, 'wyłączony')
    .replace(/stress_only/g, 'tylko nerwowy rynek').replace(/calm_only/g, 'tylko spokojny rynek');
}
const SEG = cur => `<div class="seg"><a href="#/variants" class="${cur === 'akcje' ? 'on' : ''}">📊 Akcje A/B/C</a><a href="#/variants/cfd" class="${cur === 'cfd' ? 'on' : ''}">⚡ CFD</a><a href="#/variants/dziennik" class="${cur === 'dziennik' ? 'on' : ''}">📒 Mój dziennik</a></div>`;

async function viewVariants(sub) {
  if (sub === 'cfd') return viewCfdStrategies();
  if (sub === 'dziennik') return viewJournal();
  const [variants, meta] = await Promise.all([load('variants.json'), load('meta.json'), loadFeatured()]);
  const ranked = [...variants.filter(v => v.role !== 'retired')].sort((a, b) => stRank(a.id) - stRank(b.id) || (b.final_equity ?? 0) - (a.final_equity ?? 0));
  const vRow = v => `<tr class="click${isFail(v.id) ? ' weak' : ''}" onclick="location.hash='#/variant/${v.id}'">
      <td><b>${v.id}</b> <span class="show-sm">${v.role === 'champion' ? '👑' : v.role === 'challenger' ? '🥊' : ''}${v.experimental ? '🧪' : ''}</span> ${stBadge(v.id)}</td><td class="hide-sm">${badge(v)}</td><td class="hide-sm">${esc(v.strategy_name)}</td>
      <td class="num">${num(v.final_equity, 0)} zł</td><td class="num">${pct((v.final_equity / 1000 - 1) * 100)}</td>
      <td class="num hide-sm">${v.trades.length}</td><td>${spark(v.equity, isSmall() ? 70 : 120)}</td></tr>`;
  const vHead = '<thead><tr><th>Wersja</th><th class="hide-sm">Rola</th><th class="hide-sm">Strategia</th><th class="num">Kapitał</th><th class="num">Wynik</th><th class="num hide-sm">Zamknięte tr.</th><th>Przebieg</th></tr></thead>';
  const vBad = ranked.filter(v => isFail(v.id));
  const groups = {};
  for (const v of variants) (groups[v.strategy] ||= []).push(v);
  const order = { champion: 0, challenger: 1, retired: 2 };
  $view.innerHTML = SEG('akcje') + `
    <p class="small muted">Trzy strategie na akcjach (GPW i USA), każda wersja ma wirtualne 1000 zł. Nowa wersja (🥊 pretendent) zostaje mistrzem (👑) dopiero, gdy wygra na transakcjach na niby.</p>
    <h2>Ranking wersji <span class="muted small">(start 1000 zł)</span></h2>
    <div class="tablewrap"><table>${vHead}<tbody>${ranked.filter(v => !isFail(v.id)).map(vRow).join('')}</tbody></table></div>
    ${vBad.length ? `<details class="weakgrp"><summary>Nie przeszły testu (${vBad.length}) <span class="muted small">– dalej grają na niby</span></summary>
      <div class="tablewrap"><table>${vHead}<tbody>${vBad.map(vRow).join('')}</tbody></table></div></details>` : ''}
    <p class="small muted">Znaczki: ✓ przeszła test odporności na 8 latach, ⏳ jeszcze bez długiego testu, ✗ nie przeszła. Dotknij znaczka, żeby zobaczyć dlaczego.</p>` +
    Object.entries(groups).map(([st, vs]) => `
    <h2><span class="dot" style="background:${STRAT_COLOR[st]}"></span>${esc(meta.strategies[st]?.name || st)}</h2>
    <details class="card how"><summary><b>Na czym polega?</b> <span class="muted small">${esc(meta.strategies[st]?.description || '')}</span></summary>
      ${howList(meta.strategies[st])}</details>
    <div class="grid">${vs.sort((a, b) => order[a.role] - order[b.role]).map(v => `
      <a class="card ${v.experimental ? 'exp' : ''}${isFail(v.id) ? ' weak' : ''}" href="#/variant/${v.id}" style="color:inherit">
        <div class="row spread"><h3>${v.id}</h3>${badge(v)}</div>
        <div>${stBadge(v.id)}</div>
        <div class="row spread"><span>${num(v.final_equity, 0)} zł ${pct((v.final_equity / 1000 - 1) * 100)}</span>${spark(v.equity)}</div>
        <p class="small muted">${esc(shortDiff(v))}</p></a>`).join('')}</div>`).join('') +
    `<h2>Zasady ryzyka</h2><p class="small">Kapitał ${num(meta.risk.start_capital_pln, 0)} zł na wersję · ryzyko ${num(meta.risk.risk_per_trade * 100, 0)}% na transakcję · max ${meta.risk.max_positions} pozycje · pozycja max ${num(meta.risk.max_position_pct * 100, 0)}% kapitału.</p>
    <p><a class="btn" href="#/history">📜 Dziennik zmian</a></p>`;
}

const lastEq = s => (s.equity && s.equity.length ? s.equity[s.equity.length - 1][1] : 1000);
async function viewCfdStrategies() {
  const c = await load('cfd.json');
  await loadFeatured();
  const all = c.markets.flatMap(m => m.strategies.map(s => ({ m, s, eq: lastEq(s) })));
  // sprawdzone na latach danych na górze, Momentum na dole (słabsze od losowego kierunku, 23.12.2026)
  const rank = x => stRank(x.s.id, x.m.id);
  const row = ({ m, s, eq }) => `<tr class="click${isFail(s.id, m.id) ? ' weak' : ''}" onclick="location.hash='#/cfdstrat/${m.id}/${s.id}'">
      <td><span class="dot" style="background:${CFD_COLOR[s.id]}"></span><b>${esc(s.short)}</b> <span class="muted">${esc(m.xtb)}</span> ${stBadge(s.id, m.id)}</td>
      <td class="num">${num(eq, 0)} zł</td><td class="num">${pct((eq / 1000 - 1) * 100)}</td><td class="num hide-sm">${(s.test.n || 0) + (s.live.n || 0)}</td>
      <td class="num hide-sm">${s.test.n ? rr(s.test.avg_r) : '–'}</td><td>${spark((s.equity || []).map((p, i) => [i, p[1]]), isSmall() ? 70 : 120)}</td></tr>`;
  const sorted = [...all].sort((a, b) => rank(a) - rank(b) || isFeatCfd(b.s.id, b.m.id) - isFeatCfd(a.s.id, a.m.id) || (a.s.id === 'mom') - (b.s.id === 'mom') || b.eq - a.eq);
  const good = sorted.filter(x => !isFail(x.s.id, x.m.id)), bad = sorted.filter(x => isFail(x.s.id, x.m.id));
  const thead = '<thead><tr><th>Strategia</th><th class="num">Kapitał</th><th class="num">Wynik</th><th class="num hide-sm">Zagrania</th><th class="num hide-sm">Średnio</th><th>Przebieg</th></tr></thead>';
  const groups = c.markets[0].strategies.map(s0 => `
    <h2><span class="dot" style="background:${CFD_COLOR[s0.id]}"></span>${esc(s0.name)}</h2>
    <details class="card how"><summary><b>Na czym polega?</b> <span class="muted small">${esc(s0.source)}</span></summary>
      <p class="small">${esc(s0.rule)}</p><p class="small muted">Godziny dla ${esc(c.markets[0].name)}; na innych rynkach te same reguły liczone od ich otwarcia.</p>
      <p class="src"><a href="${esc(s0.url)}" target="_blank" rel="noopener">Źródło</a></p></details>
    <div class="grid">${c.markets.filter(m => m.strategies.some(x => x.id === s0.id)).map(m => { const s = m.strategies.find(x => x.id === s0.id); const eq = lastEq(s); return `
      <a class="card${isFail(s.id, m.id) ? ' weak' : ''}" href="#/cfdstrat/${m.id}/${s.id}" style="color:inherit">
        <div class="row spread"><h3>${esc(m.xtb)} <span class="muted small">${esc(m.name)}</span></h3>${s.live.n ? '<span class="badge challenger">na niby</span>' : '<span class="badge">test</span>'}</div>
        <div>${stBadge(s.id, m.id)}</div>
        <div class="row spread"><span>${num(eq, 0)} zł ${pct((eq / 1000 - 1) * 100)}</span>${spark((s.equity || []).map((p, i) => [i, p[1]]))}</div>
        <p class="small muted">${s.test.n ? `${s.test.n} zagrań · średnio ${rr(s.test.avg_r)}${s.test.base_avg_r != null ? ` · losowo ${rr(s.test.base_avg_r)}` : ''}` : 'jeszcze bez zagrań'}</p></a>`; }).join('')}</div>`).join('');
  $view.innerHTML = SEG('cfd') + `
    <p class="small muted">Strategie z badań nad sesją giełdową (i ich odmiany), grane na niby na trzech indeksach (Nasdaq 100, Dow Jones, S&P 500) po kosztach XTB. Każda para strategia–rynek ma ${num(1000, 0)} zł i ryzyko 1% na zagranie. Zagrania na wykresie: zakładka <a href="#/cfd">Na żywo</a>.</p>
    <h2>Ranking <span class="muted small">(start 1000 zł, test na ostatnich ~60 sesjach + na niby)</span></h2>
    <div class="tablewrap"><table>${thead}<tbody>${good.map(row).join('')}</tbody></table></div>
    ${bad.length ? `<details class="weakgrp"><summary>Nie przeszły testu (${bad.length}) <span class="muted small">– dalej grają na niby, do porównania</span></summary>
      <div class="tablewrap"><table>${thead}<tbody>${bad.map(row).join('')}</tbody></table></div></details>` : ''}
    <p class="small muted">Znaczki: ✓ przeszła długi test odporności, ⏳ jeszcze bez pewnego wyniku, ✗ nie przeszła. Dotknij znaczka, żeby zobaczyć dlaczego.</p>
    ${groups}
    <p class="small muted" style="margin-top:12px">60 sesji to za mało, żeby ocenić strategię. Prawdziwy sprawdzian to wynik na niby po kilku miesiącach.</p>`;
}

// dziennik zmian (raporty dzienne i tygodniowe usunięte z apki – decyzja właściciela 23.12.2026; zostają w repo)
async function viewHistory() {
  const h = await load('history.json');
  $view.innerHTML = `<h1>📜 Dziennik zmian</h1>` + h.changelog.map(e => `<div class="log"><div class="d">${dmyy(e.date)}</div>${md(e.text)}</div>`).join('');
}

async function viewCfdStrat(mid, sid) {
  const c = await load('cfd.json');
  const m = c.markets.find(x => x.id === mid), s = m && m.strategies.find(x => x.id === sid);
  if (!s) { $view.innerHTML = '<p>Nie ma takiej strategii.</p>'; return; }
  const eq = lastEq(s);
  const stat = (st, label) => !st.n ? `<dt>${label}</dt><dd class="muted">brak zagrań</dd>` :
    `<dt>${label}</dt><dd>${st.n} zagrań · trafione ${num(st.hit_pct, 0)}% · średnio ${rr(st.avg_r)}${st.base_avg_r != null ? ` (losowo ${rr(st.base_avg_r)})` : ''} · ${zl(st.pnl)}${st.t != null ? ` · t = ${num(st.t, 2)}` : ''}</dd>`;
  $view.innerHTML = `
    <div class="row spread"><h2>${esc(s.name)} · ${esc(m.xtb)}</h2><a class="btn" href="#/variants/cfd">← strategie CFD</a></div>
    <div class="row"><span class="dot" style="background:${CFD_COLOR[s.id]}"></span><span class="muted small">${esc(m.name)} · sesja ${m.hours[0]}–${m.hours[1]}${m.live_start ? ` · na niby od ${dmyy(m.live_start)}` : ''}</span></div>
    <div class="card how" style="margin-top:12px"><h3>Na czym polega</h3><p>${esc(s.rule)}</p>
      <p class="src">Źródło: <a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.source)}</a></p></div>
    <div data-ai="review" data-id="${s.id}"></div>
    <div class="card" style="margin-top:12px">
      <div class="row spread"><b>Kapitał: ${num(eq, 2)} zł ${pct((eq / 1000 - 1) * 100)}</b><span class="small muted">start 1000 zł</span></div>
      ${equityChart(s.equity)}
      <dl class="kv">${stat(s.test, 'Test wstępny')}${stat(s.live, 'Na niby')}</dl></div>
    <h2>Zagrania <span class="muted small">(ostatnie ${s.recent.length}; dotknij, żeby zobaczyć wykres sesji)</span></h2>
    ${s.recent.length ? `<div class="tablewrap"><table><thead><tr><th>Dzień</th><th>Kierunek</th><th>Wejście</th><th>Wyjście</th><th class="num">R</th><th class="num">Wynik</th><th>Powód</th></tr></thead><tbody>
      ${s.recent.map((x, i) => `<tr class="click" data-tr="${i}"><td>${dmyy(x.date)}</td><td>${x.dir > 0 ? '⬆ long' : '⬇ short'}</td><td>${x.entry_time} · ${num(x.entry, 1)}</td><td>${x.exit_time} · ${num(x.exit, 1)}</td>
        <td class="num">${rr(x.r)}</td><td class="num">${zl(x.pnl)}</td><td>${esc(x.reason)}</td></tr>`).join('')}</tbody></table></div>` : '<p class="muted">Jeszcze bez zagrań.</p>'}
    <p style="margin-top:12px"><a class="btn" href="#/cfd/${m.id}">Zobacz dzisiejszą sesję ${esc(m.xtb)} →</a></p>`;
  // wykres sesji pod klikniętym zagraniem: świece z treningu (ostatnie ~60 sesji) i archiwum „Na żywo”
  let days = null;
  const dayData = async () => {
    if (days) return days;
    days = {};
    const [rep, arch] = await Promise.all([load(`replay/${m.id}.json`).catch(() => null), load(`sessions/${m.id}.json`).catch(() => null)]);
    for (const d of rep?.sessions || []) days[d.date] = { bars: d.bars, trades: d.bots };
    for (const d of arch || []) days[d.date] = { bars: d.bars, trades: d.trades };
    return days;
  };
  document.querySelectorAll('tr[data-tr]').forEach(tr => tr.onclick = async () => {
    const was = tr.classList.contains('on');
    disposeChart();
    document.querySelectorAll('tr.trdet').forEach(x => x.remove());
    document.querySelectorAll('tr[data-tr].on').forEach(x => x.classList.remove('on'));
    if (was) return;
    const x = s.recent[+tr.dataset.tr];
    tr.classList.add('on');
    const det = document.createElement('tr');
    det.className = 'trdet';
    det.innerHTML = `<td colspan="7"><div id="kchart" class="chartbox trchart"></div><div class="row" style="margin-top:6px">
      <span class="small muted" id="trinfo"></span><button data-ask="cfd|${m.id}|${x.date}|${s.id}|${x.entry_time}">💬 Zapytaj o to zagranie</button></div></td>`;
    tr.after(det);
    // panel ma szerokość widocznej części tabeli i stoi w miejscu przy przewijaniu jej w bok (telefon)
    const wrap = tr.closest('.tablewrap'), cell = det.firstElementChild;
    for (const el of cell.children) { el.style.width = (wrap ? wrap.clientWidth - 2 : 340) + 'px'; el.style.position = 'sticky'; el.style.left = '0'; }
    const d = (await dayData())[x.date];
    if (!d) { document.getElementById('kchart').outerHTML = '<p class="small muted">Wykresu tej sesji nie ma już w danych (trzymamy ostatnie ~60 sesji). Dzisiejsza sesja jest w zakładce Na żywo.</p>'; return; }
    await mountTradeChart(d, x, s.id);
    document.getElementById('trinfo').innerHTML = `${x.dir > 0 ? '⬆ long' : '⬇ short'} ${x.entry_time} → ${x.exit_time} · ${rr(x.r)} · ${esc(x.reason)}`;
    det.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  });
}

async function mountTradeChart(d, x, sid) {
  chart = klinecharts.init('kchart', { timezone: 'Europe/Warsaw' });
  window.appChart = chart;
  chart.setStyles('dark');
  chart.setStyles({ grid: { horizontal: { color: '#1e262f' }, vertical: { color: '#1e262f' } },
    candle: { priceMark: { last: { show: false } }, tooltip: { showRule: 'follow_cross' },
      bar: { upColor: '#26a69a', downColor: '#ef5350', upBorderColor: '#26a69a', downBorderColor: '#ef5350', upWickColor: '#26a69a', downWickColor: '#ef5350' } } });
  const kb = d.bars.map(b => ({ timestamp: b[0], open: b[1], high: b[2], low: b[3], close: b[4], volume: b[5] || 0 }));
  chart.setSymbol({ ticker: 'sesja', pricePrecision: 1, volumePrecision: 0 });
  chart.setPeriod({ type: 'minute', span: 5 });
  await new Promise(resolve => chart.setDataLoader({ getBars: ({ type, callback }) => { callback(type === 'init' ? kb : [], false); resolve(); } }));
  const w = document.getElementById('kchart').clientWidth || 360;
  chart.setOffsetRightDistance(8);
  chart.setBarSpace(Math.max(1, (w - 85) / (kb.length + 1)));   // cała sesja na szerokość wykresu
  chart.scrollToRealTime();
  // to zagranie: dokładnie to z listy, jeśli jest w danych tej sesji
  const t = (d.trades || []).find(z => z.strategy === sid && (z.entry_t === x.entry_t || hm(z.entry_t) === x.entry_time)) || null;
  if (!t) return;
  const col = CFD_COLOR[sid] || '#4c9aff';
  const line = (v, c, dash) => v != null && chart.createOverlay({ name: 'segment', lock: true, styles: { line: { color: c, size: dash ? 1 : 2, style: dash ? 'dashed' : 'solid', dashedValue: [6, 4] } },
    points: [{ timestamp: t.entry_t, value: v }, { timestamp: t.exit_t, value: dash ? v : t.exit }] });
  line(t.stop, '#ef5350', true);
  line(t.target, '#26a69a', true);
  line(t.entry, col, false);
  chart.createOverlay({ name: 'simpleAnnotation', lock: true, extendData: `${t.dir > 0 ? '⬆' : '⬇'} wejście`, points: [{ timestamp: t.entry_t, value: t.entry }] });
  chart.createOverlay({ name: 'simpleAnnotation', lock: true, extendData: `wyjście ${t.r > 0 ? '+' : ''}${num(t.r, 2)} R`, points: [{ timestamp: t.exit_t, value: t.exit }] });
}

async function viewVariant(id) {
  const [variants, meta] = await Promise.all([load('variants.json'), load('meta.json'), loadEarn()]);
  const v = variants.find(x => x.id === id);
  if (!v) { $view.innerHTML = '<p>Nie ma takiej wersji.</p>'; return; }
  const st = v.stats || {};
  const params = Object.entries(v.params).map(([k, x]) => `<dt>${esc(k)}</dt><dd>${esc(Array.isArray(x) ? x.join(', ') : x)}</dd>`).join('');
  const bt = v.backtest ? `<p class="small">Historia ${v.backtest.years} lat: ${pct(v.backtest.return_pct)} · ${v.backtest.trades} transakcji · maks. spadek ${pct(v.backtest.max_drawdown_pct)} · t = ${num(v.backtest.t_stat, 2)}</p>` : '';
  $view.innerHTML = `
    <div class="row spread"><h2>${v.id} · ${esc(v.strategy_name)}</h2><a class="btn" href="#/variants">← strategie</a></div>
    <div class="row">${badge(v)} <span class="muted small">na niby od ${dmyy(v.paper_start)}${v.retired ? ` · emerytura ${dmyy(v.retired)}` : ''}</span></div>
    <div class="card how" style="margin-top:12px"><h3>Na czym polega ${esc(v.strategy_name)}</h3>${howList(meta.strategies[v.strategy])}
      <p class="small"><b>${v.id}:</b> ${variantDiff(v)}</p></div>
    <div data-ai="review" data-id="${v.strategy}"></div>
    <div class="card" style="margin-top:12px">
      <div class="row spread"><b>Kapitał na niby: ${num(v.final_equity, 2)} zł ${pct((v.final_equity / 1000 - 1) * 100)}</b>
        <span class="small muted">gotówka ${num(v.cash, 2)} zł</span></div>
      ${equityChart(v.equity)}
      ${st.trades != null ? `<p class="small muted">Transakcje ${st.trades} · trafność ${num(st.win_rate_pct, 0)}% · śr. wynik ${num(st.avg_r, 2)} R · maks. spadek ${num(st.max_drawdown_pct, 1)}%</p>` : ''}
    </div>
    <h2>Skąd ta wersja</h2><p class="small">${esc(v.origin || '')}${v.changes && v.changes !== '-' ? ` – zmiana: <code>${esc(v.changes)}</code>` : ''}</p>
    ${v.note ? `<p class="small muted">${esc(v.note)}</p>` : ''}${bt}
    ${v.positions.length ? `<h2>Otwarte pozycje</h2><div class="tablewrap"><table><thead><tr><th>Spółka</th><th class="num">Szt.</th><th>Wejście</th><th class="num">Cena</th><th class="num">Teraz</th><th class="num">Zmiana</th><th class="num">SL</th></tr></thead><tbody>
      ${v.positions.map(p => `<tr class="click" onclick="location.hash='#/chart/${encodeURIComponent(p.symbol)}'"><td>${esc(p.name)}${earnTag(p.symbol)}</td><td class="num">${num(p.shares, p.market === 'GPW' ? 0 : 3)}</td><td>${dmyy(p.entry_date)}</td><td class="num">${num(p.entry_price)}</td><td class="num">${num(p.last_close)}</td><td class="num">${pct(p.change_pct)}</td><td class="num">${num(p.stop)}</td></tr>`).join('')}</tbody></table></div>` : ''}
    <h2>Zamknięte transakcje</h2>
    ${v.trades.length ? `<div class="tablewrap"><table><thead><tr><th>Spółka</th><th>Wejście</th><th>Wyjście</th><th class="num">Dni</th><th class="num">Wynik</th><th class="num">R</th><th>Powód</th></tr></thead><tbody>
      ${[...v.trades].reverse().map(t => `<tr class="click" onclick="location.hash='#/chart/${encodeURIComponent(t.symbol)}'"><td>${esc(t.name)}</td><td>${dmyy(t.entry_date)} · ${num(t.entry_price)}</td><td>${dmyy(t.exit_date)} · ${num(t.exit_price)}</td><td class="num">${t.days}</td><td class="num ${t.pnl_pln >= 0 ? 'up' : 'down'}">${num(t.pnl_pln)} zł</td><td class="num">${num(t.r, 2)}</td><td>${REASON[t.reason] || esc(t.reason)}</td></tr>`).join('')}</tbody></table></div>` : '<p class="muted">Jeszcze bez zamkniętych transakcji.</p>'}
    <h2>Parametry</h2><dl class="kv card">${params}</dl>`;
}

// --- Historia --------------------------------------------------------------------------------

// --- routing ---------------------------------------------------------------------------------
// --- zadania z wykresów („jak szachowe”): long czy short? -------------------------------------
const PZ_KEY = 'pz-done';
const pzDone = () => JSON.parse(localStorage.getItem(PZ_KEY) || '{}');
const SETUP_DIR = { long: '⬆ long', short: '⬇ short' };

function pzScore(idx) {
  const done = pzDone(), keys = new Set(idx.puzzles.map(p => p.key));
  const mine = Object.entries(done).filter(([k]) => keys.has(k));
  return { n: mine.length, ok: mine.filter(([, v]) => v.ok).length, total: idx.puzzles.length };
}
function pzNext(idx, skip) {
  const done = pzDone();
  const left = idx.puzzles.filter(p => !done[p.key] && p.id !== skip);
  const pool = left.length ? left : idx.puzzles.filter(p => p.id !== skip);
  return pool[Math.floor(Math.random() * pool.length)];
}
function pzStatsTable(idx) {
  const rows = Object.values(idx.setups).map(s => `<div class="pzstat"><div><b>${esc(s.name)}</b> <span class="muted small">${SETUP_DIR[s.dir]}</span></div>
    <div class="small">trafione <b>${num(s.hit_pct, 1)}%</b> · średnio ${pct(s.avg_ret_pct, 2)} · ${s.n.toLocaleString('pl-PL')} przypadków</div></div>`).join('');
  return `<div class="card">${rows}</div>
    <p class="small muted">„Trafione” = w ciągu ${idx.horizon} sesji cena najpierw dotknęła linii w kierunku układu (${num(idx.atr_mult || 2, 0)}× średni dzienny ruch od zamknięcia), a nie tej po drugiej stronie.
    Liczymy tylko przypadki rozstrzygnięte. „Średnio” = średnia zmiana kursu po ${idx.horizon} sesjach w stronę układu.
    Dla porównania zwykły, losowy dzień: górna linia pierwsza w ${num(idx.base_up_pct, 1)}% przypadków, średnio ${num(idx.base_ret_pct, 2)}%.</p>`;
}

async function viewPuzzles() {
  const idx = await load('puzzles/index.json');
  const sc = pzScore(idx);
  $view.innerHTML = `<h1>🧩 Zadania z wykresów</h1>
    <div class="card">
      <p>Widzisz wykres prawdziwej spółki do <b>dnia decyzji</b> (ostatnia świeca). Na wykresie są dwie linie w tej samej odległości od ostatniego zamknięcia:
      <span class="up">zielona</span> wyżej i <span class="down">czerwona</span> niżej (${num(idx.atr_mult, 0)}× średni dzienny ruch). Zdecyduj: <b>long</b> – cena <b>najpierw</b> dotknie zielonej,
      czy <b>short</b> – najpierw dotknie czerwonej. Masz ${idx.horizon} sesji. Tak działają cel i stop loss: liczy się, co padnie pierwsze, a nie chwilowy ruch.
      Nazwa spółki i daty są ukryte do odpowiedzi. Potem zobaczysz, co było dalej, i wyjaśnienie: co dało się wyczytać z wykresu, co mówią poradniki i badania.</p>
      <p class="small muted">Na wykresie są średnie 50 i 200 dni, wolumen i RSI(14). Uczciwie: zadania wybrałem tak, że ok. ${Math.round((1 - idx.trap_share) * 100)}% to przypadki, gdy układ zadziałał wyraźnie,
      a ok. ${Math.round(idx.trap_share * 100)}% to pułapki. W prawdziwych danych przewaga takich układów jest dużo mniejsza – tabela niżej.</p>
      <div class="row"><a class="btn primary" href="#/zadania/${pzNext(idx).id}">${sc.n ? 'Następne zadanie →' : 'Zacznij →'}</a>
      <span class="muted">Rozwiązane: ${sc.n}/${sc.total}${sc.n ? ` · trafne: ${sc.ok} (${Math.round(sc.ok / sc.n * 100)}%)` : ''}</span>
      ${sc.n ? '<button id="pzreset">Zacznij od nowa</button>' : ''}</div>
    </div>
    <h2>Jak często te układy działają naprawdę</h2>
    <p class="small muted">Wszystkie wystąpienia w naszych danych (GPW i USA, od 2014 r.), nie tylko te z zadań.</p>
    ${pzStatsTable(idx)}`;
  const r = document.getElementById('pzreset');
  if (r) r.onclick = () => { localStorage.removeItem(PZ_KEY); viewPuzzles(); };
}

const idx_h = p => (p.hit_day ? Math.max(10, p.hit_day) : 10);
async function mountPuzzleChart(p, reveal) {
  disposeChart();
  chart = klinecharts.init('kchart', { timezone: 'UTC' });
  window.appChart = chart;
  chart.setStyles('dark');
  chart.setStyles({ grid: { horizontal: { color: '#1e262f' }, vertical: { color: '#1e262f' } },
    candle: { bar: { upColor: '#26a69a', downColor: '#ef5350', upBorderColor: '#26a69a', downBorderColor: '#ef5350', upWickColor: '#26a69a', downWickColor: '#ef5350' } } });
  if (isSmall()) chart.setStyles({ candle: { tooltip: { showRule: 'follow_cross' } }, indicator: { tooltip: { showRule: 'follow_cross' } } });
  if (!reveal) chart.setFormatter({ formatDate: () => '' });
  const n = reveal ? p.bars.length : p.decision + 1;
  const kb = p.bars.slice(0, n).map((b, i) => ({ timestamp: Date.parse(p.dates[i] + 'T00:00:00Z'), open: b[0], high: b[1], low: b[2], close: b[3], volume: b[4] }));
  chart.setSymbol({ ticker: reveal ? p.name : '???', pricePrecision: 2, volumePrecision: 0 });
  chart.setPeriod({ type: 'day', span: 1 });
  await new Promise(resolve => chart.setDataLoader({ getBars: ({ type, callback }) => { callback(type === 'init' ? kb : [], false); resolve(); } }));
  chart.createIndicator({ name: 'MA', calcParams: [50, 200], paneId: 'candle_pane' }, true);
  chart.createIndicator({ name: 'VOL' });
  chart.createIndicator({ name: 'RSI', calcParams: [14], precision: 0 });
  chart.setBarSpace(isSmall() ? 4 : 7);
  const d = kb[p.decision], r = p.rule;
  if (r) {
    // linie celu: górna = long wygrywa, dolna = short wygrywa (ta sama odległość od zamknięcia)
    const sty = col => ({ line: { color: col, size: 2, style: 'dashed', dashedValue: [8, 4] } });
    if (reveal) {
      const t1 = kb[Math.min(p.decision + idx_h(p), kb.length - 1)].timestamp;
      for (const [v, col] of [[r.up, '#26a69a'], [r.down, '#ef5350']])
        chart.createOverlay({ name: 'segment', lock: true, styles: sty(col), points: [{ timestamp: d.timestamp, value: v }, { timestamp: t1, value: v }] });
      const h = kb[p.decision + p.hit_day];
      chart.createOverlay({ name: 'simpleAnnotation', lock: true, extendData: p.answer === 'long' ? 'górna dotknięta' : 'dolna dotknięta',
        points: [{ timestamp: h.timestamp, value: p.answer === 'long' ? h.high : h.low }] });
    } else {
      for (const [v, col] of [[r.up, '#26a69a'], [r.down, '#ef5350']])
        chart.createOverlay({ name: 'horizontalStraightLine', lock: true, styles: sty(col), points: [{ timestamp: d.timestamp, value: v }] });
    }
  }
  if (reveal) {
    chart.createOverlay({ name: 'simpleAnnotation', lock: true, extendData: 'decyzja', points: [{ timestamp: d.timestamp, value: d.high }] });
    chart.createOverlay({ name: 'priceLine', lock: true, points: [{ timestamp: d.timestamp, value: d.close }] });
  }
  chart.scrollToRealTime();
  window.addEventListener('resize', onResize);
}

async function viewPuzzle(id) {
  const idx = await load('puzzles/index.json');
  const p = await load(`puzzles/${id}.json`);
  const key = `${p.symbol}@${p.date}`;
  const prev = pzDone()[key];
  const sc = pzScore(idx);
  $view.innerHTML = `<div class="row" style="justify-content:space-between"><h1 style="margin:0">🧩 Zadanie ${p.id}</h1>
      <a class="btn" href="#/zadania">Wszystkie · ${sc.ok}/${sc.n}</a></div>
    <p class="muted small">Ostatnia świeca to dzień decyzji (zamknięcie ${p.rule ? num(p.rule.close, 2) : ''}). Którą linię cena dotknie <b>najpierw</b> w ciągu ${idx.horizon} sesji:
      <span class="up">zieloną ${p.rule ? num(p.rule.up, 2) : ''}</span> (long) czy <span class="down">czerwoną ${p.rule ? num(p.rule.down, 2) : ''}</span> (short)? Obie są ${p.rule ? num(p.rule.level_pct, 1) + '%' : ''} od zamknięcia.</p>
    <div id="kchart" class="chartbox pzchart"></div>
    <div id="pzask" class="row pzask"><button class="pzbtn up" data-a="long">⬆ Long</button><button class="pzbtn down" data-a="short">⬇ Short</button></div>
    <div id="pzres"></div>`;
  await mountPuzzleChart(p, false);
  const answer = async a => {
    const ok = a === p.answer;
    const done = pzDone();
    if (!done[key]) { done[key] = { ok, a }; localStorage.setItem(PZ_KEY, JSON.stringify(done)); }
    document.getElementById('pzask').hidden = true;
    await mountPuzzleChart(p, true);
    showPuzzleResult(idx, p, a, ok);
    const s2 = pzScore(idx), top = document.querySelector('#view .row .btn');
    if (top) top.textContent = `Wszystkie · ${s2.ok}/${s2.n}`;
  };
  document.querySelectorAll('#pzask .pzbtn').forEach(b => b.onclick = () => answer(b.dataset.a));
  if (prev) answer(prev.a);
}

function pzVerdict(idx, s) {
  const base = s.dir === 'long' ? idx.base_up_pct : 100 - idx.base_up_pct;
  const edge = s.hit_pct - base;
  let v = edge >= 3 ? `To o ${num(edge, 0)} pkt proc. lepiej niż losowy dzień – realna, ale skromna przewaga.`
    : edge > -1 ? 'To prawie tyle samo co losowo: sam ten układ niewiele mówi, potrzebny jest dodatkowy kontekst (rynek, wiadomości, stop loss).'
    : 'To nawet gorzej niż losowo – w naszych danych ten układ sam w sobie się nie sprawdzał.';
  if (s.dir === 'short') v += ' Akcje częściej rosną, niż spadają, więc gra na spadki zaczyna z gorszej pozycji.';
  return v;
}

// uczciwe wyjaśnienie, gdy druga strona przez chwilę była na plusie
function pzAgainst(p) {
  if (!p.rule || p.against_share < 0.35) return '';
  const other = p.answer === 'long' ? 'short' : 'long';
  return `<p class="small">ℹ️ ${other === 'short' ? 'Short' : 'Long'} przez chwilę działał: do ${dmyy(p.against_date)} cena ${other === 'short' ? 'spadła' : 'wzrosła'} o ${num(Math.abs(p.against_pct), 1)}%
    (${Math.round(p.against_share * 100)}% drogi do ${other === 'short' ? 'czerwonej' : 'zielonej'} linii), ale jej nie dotknęła – potem ruch się odwrócił i pierwsza padła ${p.answer === 'long' ? 'zielona' : 'czerwona'}.
    Z celem i stopem taki ${other} skończyłby się stratą, choć na wykresie przez moment wyglądał dobrze.</p>`;
}

function showPuzzleResult(idx, p, a, ok) {
  const s = idx.setups[p.setup];
  const cur = p.market === 'GPW' ? 'GPW' : 'USA';
  const trap = p.kind === 'trap';
  const src = s.sources.map(x => `<li>${esc(x)}</li>`).join('');
  const el = document.getElementById('pzres');
  el.innerHTML = `<div class="card pzcard ${ok ? 'ok' : 'bad'}">
      <h3>${ok ? '✅ Dobrze!' : '❌ Tym razem nie.'} Właściwa odpowiedź: ${SETUP_DIR[p.answer]}</h3>
      <p><b>${esc(p.name)}</b> (${esc(p.symbol)}, ${cur}), decyzja ${dmyy(p.date)}.
      ${p.rule ? `Najpierw dotknięta została <b class="${p.answer === 'long' ? 'up' : 'down'}">${p.answer === 'long' ? 'zielona linia' : 'czerwona linia'}</b> – w ${p.hit_day}. sesji (${dmyy(p.hit_date)}).` : ''}
      <span class="muted small">Po ${idx.horizon} sesjach (${dmyy(p.end)}): ${pct(p.ret_pct)} · po drodze najwyżej ${pct(p.best_pct)}, najniżej ${pct(p.worst_pct)}</span></p>
      ${pzAgainst(p)}
      <p class="small muted">Pamiętaj: ok. ${Math.round((1 - idx.trap_share) * 100)}% zadań to celowo wybrane udane przykłady, więc Twoja skuteczność tutaj jest wyższa niż w prawdziwym handlu – prawdziwą częstość pokazuje sekcja „Jak często to działa naprawdę”.</p>
    </div>
    <div class="card" style="margin-top:10px">
      <h3>Co było widać: ${esc(s.name)} (${SETUP_DIR[s.dir]})</h3>
      <p>${esc(s.look)}</p>
      <ul>${p.facts.map(f => `<li>${esc(f)}</li>`).join('')}</ul>
      ${trap ? `<p class="warn">⚠️ To była <b>pułapka</b>: układ wskazywał ${SETUP_DIR[s.dir]}, a cena najpierw dotknęła linii po drugiej stronie. Tak kończy się ok. ${num(100 - s.hit_pct, 0)}% takich układów w naszych danych – dlatego zawsze stop loss i mała pozycja.</p>` : ''}
      <h3>Co mówią poradniki</h3><p>${esc(s.guides)}</p>
      <h3>Co mówią badania</h3><p>${esc(s.research)}</p>
      <h3>Jak często to działa naprawdę</h3>
      <p>W naszych danych ten układ wystąpił ${s.n.toLocaleString('pl-PL')} razy. Cena najpierw dotknęła linii w jego stronę w <b>${num(s.hit_pct, 1)}%</b> rozstrzygniętych przypadków; średnia zmiana po ${idx.horizon} sesjach ${pct(s.avg_ret_pct, 2)}.
      Dla porównania zwykły dzień: górna linia pierwsza w ${num(idx.base_up_pct, 1)}%, średnio ${num(idx.base_ret_pct, 2)}%.
      ${pzVerdict(idx, s)}</p>
      <details><summary class="small"><b>Źródła</b></summary><ul class="small">${src}</ul></details>
    </div>
    <div class="row" style="margin-top:10px"><a class="btn primary" href="#/zadania/${pzNext(idx, p.id).id}">Następne zadanie →</a><a class="btn" href="#/zadania">Wyniki i statystyki</a></div>`;
  el.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// --- analiza: skaner pojęć z analizy technicznej ----------------------------------------------
const AN_IND = {
  ema200: { name: 'EMA', calcParams: [200], paneId: 'candle_pane', styles: { lines: [{ color: '#ff9800', size: 2 }] } },
  ma50_200: { name: 'MA', calcParams: [50, 200], paneId: 'candle_pane', styles: { lines: [{ color: '#4c9aff', size: 1.5 }, { color: '#ff9800', size: 2 }] } },
  boll: { name: 'BOLL', paneId: 'candle_pane', styles: { lines: [{ color: '#9e9e9e', size: 1, style: 'dashed', dashedValue: [3, 3] }, { color: '#9e9e9e', size: 1 }, { color: '#9e9e9e', size: 1, style: 'dashed', dashedValue: [3, 3] }] } },
  rsi: { name: 'RSI', calcParams: [14], precision: 0, styles: { lines: [{ color: '#ba68c8', size: 1.5 }] } },
  macd: { name: 'MACD' },
};
// krótkie opisy pod wykresem: co jest na wykresie i jak to czytać (kolor = linia na wykresie)
const AN_SHORT = {
  gap: [['rgba(255,193,7,.55)', 'Luka', 'dziura między wczorajszym zamknięciem a dzisiejszym otwarciem (żółte pole)'], ['#ffc107', 'Poziom zamknięcia', 'wczorajsze zamknięcie – luka jest zamknięta, gdy kurs choć na chwilę go dotknie']],
  ema200: [['#ff9800', 'EMA 200', 'średnia z 200 sesji: kurs nad nią = długi trend w górę, pod nią = w dół. Sygnał: zamknięcie po drugiej stronie po co najmniej 20 sesjach']],
  golden: [['#4c9aff', 'Średnia 50', 'krótszy trend'], ['#ff9800', 'Średnia 200', 'długi trend. Złoty krzyż: niebieska przecina pomarańczową od dołu, śmiertelny – od góry']],
  rsi: [['#ba68c8', 'RSI 14', '(panel pod wykresem, 0–100): poniżej 30 „wyprzedanie”, powyżej 70 „wykupienie”. Sygnał: powrót ze strefy']],
  macd: [['#ff9800', 'MACD', '(panel pod wykresem): różnica średnich 12 i 26 sesji'], ['#4c9aff', 'Linia sygnału', 'średnia z MACD. Sygnał: przecięcie – w górę pod zerem (long), w dół nad zerem (short)']],
  boll: [['#9e9e9e', 'Wstęgi Bollingera', 'średnia 20 sesji ± 2 odchylenia. Sygnał: zamknięcie poza wstęgą, a dzień później z powrotem w środku']],
  squeeze: [['#9e9e9e', 'Wstęgi Bollingera', 'gdy są najwęższe od pół roku („ściśnięcie”), rynek jest wyjątkowo spokojny. Sygnał: zamknięcie poza wstęgą tuż po ściśnięciu']],
  divergence: [['#ba68c8', 'RSI 14', 'dywergencja: kurs robi niższy dołek, a RSI wyższy (albo lustrzanie na szczytach) – siła spadku słabnie']],
  breakout20: [['#ffc107', 'Przebity poziom', 'najwyższa (najniższa) cena z poprzednich 20 sesji. Sygnał: pierwsze zamknięcie ponad nią (pod nią) od 10 sesji']],
  engulfing: [['#ffc107', 'Świeca objęcia', 'korpus dzisiejszej świecy całkowicie obejmuje wczorajszy, przy dołku (long) albo szczycie (short) z 10 sesji']],
};
let gapBoxReady = false;
function regGapBox() {
  if (gapBoxReady || !window.klinecharts) return;
  gapBoxReady = true;
  klinecharts.registerOverlay({ name: 'gapBox', totalStep: 3, needDefaultPointFigure: false, needDefaultXAxisFigure: false, needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates }) => coordinates.length < 2 ? [] : [{ type: 'rect', ignoreEvent: true,
      attrs: { x: Math.min(coordinates[0].x, coordinates[1].x), y: Math.min(coordinates[0].y, coordinates[1].y), width: Math.abs(coordinates[1].x - coordinates[0].x), height: Math.max(1, Math.abs(coordinates[1].y - coordinates[0].y)) },
      styles: { style: 'fill', color: 'rgba(255,193,7,.28)' } }] });
}
const DIRL = { long: '⬆ long', short: '⬇ short' };
function anVerdict(c) {
  if (c.id === 'gap') return `zamknięta tego samego dnia: <b>${num(c.hit_pct, 0)}%</b>, w 5 sesji: <b>${num(c.fill5_pct, 0)}%</b>`;
  const edge = c.hit_pct - c.base_hit_pct;
  const tag = edge >= 2 ? '<span class="up">lepiej niż losowo</span>' : edge > -1 ? '<span class="muted">jak losowo</span>' : '<span class="down">gorzej niż losowo</span>';
  return `trafione <b>${num(c.hit_pct, 1)}%</b> · losowo ${num(c.base_hit_pct, 1)}% · ${tag}`;
}

async function viewAnalysis() {
  const idx = await load('analysis/index.json');
  const cards = idx.concepts.map(c => `<a class="card ancard" href="#/analiza/${c.id}">
      <div class="row" style="justify-content:space-between"><b>${esc(c.name)}</b>${c.today ? `<span class="badge champion" title="ostatnia sesja ${c.today_date ? dmyy(c.today_date) : ''}">ostatnia sesja: ${c.today}</span>` : '<span class="muted small">ostatnia sesja: brak</span>'}</div>
      <div class="small" style="margin-top:4px">${anVerdict(c)}</div></a>`).join('');
  $view.innerHTML = `<h1>🔎 Analiza wykresu</h1>
    <div class="card"><p>Pojęcia z analizy technicznej (luki, średnie, wskaźniki z XTB i TradingView, formacje). Dla każdego widzisz,
      <b>gdzie wystąpiło na ostatnich sesjach</b> (spółki z zakładki Wykresy), przykłady z historii na wykresie i to, <b>jak często naprawdę działało</b>
      w naszych danych (GPW i USA od 2014 r.). Bez portfeli na niby – to skaner i nauka.</p>
      <p class="small muted">„Losowo” = jak często kurs szedłby w tę stronę w zwykły dzień. Akcje częściej rosną, niż spadają, więc sygnał long ma łatwiej.</p></div>
    <div class="angrid">${cards}</div>
    <p class="small muted">Dane do ${dmyy(idx.generated_for)}.</p>`;
}

async function mountItemChart(c, it) {
  disposeChart();
  chart = klinecharts.init('kchart', { timezone: 'UTC' });
  window.appChart = chart;
  chart.setStyles('dark');
  chart.setStyles({ grid: { horizontal: { color: '#1e262f' }, vertical: { color: '#1e262f' } },
    candle: { bar: { upColor: '#26a69a', downColor: '#ef5350', upBorderColor: '#26a69a', downBorderColor: '#ef5350', upWickColor: '#26a69a', downWickColor: '#ef5350' } } });
  if (isSmall()) chart.setStyles({ candle: { tooltip: { showRule: 'follow_cross' } }, indicator: { tooltip: { showRule: 'follow_cross' } } });
  const kb = it.bars.map((b, i) => ({ timestamp: Date.parse(it.dates[i] + 'T00:00:00Z'), open: b[0], high: b[1], low: b[2], close: b[3], volume: b[4] }));
  chart.setSymbol({ ticker: it.name, pricePrecision: 2, volumePrecision: 0 });
  chart.setPeriod({ type: 'day', span: 1 });
  await new Promise(resolve => chart.setDataLoader({ getBars: ({ type, callback }) => { callback(type === 'init' ? kb : [], false); resolve(); } }));
  for (const k of c.chart) { const d = AN_IND[k]; chart.createIndicator({ ...d }, !!d.paneId); }
  chart.createIndicator({ name: 'VOL' });
  const e = kb[it.at];
  if (c.id === 'gap') {
    // luka: zacieniowane pole od wczorajszego zamknięcia do dzisiejszego otwarcia, linia poziomu bez etykiety na luce
    regGapBox();
    const p = kb[it.at - 1], endT = kb[Math.min(kb.length - 1, it.at + 6)].timestamp;
    chart.createOverlay({ name: 'gapBox', lock: true, points: [{ timestamp: p.timestamp, value: it.level }, { timestamp: endT, value: e.open }] });
    chart.createOverlay({ name: 'segment', lock: true, styles: { line: { color: '#ffc107', size: 1, style: 'dashed', dashedValue: [6, 4] } },
      points: [{ timestamp: p.timestamp, value: it.level }, { timestamp: endT, value: it.level }] });
    const up = it.gap_pct > 0;
    chart.createOverlay({ name: 'simpleAnnotation', lock: true, extendData: `luka ${up ? '+' : ''}${num(it.gap_pct, 1)}%`, points: [{ timestamp: e.timestamp, value: up ? e.high : e.low }] });
    const w = document.getElementById('kchart').clientWidth || 360;
    chart.setStyles({ candle: { priceMark: { last: { show: false } } } });   // linia ostatniej ceny zasłaniała lukę
    chart.setOffsetRightDistance(Math.min(120, w * 0.18));                     // miejsce na etykietę luki przy dzisiejszej świecy
    chart.setBarSpace(Math.max(8, Math.min(28, (w - 70) / 22)));
    if (it.at + 8 >= kb.length - 1) chart.scrollToRealTime(); else chart.scrollToDataIndex(it.at + 8);
  } else {
    chart.createOverlay({ name: 'simpleAnnotation', lock: true, extendData: DIRL[it.dir], points: [{ timestamp: e.timestamp, value: it.dir === 'long' ? e.low : e.high }] });
    if (it.level != null) chart.createOverlay({ name: 'segment', lock: true, styles: { line: { color: '#ffc107', size: 1, style: 'dashed', dashedValue: [6, 4] } },
      points: [{ timestamp: kb[Math.max(0, it.at - 20)].timestamp, value: it.level }, { timestamp: kb[Math.min(kb.length - 1, it.at + 5)].timestamp, value: it.level }] });
    if (it.ret_pct != null && kb[it.at + c.horizon]) {
      const z = kb[it.at + c.horizon];
      chart.createOverlay({ name: 'simpleAnnotation', lock: true, extendData: `po ${c.horizon} ses.: ${it.dir} ${it.ret_pct > 0 ? '+' : ''}${num(it.ret_pct, 1)}%`, points: [{ timestamp: z.timestamp, value: z.high }] });
    }
    chart.setBarSpace(isSmall() ? 5 : 8);
    chart.scrollToRealTime();
  }
  window.addEventListener('resize', onResize);
}

function anItemText(c, it) {
  const where = `<b>${esc(it.name)}</b> <span class="muted">${esc(it.symbol.replace('.WA', ''))}</span>, ${dmyy(it.date)}`;
  if (c.id === 'gap') {
    const fade = it.dir === 'long' ? 'w dół' : 'w górę';
    const res = it.ok == null ? (it.fill_day === 0 ? '✅ zamknięta tego samego dnia' : it.fill_day != null ? `zamknięta po ${it.fill_day} ses.` : `jeszcze otwarta (${it.sessions} ses.)`) : it.fill_day === 0 ? '✅ zamknięta tego samego dnia' : it.fill_day != null ? `zamknięta po ${it.fill_day} ses.` : '❌ niezamknięta w 5 sesji';
    return `${where}: luka ${fade} ${num(Math.abs(it.gap_pct), 1)}%, poziom zamknięcia ${num(it.level)} · ${res}`;
  }
  // ret_pct = wynik gry w kierunku sygnału (short zarabia na spadku), tak samo jak na wykresie
  const res = it.ok == null ? '<span class="muted">wynik za ' + c.horizon + ' sesji</span>'
    : `${it.ok ? '✅' : '❌'} po ${c.horizon} sesjach ${it.dir} ${pct(it.ret_pct)}${it.dir === 'short' ? ` <span class="muted small">(kurs ${pct(-it.ret_pct)})</span>` : ''}`;
  return `${where}: ${DIRL[it.dir]} przy ${num(it.close)} · ${res}`;
}

// „co z tego wynika”: przewaga nad losowym dniem z przedziałem ufności (bloki miesięcy, 95%)
function anSoWhat(c) {
  if (c.edge_pp == null || !c.edge_ci) return '';
  const [lo, hi] = c.edge_ci, e = `${c.edge_pp > 0 ? '+' : ''}${num(c.edge_pp, 1)} pkt proc. (95%: od ${num(lo, 1)} do ${num(hi, 1)})`;
  if (lo > 0) return `trafia częściej niż losowy dzień o ${e}. To realna, ale mała przewaga – po kosztach i bez stop lossa łatwo ją stracić, więc traktuj sygnał jako dodatkową wskazówkę, a nie powód do wejścia.`;
  if (hi < 0) return `trafia rzadziej niż losowy dzień: ${e}. Sam w sobie ten sygnał raczej szkodzi.`;
  return `wynik nie różni się od losowego dnia: ${e} – przedział obejmuje zero. Sam ten sygnał nic nie mówi o kierunku; jeśli działa, to tylko z innymi rzeczami (trend, rynek, wiadomości).`;
}

async function viewConcept(id) {
  const c = await load(`analysis/${id}.json`);
  const SPLIT = { 'm:GPW': 'GPW', 'm:USA': 'USA', 'd:long': 'sygnały long', 'd:short': 'sygnały short', 't:zgodnie': 'zgodnie z trendem (średnia 200)', 't:pod prąd': 'pod prąd trendu' };
  const splitBase = g => c.id === 'gap' ? '' : g === 'd:long' ? ` · losowo ${num(c.base_up_pct, 1)}%` : g === 'd:short' ? ` · losowo ${num(100 - c.base_up_pct, 1)}%` : '';
  const split = Object.entries(c.split || {}).map(([g, v]) => `<li>${SPLIT[g] || g}: <b>${num(v.hit_pct, 1)}%</b> <span class="muted small">(${v.n.toLocaleString('pl-PL')}${splitBase(g)})</span></li>`).join('');
  const list = (arr, kind, from = 0) => arr.map((it, i) => `<li class="anitem" data-k="${kind}" data-i="${i + from}">${anItemText(c, it)}</li>`).join('');
  const lastD = c.today_items.length ? c.today_items[0].date : null;
  const lastItems = c.today_items.filter(x => x.date === lastD), olderItems = c.today_items.filter(x => x.date !== lastD);
  const VIS = 12;
  const legend = (AN_SHORT[c.id] || []).map(([col, n, d]) => `<span class="indl"><i style="background:${col}"></i><b>${esc(n)}</b> – ${esc(d)}</span>`).join('');
  const gapHow = c.id === 'gap' ? `<div class="card small" style="margin:10px 0"><b>Jak czytać lukę:</b> wczoraj koniec 100 zł, dziś start 103 zł – te 3 zł to luka (żółte pole na wykresie).
      Jest <b>zamknięta</b>, gdy kurs choć na chwilę dotknie 100 zł (przerywana linia). „Fill the gap” to gra na to, że wróci: po luce w górę sprzedaż, po luce w dół kupno, cel na wczorajszym zamknięciu.</div>` : '';
  const verdict = c.id === 'gap' ? '' : anSoWhat(c);
  $view.innerHTML = `<div class="row" style="justify-content:space-between"><h1 style="margin:0">🔎 ${esc(c.name)}</h1><a class="btn" href="#/analiza">Wszystkie pojęcia</a></div>
    <p class="small">${anVerdict(c)}</p>
    <div id="kchart" class="chartbox pzchart"></div>
    ${legend ? `<div class="indlegend small">${legend}</div>` : ''}
    <p id="ancur" class="small"></p>
    ${gapHow}
    <h2>Ostatnia sesja${lastD ? ` (${dmyy(lastD)})` : ''}</h2>
    ${lastItems.length ? `<ul class="anlist">${list(lastItems.slice(0, VIS), 't')}</ul>${lastItems.length > VIS ? `<details><summary class="small">pokaż wszystkie (${lastItems.length})</summary><ul class="anlist">${list(lastItems.slice(VIS), 't', VIS)}</ul></details>` : ''}`
      : '<p class="muted">Na ostatnich sesjach brak – zajrzyj później (skaner odświeża się co ~15 min w trakcie sesji, na zamknięciach dziennych).</p>'}
    ${olderItems.length ? `<details><summary class="small">Dwie wcześniejsze sesje: ${olderItems.length}</summary><ul class="anlist">${list(olderItems, 't', lastItems.length)}</ul></details>` : ''}
    <h2>Przykłady z historii</h2><p class="small muted">Najnowsze udane i nieudane, różne spółki. Dotknij, żeby zobaczyć na wykresie.</p>
    <ul class="anlist">${list(c.examples, 'e')}</ul>
    <div class="card" style="margin-top:12px">
      <h3>Na czym polega</h3><p>${esc(c.what)}</p>
      <h3>Jak to liczymy</h3><p>${esc(c.rule)}</p>
      <h3>Gdzie to znaleźć w XTB i TradingView</h3><p>${esc(c.where)}</p>
      <h3>Co mówią poradniki</h3><p>${esc(c.guides)}</p>
      <h3>Co mówią badania</h3><p>${esc(c.research)}</p>
      <h3>Jak często działa naprawdę</h3>
      <p>${c.id === 'gap'
        ? `W naszych danych ${c.n.toLocaleString('pl-PL')} luk. Tego samego dnia zamknęło się <b>${num(c.hit_pct, 1)}%</b>, w ciągu 5 sesji <b>${num(c.fill5_pct, 1)}%</b>. Gra „pod zamknięcie” w dniu luki (wejście na otwarciu, wyjście na poziomie luki albo na zamknięciu dnia) dawała średnio ${pct(c.avg_ret_pct, 2)} na transakcję – przed kosztami.`
        : `W naszych danych ${c.n.toLocaleString('pl-PL')} przypadków. Kurs poszedł we wskazaną stronę w <b>${num(c.hit_pct, 1)}%</b>, średnio ${pct(c.avg_ret_pct, 2)} w ${c.horizon} sesji.
          Losowy dzień z tym samym podziałem long/short: ${num(c.base_hit_pct, 1)}%${c.base_avg_ret_pct != null ? `, średnio ${pct(c.base_avg_ret_pct, 2)}` : ''}.`}</p>
      ${verdict ? `<p><b>Co z tego wynika:</b> ${verdict}</p>` : ''}
      ${split ? `<p class="small"><b>W podziale:</b></p><ul class="small">${split}</ul>` : ''}
      <details><summary class="small"><b>Źródła</b></summary><ul class="small">${c.sources.map(s => `<li>${esc(s)}</li>`).join('')}</ul></details>
    </div>`;
  const items = { t: c.today_items, e: c.examples };
  const show = async (k, i) => {
    const it = items[k][i]; if (!it) return;
    document.querySelectorAll('.anitem').forEach(x => x.classList.toggle('on', x.dataset.k === k && +x.dataset.i === i));
    document.getElementById('ancur').innerHTML = anItemText(c, it) + ` · <a href="#/chart/${encodeURIComponent(it.symbol)}">pełny wykres →</a>`;
    await mountItemChart(c, it);
  };
  document.querySelectorAll('.anitem').forEach(x => x.onclick = () => { show(x.dataset.k, +x.dataset.i); document.getElementById('kchart').scrollIntoView({ behavior: 'smooth', block: 'center' }); });
  if (c.today_items.length) await show('t', 0); else if (c.examples.length) await show('e', 0);
}

// --- laboratorium CFD na otwarcie Nasdaqa (na niby) --------------------------------------------
const CFD_COLOR = { orb5: '#4c9aff', orb5m: '#90caf9', orb15: '#9ccc65', orb15d: '#f06292', orb15d2: '#ba68c8', orb30: '#f2c14e', orb30s: '#ffb74d', noise1r: '#7986cb', noise1g: '#4db6ac', emax: '#ff7043', szum5: '#80deea', last5: '#dce775', gap: '#b18cff', noise: '#26c6da', mom: '#ff8a65' };
const hm = ms => new Date(ms).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Warsaw' });
const rr = x => x == null ? '–' : `<span class="${x >= 0 ? 'up' : 'down'}">${x > 0 ? '+' : ''}${num(x, 2)} R</span>`;
const zl = x => x == null ? '–' : `<span class="${x >= 0 ? 'up' : 'down'}">${x > 0 ? '+' : ''}${num(x, 2)} zł</span>`;

let NZOFF = 0;                       // przesunięcie cen w Na żywo (bieżąca sesja US100/US30), patrz xtbOff
const NZ = v => (v == null ? v : v + NZOFF);
// Day trading (27.12.2026): ile trwa pozycja i ile zostało do jej zamknięcia (koniec sesji, Luka – 60 min po otwarciu)
const minTxt = mn => mn >= 60 ? `${Math.floor(mn / 60)} h ${String(Math.round(mn % 60)).padStart(2, '0')} min` : `${Math.max(0, Math.round(mn))} min`;
function holdTxt(t, a, live) {
  if (!a || !t.entry_t) return '';
  const openT = Assist.sessionOpen(t.entry_t, a.tz, a.open);
  const closeT = Assist.SCALP.includes(t.strategy) ? t.entry_t + a.bar_min * 60e3 : t.strategy === 'gap' ? openT + 60 * 60e3 : openT + Assist.sessMinFor(a, openT) * 60e3;
  const now = live ? Math.min(Date.now(), closeT) : closeT;
  const left = (closeT - Date.now()) / 60e3;
  return ` · ⏱ trwa ${minTxt((now - t.entry_t) / 60e3)}${live && left > 0 ? `, zamknięcie najpóźniej za ${minTxt(left)} (${hm(closeT)})` : ''}`;
}
function typicalHold(s) {
  const d = (s.recent || []).map(x => x.dur).filter(x => x != null).sort((x, y) => x - y);
  return d.length >= 5 ? d[Math.floor(d.length / 2)] : null;
}
function cfdToday(s, today, a, mk) {     // mk: rynek, gdy przy otwartej pozycji mają być przyciski do XTB
  const trs = (today?.trades || []).filter(t => t.strategy === s.id);
  if (!today) return '<span class="muted">brak danych z sesji</span>';
  if (!trs.length) {
    if (today.complete) return '<span class="muted">bez zagrania w tej sesji</span>';
    return `<span class="muted">${s.id === 'mom' ? 'czeka – wejście o 21:30' : Assist.SCALP.includes(s.id) && a && tzDate(Date.now(), a.tz) < a.scalp_from ? `zacznie grać ${dmyy(a.scalp_from)}` : s.id === 'last5' ? 'czeka – wejście 5 minut przed końcem sesji' : s.id === 'szum5' ? 'czeka na świeże wyjście ceny z szumu (sprawdzane co 30 min)' : s.id.startsWith('noise') ? 'czeka na wyjście ceny z szumu (sprawdzane co 30 min)' : s.id === 'orb30' ? 'czeka na wybicie z zakresu 15:30–16:00' : s.id === 'orb15' ? 'czeka na wybicie z zakresu pierwszych 15 minut (linie na wykresie)' : s.id === 'orb15d' ? 'zlecenia oczekujące 5 pkt za liniami zakresu ORB 15' : 'bez zagrania'}</span>`;
  }
  return trs.map(t => {
    const d = t.dir > 0 ? '⬆ long' : '⬇ short';
    const head = `${d} od ${hm(t.entry_t)} po ${num(NZ(t.entry))}, stop ${num(NZ(t.stop))}${t.target ? `, cel ${num(NZ(t.target))}` : ''}`;
    if (t.open) return `${head} · <b>w grze</b>: teraz ${num(NZ(t.notes.now))} (${rr(t.notes.unreal_r)}${t.notes.unreal_pnl != null ? `, ${zl(t.notes.unreal_pnl)}` : ''})${holdTxt(t, a, !today.complete)}${mk && !today.complete ? orderBtns(mk, t, NZ) : ''}`;
    const dur = t.exit_t && t.entry_t ? ` · trwało ${minTxt((t.exit_t - t.entry_t) / 60e3)}` : '';
    return `${head} → ${esc(t.reason)} o ${hm(t.exit_t)} po ${num(NZ(t.exit))}: <b>${rr(t.r)}</b>${t.pnl != null ? ` (${zl(t.pnl)})` : ''}${dur}`;
  }).join('<br>');
}
function cfdStats(st, label) {
  if (!st || !st.n) return `<div class="small muted">${label}: jeszcze brak zagrań</div>`;
  const vs = st.base_avg_r == null ? '' : ` · losowy kierunek ${rr(st.base_avg_r)}`;
  return `<div class="small">${label}: ${st.n} zagrań w ${st.days} ses. · trafione ${num(st.hit_pct, 0)}% · średnio <b>${rr(st.avg_r)}</b>${vs} · razem ${zl(st.pnl)}</div>`;
}

const MKT_KEY = 'cfd-m';
// które strategie widać na wykresie Na żywo (wybór zapamiętany w przeglądarce)
const CFD_SHOW = 'cfd-show';
// Najlepiej sprawdzone strategie (config/featured.yaml → meta.json): na wierzchu ekranu startowego i wykresu Na żywo.
// CFD „sprawdzone” tylko na rynkach z długim testem (cfd_markets, dziś US100); na innych – uwaga z cfd_notes.
let FEATURED = { cfd: {}, akcje: {}, markets: null, notes: {}, status: {} };
async function loadFeatured() {
  const meta = await load('meta.json').catch(() => null);
  if (meta && meta.featured) FEATURED = { cfd: meta.featured.cfd || {}, akcje: meta.featured.akcje || {},
    markets: meta.featured.cfd_markets || null, notes: meta.featured.cfd_notes || {}, status: meta.featured.status || {} };
  return FEATURED;
}
// Odsiew (27.12.2026): ok = przeszła długi test, wip = w trakcie, fail = nie przeszła (dalej gra na niby, przygaszona, na dole)
const ST_LABEL = { ok: '✓ sprawdzona', wip: '⏳ w trakcie testów', fail: '✗ nie przeszła testu' };
function stOf(id, mid) {
  const S = FEATURED.status || {};
  const tab = mid ? (S.cfd || {})[mid] || {} : S.akcje || {};
  return tab[id] || tab._all || null;
}
const isFail = (id, mid) => stOf(id, mid)?.s === 'fail';
const stRank = (id, mid) => ({ ok: 0, wip: 1, fail: 2 })[stOf(id, mid)?.s] ?? 1;
const stBadge = (id, mid) => { const st = stOf(id, mid); return st ? `<button type="button" class="stb st-${st.s}" data-why="${esc(st.why)}">${ST_LABEL[st.s]}</button>` : ''; };
// dotknięcie znacznika: jedno zdanie pod nim (bez przechodzenia do strategii)
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('.stb');
  if (!b) return;
  e.preventDefault(); e.stopPropagation();
  const nx = b.nextElementSibling;
  if (nx && nx.classList.contains('stwhy')) { nx.remove(); return; }
  b.insertAdjacentHTML('afterend', `<span class="stwhy small">${esc(b.dataset.why)}</span>`);
}, true);
const featMarket = mid => !FEATURED.markets || !mid || FEATURED.markets.includes(mid);
const isFeatCfd = (id, mid) => id in (FEATURED.cfd || {}) && featMarket(mid);
const featFirst = (list, mid) => [...list].sort((a, b) => isFail(a.id, mid) - isFail(b.id, mid) || isFeatCfd(b.id, mid) - isFeatCfd(a.id, mid));
const cfdShown = () => { try { const v = JSON.parse(localStorage.getItem(CFD_SHOW)); if (Array.isArray(v)) return new Set(v); } catch { /* domyślnie sprawdzone */ }
  const f = Object.keys(FEATURED.cfd || {}); return new Set(f.length ? f : Object.keys(CFD_COLOR)); };
function pickMarket(c, mid) {
  const ms = c.markets || [];
  const m = ms.find(x => x.id === mid) || ms.find(x => x.id === localStorage.getItem(MKT_KEY)) || ms[0];
  if (m) localStorage.setItem(MKT_KEY, m.id);
  return m;
}
const MSEG = (c, cur, base) => `<div class="seg">${c.markets.map(m => `<a href="${base}/${m.id}" class="${m.id === cur ? 'on' : ''}">${esc(m.xtb)}</a>`).join('')}</div>`;

function rhythmCard(m) {
  const r = m.rhythm;
  if (!r) return '';
  const mx = Math.max(...r.blocks.map(b => b.share_pct));
  return `<details class="card" style="margin-top:12px" ${isSmall() ? '' : 'open'}><summary><b>🕒 Rytm sesji ${esc(m.name)}</b> <span class="small muted">kiedy rynek rusza się najmocniej</span></summary>
    <p class="small">Średni ruch w każdym półgodzinnym odcinku (z ${r.days} pełnych sesji). Większość ruchu dnia dzieje się na otwarciu i tuż przed zamknięciem – wtedy też spread jest najszerszy.</p>
    <div class="rhythm">${r.blocks.map(b => `<div class="rb"><span>${b.from}</span><i style="width:${(b.share_pct / mx * 100).toFixed(0)}%"></i><em>${num(b.move_pct, 2)}%</em></div>`).join('')}</div>
    <p class="small">Średni zakres dnia: <b>${num(r.avg_range_pct, 2)}%</b>. Kierunek po pierwszej godzinie utrzymał się do zamknięcia w <b>${num(r.first_hour_holds_pct, 0)}%</b> sesji
      <span class="muted">(przy czystym przypadku byłoby ok. ${num(r.first_hour_random_pct, 0)}%, bo pierwsza godzina to już spora część ruchu dnia)</span>.</p></details>`;
}

// Świece na wykresie Na żywo: 5 min (na nich liczą strategie) albo 1 min (sam podgląd, prośba właściciela 29.12.2026).
const CFD_TF = 'cfd-tf';
const tf1 = () => localStorage.getItem(CFD_TF) === '1';
const loadM1 = mid => load(`m1/${mid}.json`).catch(() => null);
function m1Note(mid, d, bars, live) {
  const el = document.getElementById('cfdM1');
  if (!el) return;
  let h = '';
  if (tf1() && !bars.length) h = live ? 'Świece 1-min pojawią się z pierwszymi notowaniami.' : 'Dla tej sesji nie ma świec 1-min (są z ostatnich 5 sesji), więc wykres pokazuje świece 5-min.';
  else if (tf1()) {
    const g = d && d.gap_fut, e = d && d.gap_etf, holes = Assist.minuteHoles(bars);
    h = `Świece 1-min to podgląd: strategie dalej liczą sygnały na świecach 5-min. ${live ? `Bieżące minuty są z transakcji ${LIVE_SRC[mid]} przeliczonych na indeks, a co ok. 15 min zastępują je notowania samego indeksu.` : 'To notowania samego indeksu.'}`
      + ` Na XTB świece mogą wyglądać trochę inaczej${g ? `: od kontraktu, za którym idzie XTB, minuta różni się zwykle o ${num(g.typ, 1)} pkt, a w 5% minut o więcej niż ${num(g.p95, 1)} pkt` : ''}${live && e ? ` (przeliczenie z ${LIVE_SRC[mid]}: zwykle ${num(e.typ, 1)} pkt)` : ''}.`
      + (holes.length ? ` <span class="warn">Brakuje minut ${holes.slice(-3).map(([a, b]) => `${hm(a)}–${hm(b)}`).join(', ')}${live ? '; uzupełnią się przy najbliższej aktualizacji' : ''}.</span>` : '');
  }
  if (el.dataset.h !== h) { el.dataset.h = h; el.innerHTML = h; }
}

async function viewCfd(mid, day) {
  const c = await load('cfd.json');
  await loadFeatured();
  const m = pickMarket(c, mid);
  if (!m) { $view.innerHTML = '<p class="muted">Brak danych CFD.</p>'; return; }
  let t = m.today;
  if (day && day !== m.today?.date) {
    const all = await load(`sessions/${m.id}.json`).catch(() => []);
    t = all.find(x => x.date === day) || m.today;
  }
  const isArch = t && t !== m.today;
  NZOFF = isArch ? 0 : xtbOff(m.id);
  const STATE = { 'trwa': '🟢 sesja trwa', 'przed otwarciem': `⏳ przed otwarciem (${m.hours[0]})`, 'zamknięta': '⚪ sesja zamknięta' };
  const lastBar = t ? new Date(t.last_bar) : null;
  const card = s => `<div class="card cfdcard ${cfdShown().has(s.id) ? '' : 'dim'}${isFail(s.id, m.id) ? ' weak' : ''}" data-s="${s.id}" style="border-left:4px solid ${CFD_COLOR[s.id]}">
      <div class="row" style="justify-content:space-between"><span><b>${esc(s.name)}</b> ${stBadge(s.id, m.id)}</span>${spark((s.equity || []).map((p, i) => [i, p[1]]), 90, 26, m.costs.capital)}</div>
      <div style="margin:6px 0" class="cfdtoday" data-s="${s.id}">${cfdToday(s, t, m.assist, isArch ? null : m)}</div>${typicalHold(s) != null ? `<div class="small muted">zwykle trzyma pozycję ok. ${minTxt(typicalHold(s))} (mediana ostatnich zagrań), zawsze zamyka w tej samej sesji</div>` : ''}
      ${cfdStats(s.live, m.live_start ? `Na niby od ${dmyy(m.live_start)}` : 'Na niby')}
      <div class="row" style="margin-top:6px"><a class="small" href="#/cfdstrat/${m.id}/${s.id}">Zasady, wyniki i wszystkie zagrania →</a>${(t?.trades || []).filter(x => x.strategy === s.id).slice(-1).map(x => `<button class="small" data-ask="cfd|${m.id}|${t.date}|${s.id}|${hm(x.entry_t)}">💬 Zapytaj</button>`).join('')}</div>
    </div>`;
  const ordered = featFirst(m.strategies, m.id), badS = ordered.filter(s => isFail(s.id, m.id));
  // gdy na rynku nic nie przeszło (S&P 500), nie chowamy wszystkiego – tylko znaczki i przygaszenie
  const cards = badS.length && badS.length < ordered.length
    ? ordered.filter(s => !isFail(s.id, m.id)).map(card).join('') + `</div><details class="weakgrp"><summary>Nie przeszły testu (${badS.length}) <span class="muted small">– dalej grają na niby</span></summary><div class="cfdgrid">${badS.map(card).join('')}</div></details><div class="cfdgrid">`
    : ordered.map(card).join('');
  const days = [...new Set([...(m.archive || []), ...(m.today ? [m.today.date] : [])])].sort().reverse();
  $view.innerHTML = `<div class="row spread"><h1 style="margin:0">⚡ Na żywo: CFD od otwarcia do zamknięcia</h1><a class="btn primary" href="#/asystent/${m.id}">🔔 Asystent zleceń</a></div>
    ${MSEG(c, m.id, '#/cfd')}
    ${days.length > 1 ? `<div class="row" style="margin:-4px 0 8px"><span class="small muted">Sesja:</span>
      <select id="cfdDay" class="trsel">${days.map(d => `<option value="${d}" ${d === t?.date ? 'selected' : ''}>${dmyy(d)}${d === m.today?.date ? (m.today.complete ? ' (ostatnia)' : ' (dziś)') : ''}</option>`).join('')}</select>
      <span class="small muted">archiwum od 16.12.2026</span></div>` : ''}
    <p class="small"><b>${esc(m.name)}</b> (${esc(m.xtb)} w XTB) · sesja ${m.hours[0]}–${m.hours[1]} · <span id="cfdState">${isArch ? '📼 sesja z archiwum' : STATE[m.session] || ''}${t ? ` · ${isArch ? '' : t.complete ? 'ostatnia pełna sesja ' : 'dzisiaj '}${dmyy(t.date)}, dane do ${hm(lastBar.getTime())}` : ''}</span>
      ${NZOFF ? `<span class="muted small" title="XTB wycenia ${esc(m.xtb)} według kontraktu terminowego">· ceny jak w XTB (indeks ${NZOFF > 0 ? '+' : ''}${num(NZOFF, 1)} pkt)</span> ` : ''}<span class="muted" id="cfdLiveInfo">${isArch ? '' : `· odświeżane co ~15 min${m.id === 'W20' ? ', GPW z opóźnieniem ok. 15 min (darmowych notowań GPW na żywo nie ma)' : ''}`}</span></p>
    <div class="seg tfseg" id="cfdTf" role="group" aria-label="Długość świecy"><button type="button" data-tf="5">5 min</button><button type="button" data-tf="1">1 min</button></div>
    ${t && t.bars.length ? '<div id="kchart" class="chartbox pzchart"></div>' : `<div class="card muted" id="cfdNoChart">Wykres pojawi się, gdy będą dane z sesji (od ${m.hours[0]}).</div>`}
    <p class="small muted" id="cfdM1" style="margin:4px 0 0"></p>
    <div class="chips cfdf" id="cfdF"><span class="small muted">Pokaż na wykresie:</span>${featFirst(m.strategies, m.id).map(s => `<label class="chip${isFail(s.id, m.id) ? ' weak' : ''}"${isFeatCfd(s.id, m.id) ? ` title="${esc(FEATURED.cfd[s.id])}"` : ''}><input type="checkbox" value="${s.id}" ${cfdShown().has(s.id) ? 'checked' : ''}><i style="background:${CFD_COLOR[s.id]}"></i>${esc(s.short)}${isFeatCfd(s.id, m.id) ? ' <span class="feat">✓</span>' : ''}</label>`).join('')}
      <button class="btn small" id="cfdAll">wszystkie</button>${Object.keys(FEATURED.cfd).length ? ` <button class="btn small" id="cfdFeat" title="${featMarket(m.id) ? 'Najlepiej sprawdzone na latach danych' : 'Te same strategie, które są sprawdzone na US100'}">${featMarket(m.id) ? 'sprawdzone' : 'jak na US100'}</button>` : ''}</div>
    ${FEATURED.notes[m.id] ? `<p class="small warn">⚠️ ${esc(FEATURED.notes[m.id])}</p>` : ''}
    <div id="cfdFocus" class="small" style="margin:4px 0 2px"></div>
    <div id="cfdLevels" class="small" style="margin:4px 0"></div>
    <div class="legend small"><span class="muted">przerywana: ${m.has_volume ? 'VWAP' : 'średnia cena dnia'}, wczorajsze zamknięcie i podpisane poziomy strategii</span>${t && t.ema_seed ? ` <label class="chip"><input type="checkbox" id="cfdEmaT"${emaOn() ? ' checked' : ''}> <span style="color:#ffd54f">EMA 14</span> / <span style="color:#42a5f5">50</span> / <span style="color:#ff9800">200</span></label>` : ''}</div>
    <div class="cfdgrid">${cards}</div>
    ${rhythmCard(m)}
    <details class="card small" style="margin-top:12px"><summary><b>Jak liczymy i co znaczy R</b></summary>
      <p>${esc(m.name)}, świece 5-min przez całą sesję. Każda strategia ma wirtualne ${num(m.costs.capital, 0)} zł na każdym rynku, ryzyko ${num(m.costs.risk_pct, 0)}% na zagranie, dźwignia najwyżej 1:${num(m.costs.leverage, 0)} jak w XTB.
      Koszty przy każdym wejściu i wyjściu: połowa spreadu ${num(m.costs.spread_pts, 1)} pkt + poślizg ${num(m.costs.slip_pts, 1)} pkt, w pierwszych 15 minutach podwójnie. Bez swapów – wszystko zamykane w trakcie sesji.</p>
      <p><b>R</b> = wynik w jednostkach ryzyka: −1 R to strata równa stopowi, +2 R to zysk dwa razy większy. <b>Losowy kierunek</b> = ten sam stop i cel, ale kierunek na ślepo – strategia ma sens tylko wtedy, gdy jest wyraźnie lepsza.</p>
      ${m.has_volume ? `<p><b>VWAP</b> = średnia cena dnia ważona obrotem (obrót z ETF-u ${esc(m.volume_from)}, bo sam indeks nie ma wolumenu).</p>` : '<p>Dla WIG20 nie mamy obrotu z 5 minut, więc linia to zwykła średnia cena dnia.</p>'}
      <p class="muted">Na CFD w XTB traci 78% rachunków detalicznych. Research: <a href="https://claude.ai/artifact/R4LPr12JXHC9LULFvjTa3Y" target="_blank" rel="noopener">Strategie CFD na otwarcie rynku</a>.</p>
    </details>`;
  const sel = document.getElementById('cfdDay');
  if (sel) sel.onchange = () => { location.hash = sel.value === m.today?.date ? `#/cfd/${m.id}` : `#/cfd/${m.id}/${sel.value}`; };
  const allBtn = () => {   // jeden przycisk: zaznacz wszystkie / odznacz wszystkie (zgłoszenie właściciela 24.12.2026)
    const xs = [...$view.querySelectorAll('#cfdF input')], b = document.getElementById('cfdAll');
    if (b) b.textContent = xs.every(i => i.checked) ? 'odznacz wszystkie' : 'wszystkie';
  };
  const apply = async () => {
    const on = new Set([...$view.querySelectorAll('#cfdF input:checked')].map(i => i.value));
    localStorage.setItem(CFD_SHOW, JSON.stringify([...on]));
    allBtn();
    $view.querySelectorAll('.cfdcard').forEach(c => c.classList.toggle('dim', !on.has(c.dataset.s)));
    // w trybie na żywo rysujemy zagrania liczone w przeglądarce; poza sesją (sama cena CFD) – zagrania z danych sesji
    if (LV && !LV.ticker) cfdDrawTrades(m, LV.trades);
    else if (t && t.bars.length) cfdDrawTrades({ ...m, today: t }, t.trades);
  };
  $view.querySelectorAll('#cfdF input').forEach(i => i.onchange = apply);
  // najechanie myszą na strategię (filtr albo karta) wyróżnia jej zagrania na wykresie
  const canHover = matchMedia('(hover: hover)').matches;
  const hov = (el, sid) => { if (!canHover) return; el.onmouseenter = () => { if (cfdShown().has(sid)) cfdFocus(sid); }; el.onmouseleave = () => cfdFocus(CFD_PIN); };
  $view.querySelectorAll('#cfdF label.chip').forEach(l => { const i = l.querySelector('input'); if (i) hov(l, i.value); });
  $view.querySelectorAll('.cfdcard').forEach(c => hov(c, c.dataset.s));
  CFD_FOCUS = null; CFD_PIN = null;
  const fb = document.getElementById('cfdFeat');
  if (fb) fb.onclick = () => { $view.querySelectorAll('#cfdF input').forEach(i => { i.checked = i.value in (FEATURED.cfd || {}); }); apply(); };
  document.getElementById('cfdAll').onclick = () => {
    const xs = [...$view.querySelectorAll('#cfdF input')], all = xs.every(i => i.checked);
    xs.forEach(i => { i.checked = !all; }); apply();
  };
  allBtn();
  // wykres poza trybem na żywo (archiwum, po sesji, bez klucza); w trybie na żywo rysuje go cfdLive (LV.remount)
  const draw = async () => {
    if (!t || !t.bars.length) { m1Note(m.id, null, [], true); return; }
    const d = tf1() ? await loadM1(m.id) : null, m1 = (d && d.days[t.date]) || [];
    if (!document.getElementById('kchart')) return;
    await mountCfdChart({ ...m, today: t, m1: m1.length ? m1 : null }); cfdFocusTap(); cfdFocus(null, true);
    m1Note(m.id, d, m1, false);
  };
  const tfUi = () => $view.querySelectorAll('#cfdTf button').forEach(b => { const on = (b.dataset.tf === '1') === tf1(); b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
  tfUi();
  $view.querySelectorAll('#cfdTf button').forEach(b => b.onclick = async () => {
    localStorage.setItem(CFD_TF, b.dataset.tf); tfUi();
    if (LV && LV.remount) await LV.remount(); else await draw();
  });
  await draw();
  const et = document.getElementById('cfdEmaT');
  if (et) et.onchange = () => { localStorage.setItem(CFD_EMA, et.checked ? '1' : '0'); cfdEma(t); };
  if (!isArch) cfdLive(m, t);
}

// VWAP sesji: obrót z ETF-u QQQ (indeks nie ma wolumenu); bez obrotu – średnia cena typowa
if (window.klinecharts && !window.__vwapReg) {
  window.__vwapReg = true;
  klinecharts.registerIndicator({
    name: 'VWAP', shortName: 'VWAP', series: 'price', precision: 1,
    figures: [{ key: 'vwap', title: 'VWAP: ', type: 'line' }],
    styles: { lines: [{ color: '#e0e0e0', size: 1, style: 'dashed', dashedValue: [4, 3] }] },
    calc: list => { let pv = 0, v = 0, n = 0, s = 0, prevT = null; return list.map(k => {
      if (prevT != null && k.timestamp - prevT > 3 * 36e5) { pv = 0; v = 0; n = 0; s = 0; }
      prevT = k.timestamp;
      const tp = (k.high + k.low + k.close) / 3; pv += tp * (k.volume || 0); v += k.volume || 0; s += tp; n++; return { vwap: v > 0 ? pv / v : s / n }; }); },
  });
}

// EMA 14 / 50 / 200 ze świec 5-min liczone ciągiem przez sesje (start z ema_seed z bota, dalej świeca po świecy –
// działa też na żywo). Prośba właściciela 27.12.2026 („momentum trader”).
if (window.klinecharts && !window.__emaSesReg) {
  window.__emaSesReg = true;
  klinecharts.registerIndicator({
    name: 'EMA_SES', shortName: 'EMA', series: 'price', precision: 1,
    figures: [{ key: 'e14', title: '14: ', type: 'line' }, { key: 'e50', title: '50: ', type: 'line' }, { key: 'e200', title: '200: ', type: 'line' }],
    styles: { lines: [{ color: '#ffd54f', size: 1 }, { color: '#42a5f5', size: 1 }, { color: '#ff9800', size: 2 }] },
    calc: (list, ind) => {
      const seed = ind.extendData;
      if (!seed) return list.map(() => ({}));
      const e = { e14: seed.e14, e50: seed.e50, e200: seed.e200 };
      // Świece 1-min: średnie nadal liczone z pięciominutówek (jak w strategii EMA 14/50), w ich trakcie z bieżącej ceny.
      const five = k => Math.floor(k.timestamp / 3e5);
      let base = { ...e };
      const rows = list.map((k, i) => {
        if (!seed.m1 || (i && five(k) !== five(list[i - 1]))) base = { ...e };
        for (const n of [14, 50, 200]) e['e' + n] = base['e' + n] + (2 / (n + 1)) * (k.close - base['e' + n]);
        return { ...e };
      });
      if (!seed.m1 || !rows.length) return rows;
      // na wykresie 1-min średnia daleka od bieżącej ceny (zwykle 200) jest ukryta w całości, bo spłaszczałaby świece
      const near = Object.entries(rows.at(-1)).filter(([, v]) => Math.abs(v / list.at(-1).close - 1) < 0.003).map(([n]) => n);
      return rows.map(r => Object.fromEntries(near.map(n => [n, r[n]])));
    },
  });
}
const CFD_EMA = 'cfd-ema';
const emaOn = () => localStorage.getItem(CFD_EMA) !== '0';
// force: wyróżniona strategia EMA 14/50 pokazuje swoje linie także przy wyłączonym przełączniku
function cfdEma(t, force = false) {
  if (!chart) return;
  if (t) chart.__emaT = t;
  const seed = chart.__emaT && chart.__emaT.ema_seed, on = !!seed && (emaOn() || force);
  if (!!chart.__emaOn === on) return;
  chart.__emaOn = on;
  if (!on) { chart.removeIndicator({ paneId: 'candle_pane', name: 'EMA_SES' }); return; }
  // świece są przesunięte na ceny XTB, więc wartości startowe średnich też
  chart.createIndicator({ name: 'EMA_SES', paneId: 'candle_pane', extendData: { m1: !!chart.__m1, e14: NZ(seed.e14), e50: NZ(seed.e50), e200: NZ(seed.e200) } }, true);
}

// Poziomy strategii na wykresie (prośba właściciela 28.12.2026): zakresy ORB, granice szumu, wczorajsze zamknięcie.
// Co narysować, liczy app/levels.js; tu tylko rysowanie. Linie są podpisane, w kolorze strategii.
if (window.klinecharts && !window.__lvReg) {
  window.__lvReg = true;
  // podpis kończy się przy punkcie; gdy po lewej brakuje miejsca (telefon, początek sesji), stoi po prawej stronie punktu
  const label = (c, side, text, width) => {
    const right = c.x < 190 && c.x + 6 + text.length * 7 < width;
    return { type: 'text', ignoreEvent: true, attrs: { x: right ? c.x + 6 : c.x - 4, y: c.y - side * 3, text, align: right ? 'left' : 'right', baseline: side > 0 ? 'bottom' : 'top' } };
  };
  const base = { totalStep: 2, needDefaultPointFigure: false, needDefaultXAxisFigure: false, needDefaultYAxisFigure: false };
  klinecharts.registerOverlay({ name: 'orbLabel', ...base,
    createPointFigures: ({ overlay, coordinates, bounding }) => label(coordinates[0], overlay.extendData.side, overlay.extendData.text, bounding.width) });
  // granice szumu: schodki (każdy stopień = poziom ważny przy najbliższym sprawdzeniu) i kropki w chwili sprawdzenia
  klinecharts.registerOverlay({ name: 'noiseLine', ...base,
    createPointFigures: ({ overlay, coordinates: c, bounding }) => {
      const { n, past, side, text, at, color } = overlay.extendData, figs = [];
      const path = (a, b, col) => {
        const pts = [];
        for (let i = a; i < b; i++) pts.push(c[i * 3], c[i * 3 + 1]);
        if (pts.length) figs.push({ type: 'line', ignoreEvent: true, attrs: { coordinates: pts }, styles: { style: 'dashed', dashedValue: [8, 4], size: 2, color: col } });
      };
      path(0, past, color); path(past, n, color + '66');
      for (let i = 0; i < n; i++) figs.push({ type: 'circle', ignoreEvent: true, attrs: { x: c[i * 3 + 2].x, y: c[i * 3 + 2].y, r: 3 }, styles: { style: 'fill', color: i < past ? color : color + '66' } });
      figs.push(label(c[at * 3 + 1], side, text, bounding.width));
      return figs;
    } });
  // niewidoczny wskaźnik: rozciąga skalę ceny tak, żeby granice szumu mieściły się na wykresie
  klinecharts.registerIndicator({ name: 'LVFIT', shortName: '', series: 'price', precision: 1,
    figures: [{ key: 'lo', title: '', type: 'line' }, { key: 'hi', title: '', type: 'line' }],
    styles: { lines: [{ color: 'transparent', size: 1 }, { color: 'transparent', size: 1 }] },
    createTooltipDataSource: () => ({ name: '', calcParamsText: '', features: [], legends: [] }),
    calc: (list, ind) => list.map(() => ({ ...(ind.extendData || {}) })) });
}
// Dane sesji dla levels.js. a = parametry rynku (assist)
function lvSession(a, { bars, prev, sigma, openT, complete, now }) {
  const o = openT || (bars.length ? Assist.sessionOpen(bars[0][0], a.tz, a.open) : 0), last = bars[bars.length - 1];
  return { bars, prev, sigma, openT: o, sessMin: Assist.sessMinFor(a, o || Date.now()), barMin: a.bar_min, complete,
    now: now || (last ? last[0] + a.bar_min * 60e3 : 0), dyn: { orb15d: a.orb15d, orb15d2: a.orb15d2 } };
}
// off: przesunięcie na ceny XTB, colOf: kolor strategii
function lvDraw(groupId, groups, s, off, colOf) {
  const text = (col, extendData, t, v) => chart.createOverlay({ name: 'orbLabel', groupId, lock: true, extendData,
    styles: { text: { color: col, backgroundColor: 'transparent', borderSize: 0, size: 12, weight: 'bold' } }, points: [{ timestamp: t, value: v }] });
  // na świecach 1-min koniec linii bywa daleko za prawym brzegiem, więc podpis stoi przy ostatniej świecy
  const labT = chart.__m1 ? chart.__m1().at(-1)[0] : Infinity;
  for (const g of groups) {
    const main = colOf(g.ids[0]);
    for (const l of g.lines) {
      const col = l.thin ? colOf(l.thin) : main, v = l.v + off;
      chart.createOverlay({ name: 'segment', groupId, lock: true, styles: { line: { color: col, size: l.thin ? 1 : 2, style: 'dashed', dashedValue: [8, 4] } },
        points: [{ timestamp: l.t0, value: v }, { timestamp: l.t1, value: v }] });
      // linie „kupno od / sprzedaż od” leżą tuż za zakresem: ich podpisy idą na zewnątrz, a podpisy zakresu do środka
      const inside = !l.thin && g.lines.some(x => x.thin);
      text(col, { text: `${l.label} ${num(v, 1)}`, side: inside ? -l.side : l.side }, Math.min(l.t1, labT), v);
    }
    // na telefonie bez bladych przyszłych stopni – zasłaniałyby podpisy
    const C = isSmall() && g.next ? g.checks.slice(0, g.checks.indexOf(g.next) + 1) : g.checks;
    if (!C.length) continue;
    const step = 30 * 6e4, n = C.length;
    const past = s.complete ? n : g.next ? C.indexOf(g.next) + 1 : n;     // dalsze stopnie blado – to dopiero przyszłe sprawdzenia
    const at = s.complete || !g.next ? n - 1 : past - 1;
    for (const [side, key, act] of [[1, 'up', 'kupno nad'], [-1, 'dn', 'sprzedaż pod']]) {
      const points = C.flatMap(c => [c.t - step, c.t, c.bar].map(t => ({ timestamp: t, value: c[key] + off })));
      const word = s.complete || !g.next ? `szum ${side > 0 ? 'góra' : 'dół'}` : `${hm(C[at].t)} ${act}`;
      chart.createOverlay({ name: 'noiseLine', groupId, lock: true, points,
        extendData: { n, past, side, at, color: main, text: `${word} ${num(C[at][key] + off, 1)}` },
        styles: { text: { color: main, backgroundColor: 'transparent', borderSize: 0, size: 12, weight: 'bold' } } });
    }
  }
}
function lvFit(f, off) {
  // zapas u góry: tam stoją wartości VWAP i EMA, podpis górnej linii ma być pod nimi
  if (f) f = { lo: f.lo, hi: f.hi + (f.hi - f.lo) * (isSmall() ? 0.22 : 0.1) };
  const key = f ? `${f.lo + off}|${f.hi + off}` : '';
  if (!chart || (chart.__lvFit || '') === key) return;
  chart.__lvFit = key;
  chart.removeIndicator({ paneId: 'candle_pane', name: 'LVFIT' });
  if (f) chart.createIndicator({ name: 'LVFIT', paneId: 'candle_pane', extendData: { lo: f.lo + off, hi: f.hi + off } }, true);
}

// Wyróżniona strategia na wykresie Na żywo (zgłoszenie właściciela 24.12.2026: przy wszystkich strategiach wykres był
// nieczytelny). Bez wyróżnienia: same cienkie kreski wejście→wyjście i strzałki, bez napisów. Najechanie na strategię
// (filtr, karta) albo dotknięcie zagrania na wykresie pokazuje jej zagrania w całości (napisy, wynik, stop i cel),
// a resztę przygasza. Dotknięcie pustego miejsca albo „✕” wraca do widoku wszystkich.
let CFD_FOCUS = null, CFD_LAST = null;
function cfdFocus(sid, force = false) {
  if (CFD_FOCUS === sid && !force) return;
  CFD_FOCUS = sid;
  if (CFD_LAST) cfdDrawTrades(...CFD_LAST);
  const box = document.getElementById('cfdFocus');
  if (box) {
    const s = CFD_LAST && CFD_LAST[0].strategies.find(x => x.id === sid);
    box.innerHTML = s ? `<span class="dot" style="background:${CFD_COLOR[sid]}"></span>Wyróżnione: <b>${esc(s.short)}</b> <button class="btn small" id="cfdFocusX">✕ wszystkie</button>`
      : '<span class="muted small">Najedź na strategię albo znacznik na wykresie, żeby je wyróżnić; kliknij znacznik, żeby zostało.</span>';
    const x = document.getElementById('cfdFocusX');
    if (x) x.onclick = () => { CFD_PIN = null; cfdFocus(null); };
  }
}
// Poziomy włączonych strategii. Dwa rodzaje naraz (domyślnie Szum i ORB 30) są jeszcze czytelne; przy większej liczbie
// pokazujemy je po wyróżnieniu strategii – inaczej linie i napisy zasłaniają świece.
const LV_MAX = 2;
function cfdLevels(c, trades, shown, foc) {
  const a = c.assist, box = document.getElementById('cfdLevels');
  if (!a || !window.Levels) return;
  const live = LV && !LV.ticker && LV.bars.length, t = c.today;
  if (!live && !(t && t.bars && t.bars.length)) return;
  const s = lvSession(a, live ? { bars: LV.bars, prev: LV.prev, sigma: a.sigma, openT: LV.openT, complete: Date.now() >= LV.closeT, now: Date.now() }
    : { bars: t.bars, prev: t.prev_close, sigma: t.sigma, complete: t.complete });
  const ids = new Set(c.strategies.map(x => x.id).filter(id => shown.has(id)));
  const many = !foc && Levels.families(ids).length > LV_MAX;
  const groups = many ? [] : Levels.build(foc ? new Set([foc]) : ids, s);
  lvDraw('tr', groups, s, NZOFF, id => CFD_COLOR[id]);
  lvFit(chart.__m1 ? null : Levels.fit(ids, s), NZOFF);      // na świecach 1-min dalekie granice spłaszczyłyby cenę
  cfdEma(null, foc === 'emax');
  if (box) {
    const fmt = { px: v => num(NZ(v), 1), pts: v => num(v, 0), hm, trades };
    const html = many ? '<span class="muted">Włączone strategie mają razem więcej niż dwa rodzaje poziomów. Wyróżnij jedną, żeby zobaczyć jej linie.</span>'
      : groups.map(g => `<div><span class="dot" style="background:${CFD_COLOR[g.ids[0]]}"></span><b>${Levels.NAME[g.fam]}:</b> ${esc(Levels.text(g, s, fmt))}</div>`).join('');
    if (box.dataset.h !== html) { box.dataset.h = html; box.innerHTML = html; }
  }
}
// Zagrania w miejscach, w których mają stać na wykresie (na świecach 1-min: przy właściwej minucie)
function cfdPlaced(trades) {
  if (!chart || !chart.__m1) return trades;
  const bars = chart.__m1();
  return trades.map(x => { const [a, b] = Assist.minuteOf(x, bars); return { ...x, entry_t: a, exit_t: b }; });
}
function cfdDrawTrades(c, trades) {
  if (!chart) return;
  CFD_LAST = [c, trades];
  chart.removeOverlay({ groupId: 'tr' });
  const short = Object.fromEntries(c.strategies.map(s => [s.id, s.short]));
  const shown = cfdShown();
  const foc = CFD_FOCUS && shown.has(CFD_FOCUS) ? CFD_FOCUS : null;
  cfdLevels(c, trades, shown, foc);
  const list = cfdPlaced(trades).filter(x => shown.has(x.strategy));
  // najpierw przygaszone, na końcu wyróżnione (rysowane na wierzchu)
  list.sort((a, b) => (a.strategy === foc) - (b.strategy === foc));
  for (const tr of list) {
    const col = CFD_COLOR[tr.strategy];
    const full = foc === tr.strategy, dim = foc && !full;
    const st = { text: { backgroundColor: col, borderColor: col }, line: { color: col } };
    const arrow = tr.dir > 0 ? '⬆' : '⬇';
    if (dim) {
      if (tr.exit_t && !tr.open) chart.createOverlay({ name: 'segment', groupId: 'tr', lock: true, styles: { line: { color: col + '40', size: 1 } }, points: [{ timestamp: tr.entry_t, value: NZ(tr.entry) }, { timestamp: tr.exit_t, value: NZ(tr.exit) }] });
      continue;
    }
    chart.createOverlay({ name: 'simpleAnnotation', groupId: 'tr', lock: true, extendData: full ? `${short[tr.strategy]} ${arrow}` : arrow, styles: st,
      points: [{ timestamp: tr.entry_t, value: NZ(tr.entry) }] });
    if (tr.exit_t && !tr.open) {
      chart.createOverlay({ name: 'segment', groupId: 'tr', lock: true, styles: { line: { color: col, size: full ? 2 : 1 } }, points: [{ timestamp: tr.entry_t, value: NZ(tr.entry) }, { timestamp: tr.exit_t, value: NZ(tr.exit) }] });
      if (full) chart.createOverlay({ name: 'simpleAnnotation', groupId: 'tr', lock: true, extendData: `${tr.r >= 0 ? '+' : ''}${num(tr.r, 1)} R`, styles: st, points: [{ timestamp: tr.exit_t, value: NZ(tr.exit) }] });
    }
    if (full) {
      const z = tr.exit_t || tr.entry_t + 30 * 60000;
      if (tr.stop) chart.createOverlay({ name: 'segment', groupId: 'tr', lock: true, styles: { line: { color: '#ef5350', style: 'dashed', size: 1 } }, points: [{ timestamp: tr.entry_t, value: NZ(tr.stop) }, { timestamp: z, value: NZ(tr.stop) }] });
      if (tr.target) chart.createOverlay({ name: 'segment', groupId: 'tr', lock: true, styles: { line: { color: '#26a69a', style: 'dashed', size: 1 } }, points: [{ timestamp: tr.entry_t, value: NZ(tr.target) }, { timestamp: z, value: NZ(tr.target) }] });
    }
  }
}
// Znaczniki zagrań: strzałka z napisem stoi ok. 55–75 px NAD punktem wejścia/wyjścia (simpleAnnotation),
// więc trafienie liczymy w pionowym pasku od punktu do napisu. Najechanie myszą wyróżnia, kliknięcie przypina
// (do kliknięcia w puste miejsce albo „✕ wszystkie”), ponowne kliknięcie w nachodzące znaczniki przełącza po kolei.
let CFD_PIN = null;
function cfdHits(x, y, coarse) {
  if (!chart || !CFD_LAST) return [];
  const shown = cfdShown(), w = coarse ? 22 : 12, out = new Map();
  for (const tr of cfdPlaced(CFD_LAST[1]).filter(t => shown.has(t.strategy))) {
    for (const [ts, v] of [[tr.entry_t, tr.entry], [tr.exit_t, tr.exit]]) {
      if (!ts || v == null) continue;
      const px = chart.convertToPixel([{ timestamp: ts, value: NZ(v) }], { paneId: 'candle_pane' });
      const p = Array.isArray(px) ? px[0] : px;
      if (!p || p.x == null) continue;
      const dx = Math.abs(p.x - x), top = p.y - 82, bot = p.y + (coarse ? 14 : 8);
      if (dx > w || y < top || y > bot) continue;
      const d = dx + Math.min(Math.abs(y - p.y), Math.abs(y - (p.y - 68))) / 4;
      if (!out.has(tr.strategy) || d < out.get(tr.strategy)) out.set(tr.strategy, d);
    }
  }
  return [...out.entries()].sort((a, b) => a[1] - b[1]).map(e => e[0]);
}
function cfdFocusTap() {
  const kel = document.getElementById('kchart');
  if (!kel) return;
  let down = null;
  const pos = e => { const r = kel.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  kel.onpointerdown = e => { down = { x: e.clientX, y: e.clientY, t: Date.now() }; };
  kel.onpointermove = e => {
    if (e.pointerType !== 'mouse' || down || e.buttons) return;
    const hits = cfdHits(...pos(e), false);
    kel.style.cursor = hits.length ? 'pointer' : '';
    const want = hits.length ? (CFD_PIN && hits.includes(CFD_PIN) ? CFD_PIN : hits[0]) : CFD_PIN;
    if (want !== CFD_FOCUS) cfdFocus(want);
  };
  kel.onpointerleave = e => { if (e.pointerType === 'mouse') { kel.style.cursor = ''; if (CFD_FOCUS !== CFD_PIN) cfdFocus(CFD_PIN); } };
  kel.onpointerup = e => {
    if (!down || !chart || !CFD_LAST) return;
    const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y), dt = Date.now() - down.t;
    down = null;
    if (moved > 16 || dt > 900) return;
    const hits = cfdHits(...pos(e), e.pointerType !== 'mouse');
    let next = null;
    if (hits.length) {
      const i = hits.indexOf(CFD_PIN);
      next = i < 0 ? hits[0] : hits.length > 1 ? hits[(i + 1) % hits.length] : null;
    }
    CFD_PIN = next;
    cfdFocus(next, true);
  };
}

async function mountCfdChart(c) {
  const t = c.today;
  disposeChart();
  chart = klinecharts.init('kchart', { timezone: 'Europe/Warsaw' });
  window.appChart = chart;
  chart.setStyles('dark');
  chart.setStyles({ grid: { horizontal: { color: '#1e262f' }, vertical: { color: '#1e262f' } },
    candle: { bar: { upColor: '#26a69a', downColor: '#ef5350', upBorderColor: '#26a69a', downBorderColor: '#ef5350', upWickColor: '#26a69a', downWickColor: '#ef5350' } } });
  if (isSmall()) chart.setStyles({ candle: { tooltip: { showRule: 'follow_cross' } } });
  // c.m1: świece 1-min tej sesji; w trybie na żywo LV.m1 rośnie razem z notowaniami
  const m1 = c.m1 || null;
  if (m1) chart.__m1 = () => (LV && LV.m1 && LV.m1.length ? LV.m1 : m1);
  const kb = (m1 || t.bars).map(b => ({ timestamp: b[0], open: NZ(b[1]), high: NZ(b[2]), low: NZ(b[3]), close: NZ(b[4]), volume: b[5] || 0 }));
  chart.setSymbol({ ticker: c.xtb, pricePrecision: 1 });
  chart.setPeriod({ type: 'minute', span: m1 ? 1 : 5 });
  await new Promise(resolve => chart.setDataLoader({ getBars: ({ type, callback }) => { callback(type === 'init' ? kb : [], false); resolve(); },
    subscribeBar: ({ callback }) => { if (LV) LV.feed = callback; } }));
  chart.createIndicator({ name: 'VWAP', paneId: 'candle_pane' }, true);
  cfdEma(t);
  if (t.prev_close) chart.createOverlay({ name: 'horizontalStraightLine', lock: true, styles: { line: { color: '#3a4652', style: 'dashed' } }, points: [{ timestamp: kb[0].timestamp, value: NZ(t.prev_close) }] });
  cfdDrawTrades(c, t.trades);
  const w = document.getElementById('kchart').clientWidth - 70;
  if (m1) {                                             // 1 min: ostatnie ok. 2 godziny (telefon: ok. godzina), resztę dnia się przewija
    chart.setBarSpace(Math.max(4, Math.min(12, w / (isSmall() ? 60 : 120))));
    chart.setOffsetRightDistance(isSmall() ? 20 : 60);
    if (LV) LV.space = 0;
    chart.scrollToRealTime();
    window.addEventListener('resize', onResize);
    return;
  }
  // cała sesja na ekranie: od otwarcia do zamknięcia, z pustym miejscem na resztę dnia
  const total = Math.max(c.session_bars || kb.length, kb.length) + 2;
  const space = Math.max(2, Math.min(18, w / total));
  chart.setBarSpace(space);
  chart.setOffsetRightDistance(Math.max(10, (total - kb.length) * space));
  if (LV) Object.assign(LV, { total, space });
  chart.scrollToRealTime();
  window.addEventListener('resize', onResize);
}


// --- Nauka: tylko interaktywne części (pojęcia → zadania → zagraj sesję → na żywo) ---------------
async function viewNauka() {
  const idx = await load('puzzles/index.json').catch(() => null);
  const an = await load('analysis/index.json').catch(() => null);
  const sc = idx ? pzScore(idx) : { n: 0, total: 0, ok: 0 };
  const bar = (a, b) => `<div class="bar"><i style="width:${b ? Math.round(a / b * 100) : 0}%"></i></div>`;
  $view.innerHTML = `<h1>🎓 Nauka</h1>
    <p class="small muted">Wszystko tu jest do klikania: pojęcia na prawdziwych wykresach, zadania, rozgrywka sesji i obserwacja strategii na żywo.</p>
    <div class="steps">
      <a class="step" href="#/analiza"><span class="n">1</span>
        <span style="flex:1"><b>Pojęcia z wykresów</b><span class="small muted">Luki, EMA 200, RSI, MACD, formacje: gdzie wystąpiły dziś i jak często naprawdę działały${an ? ` (${an.concepts.length} pojęć)` : ''}.</span></span></a>
      <a class="step" href="#/zadania"><span class="n">2</span>
        <span style="flex:1"><b>Trening: long czy short?</b><span class="small muted">Prawdziwe wykresy do dnia decyzji, odpowiedź i wyjaśnienie. Rozwiązane: ${sc.n}/${sc.total}${sc.n ? ` · trafne ${Math.round(sc.ok / sc.n * 100)}%` : ''}</span>${bar(sc.n, sc.total)}</span></a>
      <a class="step" href="#/trening"><span class="n">3</span>
        <span style="flex:1"><b>🎮 Zagraj sesję</b><span class="small muted">Prawdziwa sesja Nasdaqa, Dow Jones albo S&P 500 świeca po świecy: kupujesz, sprzedajesz, zamykasz. Na końcu wynik i porównanie z naszymi strategiami.${trLoad().played ? ` Rozegrane: ${trLoad().played}` : ''}</span></span></a>
      <a class="step" href="#/cfd"><span class="n">4</span>
        <span style="flex:1"><b>Obserwuj na żywo</b><span class="small muted">Strategie CFD na Nasdaq 100, Dow Jones i S&P 500 przez całą sesję – zagrania na wykresie, koszty XTB, archiwum sesji.</span></span></a>
    </div>`;
}

// --- Trening: zagraj prawdziwą sesję świeca po świecy (pomysł z gier typu „replay”, np. SetupRush) ---
const TR_KEY = 'trener';
const trSave = d => localStorage.setItem(TR_KEY, JSON.stringify(d));
const trLoad = () => JSON.parse(localStorage.getItem(TR_KEY) || '{"played":0,"sumR":0,"bots":0}');
let TR = null;
const STOPS = { US100: [15, 30, 60], US30: [40, 80, 160], US500: [4, 8, 16], W20: [5, 10, 20] };

async function viewTrener(mid) {
  const c = await load('cfd.json');
  const avail = [];
  for (const m of c.markets) { const r = await load(`replay/${m.id}.json`).catch(() => null); if (r && r.sessions.length) avail.push(r); }
  if (!avail.length) { $view.innerHTML = '<p class="muted">Brak zapisanych sesji do treningu.</p>'; return; }
  const rep = avail.find(r => r.id === mid) || avail.find(r => r.id === localStorage.getItem('tr-m')) || avail[0];
  localStorage.setItem('tr-m', rep.id);
  const pool = rep.sessions.length > 1 ? rep.sessions.slice(1) : rep.sessions;
  const s = pool[Math.floor(Math.random() * pool.length)];
  const st = trLoad();
  TR = { rep, s, i: 0, pos: null, trades: [], stop: STOPS[rep.id]?.[1] || 30, timer: null, done: false };
  $view.innerHTML = `<div class="row spread"><h1 style="margin:0">🎮 Zagraj sesję</h1><a class="btn" href="#/nauka">← Nauka</a></div>
    <details class="small muted" style="margin:6px 0 8px"><summary>Jak grać · rozegrane: ${st.played} · razem ${rr(st.sumR)}</summary>
      <p>Prawdziwa sesja z ostatnich tygodni, data ukryta; z lewej widać dzień wcześniej jako tło. Nad wykresem włączysz wskaźniki i narzędzia do rysowania (linie, poziomy, notatki). Świece pojawiają się jedna po drugiej – decydujesz bez znajomości przyszłości, jak na żywo.
      Kup albo Sprzedaj otwiera pozycję po bieżącej cenie, stop ustawiasz w punktach (to twoje 1 R = 1% kapitału). Koszty jak w XTB. Na końcu porównanie z naszymi 5 strategiami z tego samego dnia.</p></details>
    <div class="seg">${avail.map(r => `<a href="#/trening/${r.id}" class="${r.id === rep.id ? 'on' : ''}">${esc(r.xtb)}</a>`).join('')}</div>
    <div class="toolbar scroll" id="trind">${Object.entries(TR_IND).map(([k, d]) => `<button data-tind="${k}" class="${trInd[k] ? 'on' : ''}">${d.label}</button>`).join('')}
      <span class="sep"></span>${Object.entries(DRAW).map(([k, l]) => `<button data-draw="${k}">✏️ ${l}</button>`).join('')}<button data-draw="clear">Usuń rysunki</button></div>
    <div id="kchart" class="chartbox pzchart trchart"></div>
    <div class="trhud">
      <div class="trinfo" id="trinfo"></div>
      <div class="trbtns">
        <button class="buy" id="trL">⬆ Kup</button><button class="sell" id="trS">⬇ Sprzedaj</button><button id="trX" class="close" hidden>Zamknij pozycję</button>
        <select id="trStop" class="trsel" aria-label="Stop">${(STOPS[rep.id] || [30]).map(p => `<option value="${p}" ${p === TR.stop ? 'selected' : ''}>stop ${p} pkt</option>`).join('')}</select>
      </div>
      <div class="trbtns"><button id="trN">▶ 5 min</button><button id="trN6">⏩ 30 min</button><button id="trP">⏯ Auto</button></div>
    </div>
    <div id="trend"></div>`;
  await trMount();
  document.getElementById('trind').onclick = e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.tind) { const on = !trInd[b.dataset.tind]; trSetInd(b.dataset.tind, on); b.classList.toggle('on', on); }
    if (b.dataset.draw === 'clear') chart.removeOverlay({ groupId: 'draw' });
    else if (b.dataset.draw) chart.createOverlay({ name: b.dataset.draw, groupId: 'draw', ...(b.dataset.draw === 'simpleAnnotation' ? { extendData: prompt('Tekst notatki:') || 'notatka' } : {}) });
  };
  document.getElementById('trL').onclick = () => trOpen(1);
  document.getElementById('trS').onclick = () => trOpen(-1);
  document.getElementById('trX').onclick = () => trClose('ręcznie');
  document.getElementById('trN').onclick = () => trStep(1);
  document.getElementById('trN6').onclick = () => trStep(6);
  document.getElementById('trP').onclick = e => { if (TR.timer) { clearInterval(TR.timer); TR.timer = null; e.target.classList.remove('on'); } else { TR.timer = setInterval(() => trStep(1), 700); e.target.classList.add('on'); } };
  document.getElementById('trStop').onchange = e => { TR.stop = +e.target.value; trInfo(); };
  trInfo();
}

let trFeed = null;
// wskaźniki w treningu: krótkie (świece 5-min, jedna sesja + dzień wcześniej jako tło)
const TR_IND = {
  vwap: { label: 'VWAP', pane: 'candle_pane', create: { name: 'VWAP' } },
  ma20: { label: 'Średnia 20', pane: 'candle_pane', create: { name: 'MA', calcParams: [20] } },
  ema9: { label: 'EMA 9 / 21', pane: 'candle_pane', create: { name: 'EMA', calcParams: [9, 21] } },
  boll: { label: 'Bollinger', pane: 'candle_pane', create: { name: 'BOLL' } },
  rsi: { label: 'RSI 14', create: { name: 'RSI', calcParams: [14] } },
  macd: { label: 'MACD', create: { name: 'MACD' } },
};
const trInd = JSON.parse(localStorage.getItem('tr-ind') || '{"vwap":true}');
const trPanes = {};
function trSetInd(key, on) {
  const d = TR_IND[key];
  if (on) trPanes[key] = chart.createIndicator({ ...d.create, ...(d.pane ? { paneId: d.pane } : {}) }, !!d.pane);
  else if (trPanes[key]) { chart.removeIndicator({ id: trPanes[key] }); delete trPanes[key]; }
  trInd[key] = on; localStorage.setItem('tr-ind', JSON.stringify(trInd));
}
async function trMount() {
  disposeChart();
  chart = klinecharts.init('kchart', { timezone: 'Europe/Warsaw' });
  window.appChart = chart;
  chart.setStyles('dark');
  chart.setStyles({ grid: { horizontal: { color: '#1e262f' }, vertical: { color: '#1e262f' } },
    candle: { bar: { upColor: '#26a69a', downColor: '#ef5350', upBorderColor: '#26a69a', downBorderColor: '#ef5350', upWickColor: '#26a69a', downWickColor: '#ef5350' } } });
  if (isSmall()) chart.setStyles({ candle: { tooltip: { showRule: 'none' } } });
  const b = TR.s.bars[0];
  const k = TR.rep.sessions.indexOf(TR.s), prevDay = k > 0 ? TR.rep.sessions[k - 1].bars : [];
  const init = prevDay.concat([b]).map(x => ({ timestamp: x[0], open: x[1], high: x[2], low: x[3], close: x[4], volume: 0 }));
  chart.setSymbol({ ticker: TR.rep.xtb, pricePrecision: 1 });
  chart.setPeriod({ type: 'minute', span: 5 });
  await new Promise(res => chart.setDataLoader({
    getBars: ({ type, callback }) => { callback(type === 'init' ? init : [], false); res(); },
    subscribeBar: ({ callback }) => { trFeed = callback; },
  }));
  for (const key of Object.keys(trPanes)) delete trPanes[key];
  for (const key of Object.keys(TR_IND)) if (trInd[key]) trSetInd(key, true);
  chart.createOverlay({ name: 'horizontalStraightLine', lock: true, styles: { line: { color: '#3a4652', style: 'dashed' } }, points: [{ timestamp: b[0], value: TR.s.prev_close }] });
  const w = document.getElementById('kchart').clientWidth - 70, total = TR.rep.session_bars + 2, sp = Math.max(2, Math.min(18, w / total));
  chart.setBarSpace(sp);
  chart.setOffsetRightDistance((total - 1) * sp);
  window.addEventListener('resize', onResize);
}

const trCost = i => { const c = TR.rep.spread / 2 + TR.rep.slip; return i * 5 < TR.rep.open_cost_min ? c * TR.rep.open_mult : c; };
function trStep(n) {
  if (TR.done) return;
  for (let k = 0; k < n; k++) {
    if (TR.i >= TR.s.bars.length - 1) { trFinish(); return; }
    TR.i++;
    const b = TR.s.bars[TR.i];
    trFeed && trFeed({ timestamp: b[0], open: b[1], high: b[2], low: b[3], close: b[4], volume: 0 });
    const p = TR.pos;
    if (p && ((p.dir > 0 && b[3] <= p.stop) || (p.dir < 0 && b[2] >= p.stop))) {
      const px = (p.dir > 0 && b[1] < p.stop) || (p.dir < 0 && b[1] > p.stop) ? b[1] : p.stop;
      trClose('stop', px); break;
    }
  }
  if (TR.i >= TR.s.bars.length - 1) trFinish(); else trInfo();
}
function trOpen(dir) {
  if (TR.done || TR.pos) return;
  // wejście po cenie zamknięcia widocznej świecy (jak zlecenie rynkowe teraz)
  const px = TR.s.bars[TR.i][4];
  TR.pos = { dir, entry: px, stop: px - dir * TR.stop, i: TR.i, sd: TR.stop };
  TR.pos.ov = chart.createOverlay({ name: 'priceLine', lock: true, styles: { line: { color: '#ef5350', style: 'dashed' } }, points: [{ timestamp: TR.s.bars[TR.i][0], value: TR.pos.stop }] });
  chart.createOverlay({ name: 'simpleAnnotation', lock: true, extendData: dir > 0 ? 'Ty ⬆' : 'Ty ⬇', styles: { text: { backgroundColor: '#4c9aff', borderColor: '#4c9aff' }, line: { color: '#4c9aff' } },
    points: [{ timestamp: TR.s.bars[TR.i][0], value: px }] });
  trInfo();
}
function trClose(why, price) {
  const p = TR.pos; if (!p) return;
  const px = price ?? TR.s.bars[TR.i][4];
  const r = (p.dir * (px - p.entry) - trCost(p.i) - trCost(TR.i)) / p.sd;
  TR.trades.push({ dir: p.dir, entry: p.entry, exit: px, r, why, t0: TR.s.bars[p.i][0], t1: TR.s.bars[TR.i][0] });
  if (p.ov) chart.removeOverlay({ id: p.ov });
  chart.createOverlay({ name: 'segment', lock: true, styles: { line: { color: r >= 0 ? '#26a69a' : '#ef5350', size: 2 } },
    points: [{ timestamp: TR.s.bars[p.i][0], value: p.entry }, { timestamp: TR.s.bars[TR.i][0], value: px }] });
  TR.pos = null;
  trInfo();
}
function trInfo() {
  const b = TR.s.bars[TR.i], p = TR.pos;
  const now = new Date(b[0] + 5 * 60e3).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Warsaw' });
  const sumR = TR.trades.reduce((s, x) => s + x.r, 0);
  const unreal = p ? (p.dir * (b[4] - p.entry) - trCost(p.i) - trCost(TR.i)) / p.sd : null;
  document.getElementById('trinfo').innerHTML = `<b>${now}</b> · ${num(b[4], 1)} · świeca ${TR.i + 1}/${TR.s.bars.length}
    · ${p ? `${p.dir > 0 ? '⬆ long' : '⬇ short'} od ${num(p.entry, 1)}, stop ${num(p.stop, 1)}: <b>${rr(unreal)}</b>` : 'bez pozycji'}
    · wynik ${rr(sumR)} (${TR.trades.length} zagr.)`;
  document.getElementById('trX').hidden = !p;
  document.getElementById('trL').hidden = document.getElementById('trS').hidden = !!p;
  document.getElementById('trL').disabled = document.getElementById('trS').disabled = TR.done;
  document.getElementById('trStop').disabled = !!p || TR.done;
}
function trFinish() {
  if (TR.done) return;
  if (TR.pos) trClose('koniec sesji');
  TR.done = true;
  if (TR.timer) { clearInterval(TR.timer); TR.timer = null; }
  const sumR = TR.trades.reduce((s, x) => s + x.r, 0);
  const st = trLoad(); st.played++; st.sumR = +(st.sumR + sumR).toFixed(3); trSave(st);
  const CN = { orb5: 'Wybicie z 5 min', orb5m: 'ORB 5 + model', orb15: 'Wybicie z 15 min', orb15d: 'ORB 15 dynamiczne', orb15d2: 'ORB 15 dyn. 10/40', orb30s: 'ORB 30 – zlecenie', noise1r: 'Szum + stop', noise1g: 'Szum + ochrona', emax: 'Przecięcie EMA 14/50', szum5: 'Szum 5 min', last5: 'Ostatnie 5 min', orb30: 'Wybicie z 30 min', gap: 'Zamknięcie luki', noise: 'Wyjście z szumu', mom: 'Momentum dnia' };
  const bots = {};
  for (const x of TR.s.bots) (bots[x.strategy] ||= []).push(x);
  for (const x of TR.s.bots) chart.createOverlay({ name: 'segment', lock: true, styles: { line: { color: CFD_COLOR[x.strategy], style: 'dashed' } },
    points: [{ timestamp: x.entry_t, value: x.entry }, { timestamp: x.exit_t, value: x.exit }] });
  const first = TR.s.bars[0][1], last = TR.s.bars[TR.s.bars.length - 1][4];
  document.getElementById('trend').innerHTML = `<div class="card" style="margin-top:12px">
    <h2 style="margin-top:0">Koniec sesji: ${dmyy(TR.s.date)}</h2>
    <p>Twój wynik: <b>${rr(sumR)}</b> w ${TR.trades.length} zagraniach (≈ ${zl(sumR * 10)} przy 1000 zł i ryzyku 1%). Indeks od otwarcia: ${pct((last / first - 1) * 100, 2)}.</p>
    ${TR.trades.length ? `<div class="tablewrap"><table><thead><tr><th>Kierunek</th><th>Wejście</th><th>Wyjście</th><th class="num">R</th><th>Powód</th></tr></thead><tbody>
      ${TR.trades.map(x => `<tr><td>${x.dir > 0 ? '⬆ long' : '⬇ short'}</td><td>${hm(x.t0 + 3e5)} · ${num(x.entry, 1)}</td><td>${hm(x.t1 + 3e5)} · ${num(x.exit, 1)}</td><td class="num">${rr(x.r)}</td><td>${esc(x.why)}</td></tr>`).join('')}</tbody></table></div>` : ''}
    <h3 style="margin-top:12px">Nasze strategie tego dnia</h3>
    <ul class="small">${Object.keys(CN).map(k => `<li><span class="dot" style="background:${CFD_COLOR[k]}"></span>${CN[k]}: ${bots[k] ? bots[k].map(x => `${x.dir > 0 ? '⬆' : '⬇'} ${rr(x.r)}`).join(', ') : '<span class="muted">bez zagrania</span>'}</li>`).join('')}</ul>
    <p class="small muted">Pojedyncza sesja niewiele mówi – liczy się średni wynik po wielu.</p>
    <div class="row"><a class="btn primary" href="#/trening/${TR.rep.id}" onclick="setTimeout(() => route(), 0)">Następna sesja →</a></div></div>`;
  trInfo();
}

// --- Mój dziennik zagrań (pomysł: TradeNote, TradeTally, LuxAlgo Trade Journal). Dane tylko w tej przeglądarce. ---
const JR_KEY = 'dziennik';
const jrLoad = () => JSON.parse(localStorage.getItem(JR_KEY) || '[]');
const jrSave = a => localStorage.setItem(JR_KEY, JSON.stringify(a));
const SETUPS = ['A – odbicie', 'B – wybicie', 'C – powrót nad średnią', 'Wybicie z 5 min', 'Wybicie z 15 min', 'Wybicie z 30 min', 'Zamknięcie luki', 'Wyjście z szumu', 'Momentum dnia', 'Przecięcie EMA', 'Szybkie 5 min', 'EMA 200', 'Formacja', 'Inny'];
const MISTAKES = ['FOMO (gonienie ceny)', 'Przesunięty stop', 'Brak stopu', 'Za wcześnie zamknięte', 'Za duża pozycja', 'Odegranie się po stracie', 'Poza planem'];
const CFD_IDX = { US100: 'Nasdaq 100 (US100)', US30: 'Dow Jones (US30)', US500: 'S&P 500 (US500)', W20: 'WIG20 (W20)' };
function jrCalc(t) {
  const d = t.dir === 'short' ? -1 : 1, risk = Math.abs(t.entry - t.stop);
  const out = { d, risk };
  if (t.exit != null && t.exit !== '') {
    const move = d * (t.exit - t.entry);
    out.r = risk > 0 ? move / risk : null;
    out.pnl = move * (+t.qty || 0) - (+t.fees || 0);
  }
  return out;
}
async function jrPrices() {
  const list = await load('symbols.json').catch(() => []);
  const px = Object.fromEntries(list.map(s => [s.symbol, s.live?.price ?? s.close]));
  const c = await load('cfd.json').catch(() => null);
  for (const m of c?.markets || []) { const b = m.today?.bars; if (b && b.length) px[m.id] = b[b.length - 1][4]; }
  return { px, list };
}

// --- Moje transakcje CFD a strategie (prośba właściciela 28.12.2026). Obliczenia w app/compare.js. ---
const cmpRank = mid => sid => stRank(sid, mid);
async function cmpBooks() {
  const c = await load('cfd.json').catch(() => null);
  await loadFeatured();
  return Object.fromEntries((c?.markets || []).map(m => [m.id, { m, b: Compare.book(m), name: Object.fromEntries(m.strategies.map(s => [s.id, s.short])) }]));
}
// Dopasowanie jednego wpisu; gdy sesja wypadła już z danych (~60 sesji), używamy wyniku zapamiętanego przy wpisie.
function cmpOf(t, books) {
  const k = books[t.symbol];
  if (!k) return null;
  const c = Compare.match(t, k.b, cmpRank(t.symbol));
  return c.v === 'old' && t.cmp ? t.cmp : c;
}
// Zapamiętanie rozstrzygniętych porównań przy wpisach, zanim dane sesji znikną
function cmpRemember(all, books) {
  let ch = false;
  for (const t of all) {
    const c = cmpOf(t, books);
    if (!c || c === t.cmp || !(c.v === 'none' || (c.tr && c.tr.r != null))) continue;
    if (JSON.stringify(c) !== JSON.stringify(t.cmp)) { t.cmp = c; ch = true; }
  }
  if (ch) jrSave(all);
}
const lagTxt = n => n == null ? '' : n > 0 ? `${minTxt(n)} po sygnale` : n < 0 ? `${minTxt(-n)} przed sygnałem` : 'równo z sygnałem';
function cmpShort(c, books, mid) {
  if (!c) return '';
  const nm = c.tr ? esc(books[mid]?.name[c.tr.strategy] || c.tr.strategy) : '';
  return { match: `✅ ${nm}`, late: `🕒 późno: ${nm}`, against: `↔ odwrotnie niż ${nm}`, none: '➖ bez sygnału', time: '❔ brak godziny', wait: '⏳ czeka na dane', old: 'brak danych', gone: 'sygnał niepotwierdzony' }[c.v];
}
function cmpBox(t, books) {
  const c = cmpOf(t, books);
  if (!c) return '';
  const k = books[t.symbol], x = c.tr, r = Compare.mine(t), nm = x && `<b>${esc(k.name[x.strategy] || x.strategy)}</b>`;
  const head = { match: `✅ Zgodnie z sygnałem ${nm}${c.lag != null ? ` (${lagTxt(c.lag)})` : ''}`, late: `🕒 Ten sam kierunek co ${nm}, ale wejście dopiero ${lagTxt(c.lag)}`,
    against: `↔ W tym czasie ${nm} miała pozycję w drugą stronę`, none: '➖ Żadna strategia nie miała wtedy pozycji w tym kierunku',
    time: '❔ Wpisz godzinę wejścia, a porównam zagranie ze strategiami', wait: '⏳ Porównanie pojawi się, gdy bot policzy tę sesję',
    old: 'Ta sesja jest starsza niż dane strategii (trzymamy ostatnie ok. 60 sesji)', gone: 'Asystent pokazał ten sygnał, ale bot po sesji go nie potwierdził (drobna różnica notowań)' }[c.v];
  let more = '';
  if (x) {
    const sd = Math.abs(x.entry - x.stop), risk = Math.abs(t.entry - t.stop);
    more = `<div class="small" style="margin-top:4px">Strategia: ${x.dir > 0 ? '⬆ long' : '⬇ short'} o ${hm(x.entry_t)}, stop ${num(sd, 1)} pkt${x.r != null ? ` → ${esc(x.reason)} o ${hm(x.exit_t)}: <b>${rr(x.r)}</b>` : ', jeszcze w grze'}${r != null ? ` · Ty: <b>${rr(r)}</b>` : ''}</div>`;
    if (c.v !== 'against' && risk > 0 && sd > 0 && (risk / sd > 1.3 || risk / sd < 0.7)) more += `<div class="small muted">Twój stop to ${num(risk, 1)} pkt, więc 1 R znaczy u Ciebie co innego niż w strategii.</div>`;
  }
  return `<div class="why cmpbox" data-v="${c.v}">${head}${x ? ' ' + stBadge(x.strategy, t.symbol) : ''}${more}</div>`;
}
function cmpCard(tr, books) {
  const mineC = tr.filter(t => books[t.symbol]);
  if (!mineC.length) return '';
  const rows = mineC.map(t => ({ t, c: cmpOf(t, books) }));
  const G = Compare.groups(rows, (sid, mid) => stRank(sid, mid));
  const L = [['signal', '✅ Zgodnie z sygnałem'], ['late', '🕒 Sygnał był, wejście późno'], ['weak', '✗ Sygnał słabej strategii'], ['own', '➖ Bez sygnału albo pod prąd']];
  const body = L.filter(([k]) => G[k].n).map(([k, l]) => `<tr><td>${l}</td><td class="num">${G[k].n}</td><td class="num">${rr(G[k].avg)}</td><td class="num">${k === 'own' || !G[k].both ? '–' : rr(G[k].strat)}</td></tr>`).join('');
  const n = L.reduce((s, [k]) => s + G[k].n, 0), noTime = rows.filter(x => x.c.v === 'time').length;
  const closed = mineC.filter(t => Compare.mine(t) != null);
  const fees = closed.reduce((s, t) => s + (+t.fees || 0), 0), pnl = closed.reduce((s, t) => s + (jrCalc(t).pnl || 0), 0), noFee = closed.filter(t => t.fees == null).length;
  // każdy sygnał sprawdzonych strategii od pierwszego wpisu na danym rynku
  const all = [];
  for (const [mid, k] of Object.entries(books)) {
    const my = closed.filter(t => t.symbol === mid);
    if (!my.length) continue;
    const since = my.map(t => t.date_in).sort()[0];
    for (const s of k.m.strategies.filter(s => stOf(s.id, mid)?.s === 'ok')) { const e = Compare.every(k.b, s.id, since); if (e.n) all.push(`<tr><td>${esc(s.short)} <span class="muted">${esc(k.m.xtb)}, ${e.full ? `od ${dmyy(since)}` : 'z ostatnich ~60 sesji'}</span></td><td class="num">${e.n}</td><td class="num">${rr(e.avg)}</td><td class="num">${rr(e.sum)}</td></tr>`); }
  }
  const mySum = closed.reduce((s, t) => s + Compare.mine(t), 0);
  return `<div class="card" id="cmpCard" style="margin-top:12px"><h3 style="margin-top:0">⚖️ Twoje transakcje CFD a strategie</h3>
    ${body ? `<div class="tablewrap cmpt"><table><thead><tr><th>Wejście</th><th class="num">Zagr.</th><th class="num">Ty</th><th class="num">Strategia</th></tr></thead><tbody>${body}</tbody></table></div><p class="small muted" style="margin:6px 0 0">Średni wynik na zagranie. „Strategia” to jej wynik w tych samych zagraniach.</p>` : '<p class="small muted">Tabela pojawi się po pierwszym zamkniętym zagraniu z godziną wejścia.</p>'}
    ${n && n < 20 ? `<p class="small muted">Na razie ${n} z 20 zagrań potrzebnych do pierwszych ostrożnych wniosków. Przy tak małej liczbie różnice to głównie przypadek.</p>` : ''}
    ${noTime ? `<p class="small">❔ ${noTime} ${noTime === 1 ? 'zagranie nie ma' : 'zagrań nie ma'} godziny wejścia. Dopisz ją, żeby weszły do porównania.</p>` : ''}
    ${closed.length ? `<p class="small">Wynik na CFD: <b>${zl(pnl)}</b>, w tym wpisane opłaty: ${num(fees)} zł${noFee ? ` <span class="muted">(${noFee} bez wpisanych opłat)</span>` : ''}.</p>` : ''}
    ${all.length ? `<details class="small"><summary>Co dałoby branie każdego sygnału sprawdzonych strategii</summary><div class="tablewrap cmpt" style="margin-top:6px"><table><thead><tr><th>Strategia</th><th class="num">Zagr.</th><th class="num">Średnio</th><th class="num">Razem</th></tr></thead><tbody>${all.join('')}
      <tr><td><b>Ty</b> <span class="muted">wszystkie CFD</span></td><td class="num">${closed.length}</td><td class="num">${rr(mySum / closed.length)}</td><td class="num">${rr(mySum)}</td></tr></tbody></table></div></details>` : ''}
    <details class="small muted"><summary>Jak to porównujemy</summary><p>„Zgodnie z sygnałem” to wejście w tym samym kierunku, od 5 minut przed do ${Compare.FRESH} minut po sygnale. Gdy pasuje kilka strategii, pierwszeństwo ma wybrany setup, potem strategia sprawdzona. Wynik strategii jest po kosztach XTB, Twój po wpisanych opłatach (jeśli podana jest ilość).</p></details></div>`;
}

async function viewJournal() {
  const all = jrLoad().sort((a, b) => (b.date_in || '').localeCompare(a.date_in || '') || (b.time_in || '').localeCompare(a.time_in || ''));
  const { px } = await jrPrices(), books = await cmpBooks();
  if (!location.hash.startsWith('#/variants/dziennik')) return;          // ktoś zdążył przejść na inny ekran
  cmpRemember(all, books);
  const filt = localStorage.getItem('jr-acc') || 'all';
  const tr = all.filter(t => filt === 'all' || t.account === filt);
  const closed = tr.filter(t => t.exit != null && t.exit !== ''), open = tr.filter(t => !(t.exit != null && t.exit !== ''));
  const cs = closed.map(t => ({ t, ...jrCalc(t) })).filter(x => x.r != null);
  const n = cs.length, wins = cs.filter(x => x.r > 0);
  const avgR = n ? cs.reduce((s, x) => s + x.r, 0) / n : null;
  const sumPnl = cs.reduce((s, x) => s + (x.pnl || 0), 0);
  // krzywa w R (po dacie wyjścia)
  const byExit = [...cs].sort((a, b) => (a.t.date_out || '').localeCompare(b.t.date_out || ''));
  let acc = 0; const curve = byExit.map(x => [x.t.date_out, 1000 + (acc += x.r) * 10]);
  const group = key => {
    const g = {};
    for (const x of cs) for (const k of [].concat(x.t[key] || [])) (g[k] ||= []).push(x.r);
    return Object.entries(g).sort((a, b) => b[1].length - a[1].length).map(([k, rs]) => `<tr><td>${esc(k)}</td><td class="num">${rs.length}</td>
      <td class="num">${num(rs.filter(r => r > 0).length / rs.length * 100, 0)}%</td><td class="num">${rr(rs.reduce((s, r) => s + r, 0) / rs.length)}</td><td class="num">${rr(rs.reduce((s, r) => s + r, 0))}</td></tr>`).join('');
  };
  const setupRows = group('setup'), mistakeRows = group('mistakes');
  const row = x => { const c = jrCalc(x), now = px[x.symbol];
    const ur = c.exit == null && now != null && c.risk > 0 ? c.d * (now - x.entry) / c.risk : null;
    return `<tr class="click" onclick="location.hash='#/dziennik/${x.id}'"><td>${dmyy(x.date_in)}</td><td><b>${esc(x.name || x.symbol)}</b>${x.account === 'real' ? ' <span class="badge champion">💰</span>' : ''}${books[x.symbol] ? `<div class="small muted">${cmpShort(cmpOf(x, books), books, x.symbol)}</div>` : ''}</td>
      <td>${x.dir === 'short' ? '⬇ short' : '⬆ long'}</td><td class="num">${num(+x.entry)}</td>
      <td class="num">${x.exit != null && x.exit !== '' ? num(+x.exit) : now != null ? `<span class="muted">teraz ${num(now)}</span>` : '–'}</td>
      <td class="num">${c.r != null ? rr(c.r) : ur != null ? `<span class="muted">${rr(ur)}</span>` : '–'}</td><td class="num hide-sm">${c.pnl != null ? zl(c.pnl) : '–'}</td><td class="hide-sm small">${esc(x.setup || '')}</td></tr>`; };
  $view.innerHTML = SEG('dziennik') + `
    <div class="row spread"><div class="seg" style="margin:0">${[['all', 'Wszystkie'], ['paper', 'Na niby'], ['real', '💰 Prawdziwe']].map(([k, l]) => `<a href="#/variants/dziennik" data-k="${k}" class="jracc ${k === filt ? 'on' : ''}">${l}</a>`).join('')}</div>
      <a class="btn primary" href="#/dziennik/nowe">＋ Dodaj zagranie</a></div>
    ${!all.length ? `<div class="card" style="margin-top:12px"><h3>Twój dziennik zagrań</h3><p>Wpisuj tu swoje transakcje – na niby albo prawdziwe z XTB. Apka policzy wynik w R i w złotówkach, trafność, wartość oczekiwaną,
      pokaże kalendarz zysków i strat oraz które setupy i które błędy kosztują cię najwięcej. Regularny przegląd dziennika to jedna z niewielu rzeczy, które według badań i praktyków naprawdę poprawiają wyniki.</p>
      <p class="small muted">Dane są zapisane tylko w tej przeglądarce (nic nie wysyłamy). Na dole jest kopia zapasowa – plik do przeniesienia na inne urządzenie.</p></div>` : `
    <div class="today" style="margin-top:12px">
      <div class="tcard"><div class="k">Zamknięte</div><div class="v">${n}</div><div class="s">otwarte: ${open.length}</div></div>
      <div class="tcard"><div class="k">Trafność</div><div class="v">${n ? num(wins.length / n * 100, 0) + '%' : '–'}</div><div class="s">${n ? `próg przy średnich wynikach: ${wins.length && n > wins.length ? num(100 / (1 + (wins.reduce((s, x) => s + x.r, 0) / wins.length) / Math.abs(cs.filter(x => x.r <= 0).reduce((s, x) => s + x.r, 0) / (n - wins.length) || 1)), 0) + '%' : '–'}` : ''}</div></div>
      <div class="tcard"><div class="k">Średnio na zagranie</div><div class="v">${avgR != null ? rr(avgR) : '–'}</div><div class="s">razem ${n ? rr(cs.reduce((s, x) => s + x.r, 0)) : '–'}</div></div>
      <div class="tcard"><div class="k">Wynik</div><div class="v">${zl(sumPnl)}</div><div class="s">po wpisanych opłatach</div></div>
    </div>
    ${curve.length > 1 ? `<div class="card" style="margin-top:12px"><b>Krzywa wyniku</b> <span class="small muted">(1000 zł, gdyby każde zagranie ryzykowało 1% = 10 zł)</span>${equityChart(curve)}</div>` : ''}
    ${cmpCard(tr, books)}
    ${jrCalendar(cs)}
    ${open.length ? `<h2>Otwarte</h2><div class="tablewrap"><table><thead><tr><th>Wejście</th><th>Instrument</th><th>Kierunek</th><th class="num">Cena</th><th class="num">Teraz</th><th class="num">R</th><th class="num hide-sm">Wynik</th><th class="hide-sm">Setup</th></tr></thead><tbody>${open.map(row).join('')}</tbody></table></div>` : ''}
    ${closed.length ? `<h2>Zamknięte</h2><div class="tablewrap"><table><thead><tr><th>Wejście</th><th>Instrument</th><th>Kierunek</th><th class="num">Cena</th><th class="num">Wyjście</th><th class="num">R</th><th class="num hide-sm">Wynik</th><th class="hide-sm">Setup</th></tr></thead><tbody>${closed.map(row).join('')}</tbody></table></div>` : ''}
    ${setupRows ? `<h2>Wg setupu</h2><div class="tablewrap"><table><thead><tr><th>Setup</th><th class="num">Zagr.</th><th class="num">Trafne</th><th class="num">Średnio</th><th class="num">Razem</th></tr></thead><tbody>${setupRows}</tbody></table></div>` : ''}
    ${mistakeRows ? `<h2>Ile kosztują błędy</h2><div class="tablewrap"><table><thead><tr><th>Błąd</th><th class="num">Zagr.</th><th class="num">Trafne</th><th class="num">Średnio</th><th class="num">Razem</th></tr></thead><tbody>${mistakeRows}</tbody></table></div>` : ''}`}
    <details class="card small" style="margin-top:14px"><summary><b>Kopia zapasowa</b></summary>
      <p>Dziennik jest zapisany tylko w tej przeglądarce. Pobierz plik, żeby przenieść go na telefon albo komputer, i wczytaj go tam.</p>
      <div class="row"><button id="jrExp">⬇ Pobierz plik</button><label class="btn">⬆ Wczytaj plik<input type="file" id="jrImp" accept=".json,application/json" hidden></label></div></details>`;
  $view.querySelectorAll('.jracc').forEach(a => a.onclick = e => { e.preventDefault(); localStorage.setItem('jr-acc', a.dataset.k); viewJournal(); });
  document.getElementById('jrExp').onclick = () => { const b = new Blob([JSON.stringify(jrLoad(), null, 1)], { type: 'application/json' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = `dziennik-${new Date().toISOString().slice(0, 10)}.json`; a.click(); };
  document.getElementById('jrImp').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    try { const inc = JSON.parse(await f.text()); if (!Array.isArray(inc)) throw 0;
      const cur = jrLoad(), ids = new Set(cur.map(x => x.id)); jrSave(cur.concat(inc.filter(x => x && x.id && !ids.has(x.id)))); viewJournal();
    } catch { alertBox('To nie jest plik dziennika.'); }
  };
}
function alertBox(msg) { const p = document.createElement('p'); p.className = 'why'; p.textContent = msg; $view.prepend(p); }

function jrCalendar(cs) {
  if (!cs.length) return '';
  const day = {};
  for (const x of cs) { const d = x.t.date_out || x.t.date_in; (day[d] ||= { r: 0, pnl: 0, n: 0 }); day[d].r += x.r; day[d].pnl += x.pnl || 0; day[d].n++; }
  const last = Object.keys(day).sort().pop();
  const ym = localStorage.getItem('jr-ym') || last.slice(0, 7);
  const [y, m] = ym.split('-').map(Number);
  const first = new Date(Date.UTC(y, m - 1, 1)), dim = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const lead = (first.getUTCDay() + 6) % 7;
  const cells = Array(lead).fill('<div></div>').concat(Array.from({ length: dim }, (_, i) => {
    const d = `${ym}-${String(i + 1).padStart(2, '0')}`, v = day[d];
    return `<div class="cal ${v ? (v.r >= 0 ? 'pos' : 'neg') : ''}"><span>${i + 1}</span>${v ? `<b>${v.r > 0 ? '+' : ''}${num(v.r, 1)}R</b>` : ''}</div>`;
  }));
  const mons = Object.keys(day).map(d => d.slice(0, 7)).filter((x, i, a) => a.indexOf(x) === i).sort();
  const mR = Object.entries(day).filter(([d]) => d.startsWith(ym)).reduce((s, [, v]) => s + v.r, 0);
  return `<div class="card" style="margin-top:12px"><div class="row spread"><b>Kalendarz ${new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString('pl-PL', { month: 'long', year: 'numeric', timeZone: 'UTC' })}: ${rr(mR)}</b>
    <select id="jrYm" class="trsel">${mons.map(x => `<option ${x === ym ? 'selected' : ''}>${x}</option>`).join('')}</select></div>
    <div class="calgrid">${['pn', 'wt', 'śr', 'cz', 'pt', 'so', 'nd'].map(d => `<div class="muted small">${d}</div>`).join('')}${cells.join('')}</div></div>`;
}
document.addEventListener('change', e => { if (e.target.id === 'jrYm') { localStorage.setItem('jr-ym', e.target.value); viewJournal(); } });

// Wpis zaczęty przyciskiem „Dodaj do dziennika” przy sygnale: dane czekają na otwarcie formularza
let JR_DRAFT = null;
const jrTakeDraft = () => { const d = JR_DRAFT; JR_DRAFT = null; return d || {}; };
async function viewJournalEntry(id) {
  const all = jrLoad();
  const isNew = id === 'nowe';
  const t = isNew ? { id: 't' + Date.now().toString(36), dir: 'long', account: 'paper', date_in: new Date().toISOString().slice(0, 10), mistakes: [], ...jrTakeDraft() } : all.find(x => x.id === id);
  if (!t) { $view.innerHTML = '<p>Nie ma takiego zagrania.</p>'; return; }
  const { px, list } = await jrPrices(), books = await cmpBooks();
  if (!location.hash.startsWith('#/dziennik/')) return;
  const opts = Object.entries(CFD_IDX).map(([k, l]) => `<option value="${k}">${l} · CFD</option>`).join('') + list.map(s => `<option value="${esc(s.symbol)}">${esc(s.name)} (${esc(s.ticker)})</option>`).join('');
  const v = k => t[k] == null ? '' : esc(t[k]);
  $view.innerHTML = `<div class="row spread"><h1 style="margin:0">${isNew ? '＋ Nowe zagranie' : '✏️ Zagranie'}</h1><a class="btn" href="#/variants/dziennik">← Dziennik</a></div>
    <div class="card" style="margin-top:12px"><div class="form">
      <label style="grid-column:1/-1">Instrument<input list="jrSyms" id="jSym" value="${v('symbol')}" placeholder="np. PKN.WA, US100, AAPL" autocomplete="off"><datalist id="jrSyms">${opts}</datalist></label>
      <label>Kierunek<select id="jDir" class="trsel"><option value="long" ${t.dir === 'long' ? 'selected' : ''}>⬆ long (kupno)</option><option value="short" ${t.dir === 'short' ? 'selected' : ''}>⬇ short (sprzedaż)</option></select></label>
      <label>Konto<select id="jAcc" class="trsel"><option value="paper" ${t.account !== 'real' ? 'selected' : ''}>Na niby</option><option value="real" ${t.account === 'real' ? 'selected' : ''}>💰 Prawdziwe</option></select></label>
      <label>Data wejścia<input type="date" id="jDin" value="${v('date_in')}"></label>
      <label>Godzina wejścia<input type="time" id="jTin" value="${v('time_in')}"></label>
      <label>Cena wejścia<input type="number" step="any" id="jEntry" value="${v('entry')}"></label>
      <label>Stop loss<input type="number" step="any" id="jStop" value="${v('stop')}"></label>
      <label>Cel (opcjonalnie)<input type="number" step="any" id="jTarget" value="${v('target')}"></label>
      <label>Ilość (szt. albo zł za punkt)<input type="number" step="any" id="jQty" value="${v('qty')}"></label>
      <label>Opłaty, spread, swap (zł)<input type="number" step="any" id="jFees" value="${v('fees')}"></label>
      <label>Data wyjścia<input type="date" id="jDout" value="${v('date_out')}"></label>
      <label>Cena wyjścia (puste = otwarta)<input type="number" step="any" id="jExit" value="${v('exit')}"></label>
      <label style="grid-column:1/-1">Setup<select id="jSetup" class="trsel"><option value=""></option>${SETUPS.map(s => `<option ${t.setup === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
    </div>
    <p id="jCalc" class="why"></p>
    <div id="jCmp"></div>
    <p class="small"><b>Błędy</b> (zaznacz uczciwie – to najcenniejsza część dziennika):</p>
    <div class="chips">${MISTAKES.map(m => `<label class="chip"><input type="checkbox" value="${esc(m)}" ${(t.mistakes || []).includes(m) ? 'checked' : ''}> ${esc(m)}</label>`).join('')}</div>
    <label class="small muted" style="display:grid;gap:4px;margin-top:10px">Notatka: dlaczego wchodzę, co widzę na wykresie, co czuję<textarea id="jNote" rows="4">${v('note')}</textarea></label>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="jSave">Zapisz</button>
      ${!isNew ? `<button data-ask="own|${esc(t.id)}">💬 Zapytaj</button><button id="jDel" class="danger">Usuń</button>` : ''}
      ${!isNew && t.symbol && !CFD_IDX[t.symbol] ? `<a class="btn" href="#/chart/${encodeURIComponent(t.symbol)}">Wykres</a>` : ''}</div></div>`;
  const g = id2 => document.getElementById(id2).value;
  const read0 = () => ({ ...t, symbol: g('jSym').trim(), name: (list.find(s => s.symbol === g('jSym').trim())?.name) || CFD_IDX[g('jSym').trim()] || g('jSym').trim(),
    dir: g('jDir'), account: g('jAcc'), date_in: g('jDin'), time_in: g('jTin') || null, entry: +g('jEntry'), stop: +g('jStop'), target: g('jTarget') === '' ? null : +g('jTarget'),
    qty: g('jQty') === '' ? null : +g('jQty'), fees: g('jFees') === '' ? null : +g('jFees'), date_out: g('jDout') || null, exit: g('jExit') === '' ? null : +g('jExit'),
    setup: g('jSetup'), mistakes: [...$view.querySelectorAll('.chip input:checked')].map(i => i.value), note: g('jNote') });
  // po zmianie instrumentu, kierunku, daty, godziny albo setupu zapamiętane porównanie jest nieaktualne
  const read = () => { const x = read0();
    if (['symbol', 'dir', 'date_in', 'time_in', 'setup'].some(k => (x[k] || '') !== (t[k] || ''))) delete x.cmp;
    if (x.sig && (x.symbol !== t.symbol || x.date_in !== t.date_in)) delete x.sig;
    return x; };
  const upd = () => { const x = read(), c = jrCalc(x); document.getElementById('jCmp').innerHTML = cmpBox(x, books); const el = document.getElementById('jCalc');
    if (!x.entry || !x.stop || c.risk === 0) { el.textContent = 'Wpisz cenę wejścia i stop – policzę ryzyko i wynik w R.'; return; }
    const rk = x.qty ? c.risk * x.qty : null, tR = x.target ? c.d * (x.target - x.entry) / c.risk : null, now = px[x.symbol];
    el.innerHTML = `Ryzyko: ${num(c.risk)} na sztukę/punkt${rk ? ` = <b>${num(rk)} zł</b>` : ''}${tR != null ? ` · cel to <b>${num(tR, 1)} R</b>` : ''}${c.r != null ? ` · wynik <b>${rr(c.r)}</b>${c.pnl != null && x.qty ? ` (${zl(c.pnl)})` : ''}` : now != null ? ` · teraz ${num(now)}: <b>${rr(c.d * (now - x.entry) / c.risk)}</b>` : ''}`; };
  $view.querySelectorAll('input,select,textarea').forEach(e => e.addEventListener('input', upd));
  upd();
  document.getElementById('jSave').onclick = () => {
    const x = read();
    if (!x.symbol || !x.entry || !x.stop) { alertBox('Uzupełnij instrument, cenę wejścia i stop loss.'); return; }
    if (x.exit != null && !x.date_out) x.date_out = new Date().toISOString().slice(0, 10);
    const cur = jrLoad().filter(y => y.id !== x.id); cur.push(x); jrSave(cur); location.hash = '#/variants/dziennik';
  };
  const del = document.getElementById('jDel');
  if (del) del.onclick = () => { if (del.dataset.sure) { jrSave(jrLoad().filter(y => y.id !== t.id)); location.hash = '#/variants/dziennik'; } else { del.dataset.sure = 1; del.textContent = 'Na pewno usunąć?'; } };
}


// --- 🔔 Asystent zleceń CFD: sygnały na żywo, zlecenie wpisuje się samemu w XTB ------------------------
// Sygnały liczy app/assist.js (te same zasady co bot/cfd.py). Strona niczego nie kupuje ani nie sprzedaje.
const AS_KEY = 'asystent', AS_LOG = 'asystent-log';
const asCfg = () => { try { return JSON.parse(localStorage.getItem(AS_KEY) || '{}'); } catch { return {}; } };
const asSet = x => localStorage.setItem(AS_KEY, JSON.stringify({ ...asCfg(), ...x }));
const asLog = () => { try { return JSON.parse(localStorage.getItem(AS_LOG) || '[]'); } catch { return []; } };
const asLogSave = l => localStorage.setItem(AS_LOG, JSON.stringify(l.slice(-500)));
const LIVE_SRC = { US100: 'QQQ', US30: 'DIA', US500: 'SPY' };
// CFD notowane prawie całą dobę (OANDA przez Finnhub – forex/CFD) – cena bliska XTB także poza sesją USA, jeśli darmowy klucz je obejmuje
const CFD_SRC = { US100: 'OANDA:NAS100_USD', US30: 'OANDA:US30_USD', US500: 'OANDA:SPX500_USD' };          // ETF-y z notowaniami na żywo (Finnhub, za darmo)
const PT_VALUE = { US100: 72, US30: 18, US500: 180, W20: 20 };       // zł za 1 pkt przy 1 locie (orientacyjnie: 20 $ / 5 $ / 50 $ / 20 zł)
let AS = null, actx = null;

// Dodatek do przeglądarki (dodatek-xtb/): panel z sygnałami na stronie XTB. Aplikacja ogłasza stan we własnej karcie,
// a odbiera go tylko zainstalowany dodatek. Nie idą tam klucze ani wielkość konta. Bez dodatku nic się nie dzieje.
const xpSay = x => window.postMessage({ type: 'xtb-panel', ...x }, location.origin);
const xpWait = (m, openT) => xpSay({ id: m.id, state: 'wait', openT });
// trades: zagrania z Assist.simulate z polem final; now: teraz (w trybie próbnym czas sesji); f: przelicznik na ceny z XTB
// eng: dane do zapowiedzi najbliższych sygnałów i końca sesji
function xpSend(m, trades, { bars, now, f, tickAt, demo = false, eng }) {
  const on = asOn(m), n = bars.length, p = v => (v == null ? null : cpNum(f(v)));
  const nameOf = id => m.strategies.find(s => s.id === id)?.name || id;
  const signals = trades.filter(t => on.has(t.strategy)).map(t => {
    const st = stOf(t.strategy, m.id), sm = Assist.sessMinFor(eng.a, eng.openT), typ = typicalHold(m.strategies.find(s => s.id === t.strategy) || {});
    return { sid: t.strategy, name: nameOf(t.strategy), status: st ? ST_LABEL[st.s] : '', grade: st ? st.s : '', why: st ? st.why : '', dir: t.dir > 0 ? 1 : -1, t: t.entryT,
      entry: p(t.entry), stop: t.strategy === 'noise' ? null : p(t.stop), target: p(t.target), line: p(t.stop), hold: typ == null ? null : Math.round(typ), until: Assist.SCALP.includes(t.strategy) ? t.entryT + eng.a.bar_min * 60e3 : eng.openT + (asCloseAt(t.strategy, eng.a, sm) + eng.a.bar_min) * 60e3,
      out: t.final ? t.exitT : null, gone: t.final ? Math.round((now - t.exitT) / 60e3) : null, age: Math.max(0, Math.round((now - t.entryT) / 60e3)),
      fresh: !t.final && t.entryI >= n - 1, closeNow: !!t.closeNow, done: !!t.final, reason: t.final ? REASON_PL[t.reason] || t.reason : '' };
  }).sort((a, b) => a.done - b.done || b.t - a.t);
  // zapowiedzi: tylko bliskie poziomy (do 0,25% ceny); te same poziomy kilku strategii w jednym wierszu
  const cur = bars[n - 1][4], closeT = eng.openT + Assist.sessMinFor(eng.a, eng.openT) * 60e3, soon = new Map();
  for (const x of Assist.ahead(bars, eng.prev, eng.a.sigma, eng.a, { nClosed: eng.nClosed, complete: eng.complete, openT: eng.openT })) {
    if (!on.has(x.strategy) || Math.abs(x.level - cur) > cur * 0.0025) continue;
    const k = `${x.dir}|${x.level}|${x.at}|${x.touch}`, o = soon.get(k), st = stOf(x.strategy, m.id);
    if (o) { o.names.push(nameOf(x.strategy)); if (st && st.s === 'ok') o.grade = 'ok'; }
    else soon.set(k, { names: [nameOf(x.strategy)], grade: st ? st.s : '', dir: x.dir, level: p(x.level), at: x.at, touch: x.touch, d: Math.abs(x.level - cur) });
  }
  xpSay({ id: m.id, state: 'live', demo, price: p(cur), tickAt, signals, closeT, left: Math.round((closeT - now) / 60e3),
    soon: [...soon.values()].sort((a, b) => a.d - b.d).slice(0, 3).map(({ names, d, ...x }) => ({ ...x, name: names.join(', ') })) });
}
// „Wszedłem” i „Wyszedłem” z panelu dodatku → dziennik. Wpis czeka w dodatku, aż któraś karta aplikacji go odbierze i potwierdzi.
const XP_SETUP = { orb5: 'Wybicie z 5 min', orb5m: 'Wybicie z 5 min', orb15: 'Wybicie z 15 min', orb15d: 'Wybicie z 15 min', orb15d2: 'Wybicie z 15 min', orb30: 'Wybicie z 30 min', orb30s: 'Wybicie z 30 min',
  gap: 'Zamknięcie luki', noise: 'Wyjście z szumu', noise1r: 'Wyjście z szumu', noise1g: 'Wyjście z szumu', mom: 'Momentum dnia', emax: 'Przecięcie EMA', szum5: 'Szybkie 5 min', last5: 'Szybkie 5 min' };
function xpJournal(d) {
  const ok = v => Number.isFinite(v) && v > 0, all = jrLoad(), old = all.find(x => x.id === d.id);
  if (d.op === 'in' && !old && CFD_IDX[d.market] && ok(d.entry) && ok(d.stop) && d.entry !== d.stop && ok(d.t)) {
    const L = lots({ id: d.market }, Math.abs(d.entry - d.stop));
    all.push({ id: d.id, symbol: d.market, name: CFD_IDX[d.market], dir: d.dir > 0 ? 'long' : 'short', account: 'paper', date_in: tzDate(d.t, 'Europe/Warsaw'), time_in: hm(d.t),
      entry: d.entry, stop: d.stop, target: ok(d.target) ? d.target : null, qty: Math.round(Math.max(L.lot, L.ml) * L.pv * 100) / 100, fees: null, date_out: null, exit: null,
      setup: XP_SETUP[d.sid] || '', mistakes: [], note: 'Zapisane z dodatku przy XTB (konto demo). Wielkość pozycji to propozycja aplikacji, popraw ją, jeśli była inna.', sig: { s: d.sid, t: d.sigT } });
  } else if (d.op === 'out' && old && ok(d.exit) && ok(d.t)) { old.exit = d.exit; old.date_out = tzDate(d.t, 'Europe/Warsaw'); delete old.cmp; }
  else if (d.op === 'del' && old) all.splice(all.indexOf(old), 1);
  else return;
  jrSave(all);
  if (location.hash.startsWith('#/variants/dziennik')) route();
}
window.addEventListener('message', e => {
  const d = e.data;
  if (e.source !== window || e.origin !== location.origin || !d || d.type !== 'xtb-wpis' || !/^x[a-z0-9]{6,20}$/.test(d.id)) return;
  try { xpJournal(d); } catch { return; }                // bez potwierdzenia wpis zostaje w dodatku
  window.postMessage({ type: 'xtb-wpis-ok', key: d.key }, location.origin);
});
// strategie wybrane w Asystencie (domyślnie te na plusie w historii)
const asOn = m => new Set(asCfg()['s-' + m.id] || m.strategies.filter(s => (s.test?.avg_r ?? 0) >= 0.05).map(s => s.id));
// ostatnia świeca, na której strategia zamyka pozycję o czasie
const asCloseAt = (id, a, sessMin) => (id === 'gap' ? 55 : sessMin - a.bar_min);

function stopAssist() {
  if (!AS) return;
  xpSay({ id: AS.m.id, demo: AS.demo, state: 'off' });
  AS.stopped = true;
  try { AS.ws && AS.ws.close(); } catch { /* już zamknięte */ }
  clearInterval(AS.timer); clearInterval(AS.refresh);
  try { AS.lock && AS.lock.release(); } catch { /* brak blokady */ }
  AS = null;
}

function beep(up) {
  try {
    actx = actx || new (window.AudioContext || window.webkitAudioContext)();
    actx.resume();
    [0, 0.22].forEach((d, i) => {
      const o = actx.createOscillator(), g = actx.createGain();
      o.connect(g); g.connect(actx.destination);
      o.frequency.value = up ? (i ? 1175 : 880) : (i ? 440 : 660);
      g.gain.setValueAtTime(0.0001, actx.currentTime + d);
      g.gain.exponentialRampToValueAtTime(0.3, actx.currentTime + d + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, actx.currentTime + d + 0.2);
      o.start(actx.currentTime + d); o.stop(actx.currentTime + d + 0.22);
    });
  } catch { /* brak dźwięku w tej przeglądarce */ }
}
function asNotify(title, body, up) {
  beep(up);
  try { navigator.userActivation?.hasBeenActive !== false && navigator.vibrate && navigator.vibrate([200, 100, 200]); } catch { /* brak wibracji */ }
  try { if (window.Notification && Notification.permission === 'granted' && document.hidden) new Notification(title, { body, icon: 'icons/icon.svg', tag: title }); } catch { /* brak powiadomień */ }
}

const tzDate = (ms, tz) => new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(ms));
// najmniejsza pozycja w XTB (US500: 0,005 lota wg xtb.com, reszta 0,01)
const MIN_LOT = { US500: 0.005 };
const minLot = m => MIN_LOT[m.id] || 0.01;
const lots = (m, sd) => {
  const c = asCfg(), cap = +(c.capital || 1000), risk = +(c.risk || 1), pv = +(c['pv-' + m.id] || PT_VALUE[m.id] || 20);
  const ml = minLot(m), riskZl = cap * risk / 100, raw = riskZl / (sd * pv), lot = Math.floor(raw / ml + 1e-9) * ml;
  return { lot, riskZl, min: sd * pv * ml, ml, pv, cap };
};
// depozyt w XTB dla klienta detalicznego (ESMA): główne indeksy dźwignia 1:20 = 5% wartości, WIG20 1:10 = 10%
const MARGIN = { US100: 0.05, US30: 0.05, US500: 0.05, W20: 0.10 };
const marginZl = (m, lot, price, pv) => lot * price * pv * (MARGIN[m.id] || 0.1);

async function viewAssist(mid) {
  const c = await load('cfd.json');
  await loadFeatured();
  const m = pickMarket(c, mid);
  if (!m || !m.assist) { $view.innerHTML = '<p class="muted">Brak danych dla asystenta.</p>'; return; }
  const cfg = asCfg();
  const on = new Set(cfg['s-' + m.id] || m.strategies.filter(s => (s.test?.avg_r ?? 0) >= 0.05).map(s => s.id));
  const live = !!LIVE_SRC[m.id];
  const rep = await load(`replay/${m.id}.json`).catch(() => null);
  const pv = cfg['pv-' + m.id] || PT_VALUE[m.id];
  $view.innerHTML = `<div class="row spread"><h1 style="margin:0">🔔 Asystent zleceń CFD</h1><a class="btn" href="#/cfd/${m.id}">← Na żywo</a></div>
    ${MSEG(c, m.id, '#/asystent')}
    <p class="small">Asystent śledzi <b>${esc(m.name)}</b> (${esc(m.xtb)} w XTB) i liczy te same zasady, co strategie z zakładki Na żywo. Gdy wybrana strategia da sygnał, zagra dźwięk i pokaże gotowe zlecenie. <b>Zlecenie wpisuje się samodzielnie w XTB</b> – strona niczego nie kupuje.</p>
    <div class="card asin" id="asSrc">
      ${live ? `<div class="row"><b>Notowania na żywo</b><span class="small muted">z ETF-u ${LIVE_SRC[m.id]} przez Finnhub, przeliczone na punkty indeksu</span></div>
        <div class="row" style="margin-top:6px"><input id="asKey" type="password" placeholder="klucz API Finnhub" value="${esc(cfg.key || '')}" style="flex:1;min-width:180px" autocomplete="off">
          <button id="asGo" class="btn primary">▶ Włącz asystenta</button></div>
        <p class="small muted" style="margin:6px 0 0">Darmowy klucz: załóż konto na <a href="https://finnhub.io/register" target="_blank" rel="noopener">finnhub.io</a> i skopiuj „API key” z panelu. Klucz zostaje tylko w tej przeglądarce.</p>
        <div class="row small" style="margin-top:8px"><b>Ceny jak w XTB</b>
          <input id="asXtb" type="number" step="0.1" placeholder="cena ${esc(m.xtb)} z XTB teraz" style="width:170px">
          <button id="asXtbGo" class="btn">Dopasuj</button> <span id="asXtbInfo" class="muted"></span></div>`
    : `<p class="small" style="margin:0">Dla WIG20 nie ma darmowych notowań na żywo (GPW za darmo tylko z opóźnieniem ok. 15 min), więc tu działa tylko tryb próbny.</p>`}
      <div class="row" style="margin-top:8px"><button id="asDemo">🎬 Tryb próbny</button>
        ${rep && rep.sessions.length ? `<select id="asDay" class="trsel">${rep.sessions.slice().reverse().map(s => `<option value="${s.date}">${dmyy(s.date)}</option>`).join('')}</select>` : ''}
        <select id="asSpeed" class="trsel"><option value="2000">1 świeca / 2 s</option><option value="500">1 świeca / 0,5 s</option><option value="80">bardzo szybko</option></select></div>
    </div>
    <div id="asStat" class="why small" style="margin-top:10px">Asystent wyłączony. Włącz go albo uruchom tryb próbny.</div>
    <div id="asOrders"></div>
    <div id="kchart" class="chartbox pzchart" style="display:none"></div>
    <details class="card asin" style="margin-top:12px" ${isSmall() ? '' : 'open'}><summary><b>Ustawienia: strategie i wielkość pozycji</b></summary>
      <p class="small muted" style="margin:6px 0">Przy nazwie: średni wynik na zagranie w historii, po kosztach (liczba zagrań). Domyślnie włączone te na plusie.</p>
      <div class="chips as" id="asStrat">${m.strategies.map(s => `<label class="chip"><input type="checkbox" value="${s.id}" ${on.has(s.id) ? 'checked' : ''}>
        <i style="background:${CFD_COLOR[s.id]}"></i>${esc(s.name)} <span class="muted">${rr(s.test?.avg_r)} (${s.test?.n ?? 0})</span></label>`).join('')}</div>
      <div class="row small" style="margin-top:8px">Kapitał <input id="asCap" type="number" min="100" step="100" value="${cfg.capital || 1000}" style="width:90px"> zł ·
        ryzyko <input id="asRisk" type="number" min="0.1" max="5" step="0.1" value="${cfg.risk || 1}" style="width:60px"> % ·
        1 pkt przy 1 locie = <input id="asPv" type="number" min="0.1" step="0.1" value="${pv}" style="width:70px"> zł <span class="muted">(sprawdź w XTB: Specyfikacja instrumentu)</span></div>
      <div class="row small" style="margin-top:8px">Kopiowane ceny <select id="asSep" class="trsel"><option value=".">z kropką (28057.3)</option><option value="," ${cfg.sep === ',' ? 'selected' : ''}>z przecinkiem (28057,3)</option></select> <span class="muted">zmień, jeśli XTB nie przyjmuje wklejonej ceny</span></div>
    </details>
    <h2>Dziennik sygnałów</h2><div id="asLog"></div>
    <details class="card small" style="margin-top:12px"><summary><b>Jak to działa i na co uważać</b></summary>
      <p>Co 5 minut zamyka się świeca. Jeśli zasady strategii dają sygnał, asystent podaje zlecenie <b>po rynku</b> na początku następnej świecy – tak samo liczy bot w zakładce Na żywo. Stop i cel są podane jako <b>odległość w punktach</b>, bo cena ${esc(m.xtb)} w XTB różni się trochę od notowań indeksu. Wpisz je w XTB jako SL i TP w punktach.</p>
      <p>Strategie bez celu (np. „wyjście z szumu”) zamykasz ręcznie – asystent da znać dźwiękiem, kiedy. Wszystkie pozycje zamyka przed końcem sesji (bez swapów).</p>
      <p>Wynik w dzienniku to R po kosztach XTB (spread i poślizg). Twój prawdziwy wynik będzie inny, jeśli wejdziesz później lub po innej cenie. Notowania ETF-u mogą minimalnie różnić się od indeksu, więc rzadko sygnał może się nie zgadzać z botem.</p>
      <p class="muted">Najpierw kilka tygodni obserwuj sygnały w dzienniku, zanim użyjesz prawdziwych pieniędzy. Na CFD w XTB traci 78% rachunków detalicznych.</p>
    </details>`;

  const saveStrat = () => asSet({ ['s-' + m.id]: [...$view.querySelectorAll('#asStrat input:checked')].map(i => i.value) });
  $view.querySelectorAll('#asStrat input').forEach(i => i.onchange = () => { saveStrat(); if (AS) asEval(true); });
  for (const [id, k] of [['asCap', 'capital'], ['asRisk', 'risk'], ['asPv', 'pv-' + m.id]]) document.getElementById(id).onchange = e => { asSet({ [k]: +e.target.value }); if (AS) asEval(true); };
  document.getElementById('asSep').onchange = e => { asSet({ sep: e.target.value }); if (AS) asEval(true); };
  const go = document.getElementById('asGo');
  if (go) go.onclick = () => {
    if (go.dataset.on) { stopAssist(); asSet({ on: false }); asToggleUi(false); asStatus('Asystent wyłączony.'); return; }
    asLive(m, document.getElementById('asKey').value.trim());
  };
  if (go && cfg.on && cfg.key) asLive(m, cfg.key);      // był włączony – wznawiamy po powrocie na stronę
  document.getElementById('asDemo').onclick = () => {
    if (go && go.dataset.on) { asSet({ on: false }); asToggleUi(false); }
    const s = rep?.sessions.find(x => x.date === document.getElementById('asDay')?.value) || rep?.sessions.at(-1);
    if (s) asDemo(m, s, +document.getElementById('asSpeed').value);
  };
  asRenderLog();
  asResolveLog().then(asRenderLog);
  const xi = () => {
    const el = document.getElementById('asXtbInfo');
    if (!el) return;
    const o = asManual(m.id), b = asAuto(m.id);
    el.innerHTML = o ? `ręcznie: ${o.d > 0 ? '+' : ''}${num(o.d, 1)} pkt względem indeksu (ustawione ${hm(o.at)}) · <a href="#" id="asXtbOff">wróć do automatu</a>`
      : b ? `automatycznie: ${b.value > 0 ? '+' : ''}${num(b.value, 1)} pkt (kontrakt ${esc(b.from)} − indeks, ${hm(Date.parse(b.at))}). Jeśli XTB wciąż pokazuje inaczej, wpisz cenę ręcznie.`
      : 'wpisz cenę z XTB w trakcie sesji – wykres i poziomy pokażą się w cenach XTB';
    const off = document.getElementById('asXtbOff');
    if (off) off.onclick = e => { e.preventDefault(); asSet({ ['xtb-' + m.id]: null }); xi(); asRedraw(); };
  };
  const xb = document.getElementById('asXtbGo');
  if (xb) xb.onclick = () => {
    const v = +document.getElementById('asXtb').value, last = AS && !AS.demo && AS.ready && AS.bars.at(-1);
    if (!v || !last || !AS.lastTick || Date.now() - AS.lastTick > 120e3) {
      document.getElementById('asXtbInfo').innerHTML = '<span class="down">Najpierw włącz asystenta w trakcie sesji – potrzebna jest bieżąca cena indeksu.</span>'; return;
    }
    asSet({ ['xtb-' + m.id]: { d: Math.round((v - last[4]) * 10) / 10, at: Date.now() } });
    document.getElementById('asXtb').value = '';
    xi(); asRedraw();
  };
  xi();
}

function asRedraw() {
  if (!AS) return;
  if (chart && AS.bars.length) asChart(AS.m, AS.bars, AS.prev).then(() => asEval(true));
  else asEval(true);
}

// Ceny jak w XTB: CFD US100/US30 w XTB idzie za kontraktem terminowym, więc różni się od indeksu o prawie stałą kwotę.
// Po wpisaniu jednej ceny z XTB wszystko na ekranie jest przesunięte o tę różnicę (zasady strategii liczą się dalej na indeksie).
const asManual = mid => { const o = asCfg()['xtb-' + mid]; return o && Date.now() - o.at < 20 * 36e5 ? o : null; };
const asAuto = mid => { const b = BASIS[mid]; return b && Date.now() - Date.parse(b.at) < 4 * 864e5 ? b : null; };
const xtbOff = mid => { const o = asManual(mid); if (o) return o.d; const b = asAuto(mid); return b ? b.value : 0; };
const asOff = mid => (AS && AS.demo ? 0 : xtbOff(mid));
const D = (mid, x) => x == null ? x : x + asOff(mid);
const PX = mid => asOff(mid) ? 'XTB' : 'indeks';
function asStatus(html) { const el = document.getElementById('asStat'); if (el) el.innerHTML = html; }

async function asChart(m, bars, prevClose) {
  const el = document.getElementById('kchart');
  el.style.display = '';
  disposeChart();
  chart = klinecharts.init('kchart', { timezone: 'Europe/Warsaw' });
  window.appChart = chart;
  chart.setStyles('dark');
  chart.setStyles({ grid: { horizontal: { color: '#1e262f' }, vertical: { color: '#1e262f' } },
    candle: { bar: { upColor: '#26a69a', downColor: '#ef5350', upBorderColor: '#26a69a', downBorderColor: '#ef5350', upWickColor: '#26a69a', downWickColor: '#ef5350' } } });
  if (isSmall()) chart.setStyles({ candle: { tooltip: { showRule: 'none' } } });
  const f = x => D(m.id, x);
  const kb = bars.map(b => ({ timestamp: b[0], open: f(b[1]), high: f(b[2]), low: f(b[3]), close: f(b[4]), volume: 0 }));
  chart.setSymbol({ ticker: m.xtb, pricePrecision: 1 });
  chart.setPeriod({ type: 'minute', span: 5 });
  await new Promise(res => chart.setDataLoader({
    getBars: ({ type, callback }) => { callback(type === 'init' ? kb : [], false); res(); },
    subscribeBar: ({ callback }) => { if (AS) AS.feed = callback; },
  }));
  if (prevClose && kb.length) chart.createOverlay({ name: 'horizontalStraightLine', lock: true, styles: { line: { color: '#3a4652', style: 'dashed' } }, points: [{ timestamp: kb[0].timestamp, value: f(prevClose) }] });
  const a = m.assist, total = Assist.sessMinFor(a, Date.now()) / a.bar_min + 2;
  const w = el.clientWidth - 70, sp = Math.max(2, Math.min(18, w / total));
  chart.setBarSpace(sp);
  chart.setOffsetRightDistance(Math.max(10, (total - kb.length) * sp));
  if (AS) Object.assign(AS, { sp, total, shown: kb.length });
  window.addEventListener('resize', onResize);
}

function asStart(m, bars, openT, demo) {
  stopAssist();
  AS = { m, a: m.assist, bars, openT, demo, known: new Map(), drawn: new Set(), feed: null, stopped: false, prev: m.assist.prev_close };
  try { if (!demo && window.Notification && Notification.permission === 'default') Notification.requestPermission(); } catch { /* brak powiadomień */ }
  beep(true);       // odblokowanie dźwięku kliknięciem
  return AS;
}

// Ponowne liczenie sygnałów na obecnych świecach; dźwięk tylko przy nowym wejściu lub wyjściu.
function asEval(redraw) {
  if (!AS || !AS.bars.length) return;
  const { m, a, bars } = AS, n = bars.length;
  const now = AS.demo ? bars[n - 1][0] + 60e3 : Date.now();
  const nClosed = bars.filter(b => b[0] + a.bar_min * 60e3 <= now).length;
  const sessMin = Assist.sessMinFor(a, AS.openT);
  const on = asOn(m);
  const lastOff = Math.round((bars[n - 1][0] - AS.openT) / 60e3);
  const complete = now >= AS.openT + sessMin * 60e3;
  const trades = Assist.simulate(bars, AS.prev, a.sigma, a, { nClosed: complete ? n : nClosed, complete, openT: AS.openT }).filter(t => on.has(t.strategy));
  const sname = Object.fromEntries(m.strategies.map(s => [s.id, s.name]));
  for (const t of trades) {
    const key = `${t.strategy}|${t.entryT}`;
    const old = AS.known.get(key);
    t.fresh = t.entryI >= n - 1;
    t.final = t.exitI != null && (t.reason !== 'czas' || complete || t.exitI < nClosed);
    t.closeNow = !t.final && !Assist.SCALP.includes(t.strategy) && lastOff >= asCloseAt(t.strategy, a, sessMin);
    if (!old) {
      if (t.fresh) {
        if (!AS.demo) window.NOTIFY.cfdIn(m, m.strategies.find(s => s.id === t.strategy), t);
        else asNotify(`${t.dir > 0 ? '⬆ KUP' : '⬇ SPRZEDAJ'} ${m.xtb}`, `${sname[t.strategy]}: stop ${num(t.sd, 1)} pkt${t.target != null ? `, cel ${num(Math.abs(t.target - t.entry), 1)} pkt` : ''}`, t.dir > 0);
        if (!AS.demo) { asLogAdd(m, t); if (t.final) asLogClose(m, t); }
      }
    } else if (!old.final && t.final) {
      if (!AS.demo) window.NOTIFY.cfdOut(m, m.strategies.find(s => s.id === t.strategy), t, t.r);
      else if (t.reason !== 'czas' || !old.closeNow) asNotify(`${m.xtb}: ${t.reason === 'stop' ? 'stop loss' : t.reason === 'cel' ? 'cel osiągnięty' : 'zamknij pozycję'}`, `${sname[t.strategy]}: ${rr(t.r).replace(/<[^>]+>/g, '')}`, t.r >= 0);
      if (!AS.demo) asLogClose(m, t);
    } else if (t.closeNow && !old.closeNow && !AS.demo && t.strategy === 'gap') window.NOTIFY.cfdOut(m, m.strategies.find(s => s.id === t.strategy), { ...t, exitT: null, reason: 'czas' }, null);
    // koniec sesji: jeden wpis w dzwoneczku na rynek i dzień (ten sam klucz co przypomnienie 15 min przed końcem)
    else if (t.closeNow && !old.closeNow && !AS.demo) window.appNotify(`close|${m.id}|${new Intl.DateTimeFormat('en-CA', { timeZone: a.tz }).format(new Date(AS.openT))}`, `⏰ ${m.xtb}: zamknij pozycję`, `${sname[t.strategy]}: koniec sesji za ${a.bar_min} min – zamknij po rynku`, { href: `#/asystent/${m.id}` });
    else if (t.closeNow && !old.closeNow) asNotify(`${m.xtb}: zamknij pozycję`, `${sname[t.strategy]}: koniec czasu strategii – zamknij po rynku`, false);
    AS.known.set(key, { final: t.final, closeNow: t.closeNow });
  }
  xpSend(m, trades, { bars, now, f: x => D(m.id, x), tickAt: AS.lastTick, demo: AS.demo, eng: { prev: AS.prev, a, nClosed: complete ? n : nClosed, openT: AS.openT, complete } });
  asOrders(trades, sname, now);
  asDraw(trades, redraw);
}

// Przyciski przy sygnale: kopiowanie cen do okna zlecenia w XTB i wpis do dziennika. Zlecenie składa się samodzielnie w XTB.
const cpNum = x => (Math.round(x * 10) / 10).toFixed(1).replace('.', asCfg().sep === ',' ? ',' : '.');
const cpBtn = (label, v) => `<button type="button" class="cp" data-copy="${cpNum(v)}" aria-label="Kopiuj: ${label} ${cpNum(v)}"><span>${label}</span><b>${cpNum(v)}</b> ⧉</button>`;
// t: zagranie w cenach indeksu, f: przelicznik na ceny z ekranu (jak w XTB)
function orderBtns(m, t, f, jr = true) {
  const stop = t.strategy !== 'noise', L = lots(m, Math.abs(t.entry - t.stop)), e = x => Math.round(f(x) * 10) / 10;
  const d = { symbol: m.id, dir: t.dir > 0 ? 'long' : 'short', entry: e(t.entry), stop: e(t.stop), target: t.target != null ? e(t.target) : null,
    qty: Math.round(Math.max(L.lot, L.ml) * L.pv * 100) / 100, sig: { s: t.strategy, t: t.entry_t } };
  return `<div class="cps">${cpBtn('Wejście', f(t.entry))}${stop ? cpBtn('Stop', f(t.stop)) : ''}${t.target != null ? cpBtn('Cel', f(t.target)) : ''}${jr ? `<button type="button" class="cp" data-jr="${esc(JSON.stringify(d))}">📒 Do dziennika</button>` : ''}</div>`;
}
async function copyTxt(s) {
  try { await navigator.clipboard.writeText(s); return true; } catch { /* starsza przeglądarka albo brak zgody */ }
  const a = document.createElement('textarea');
  a.value = s; a.style.cssText = 'position:fixed;opacity:0'; document.body.append(a); a.select();
  let ok = false; try { ok = document.execCommand('copy'); } catch { /* bez kopiowania */ }
  a.remove(); return ok;
}
let cpTimer = null;
document.addEventListener('click', async e => {
  const b = e.target.closest && e.target.closest('[data-copy],[data-jr]');
  if (!b) return;
  if (b.dataset.jr) {
    const n = Date.now(), d = JSON.parse(b.dataset.jr);
    JR_DRAFT = { ...d, date_in: tzDate(n, 'Europe/Warsaw'), time_in: hm(n) };
    location.hash = '#/dziennik/nowe'; return;
  }
  const v = b.dataset.copy, ok = await copyTxt(v);
  let el = document.getElementById('cpMsg');
  if (!el) { el = document.createElement('div'); el.id = 'cpMsg'; el.setAttribute('role', 'status'); document.body.append(el); }
  el.textContent = ok ? `✓ Skopiowano ${v}` : `Nie udało się skopiować. Przepisz: ${v}`;
  el.classList.add('on'); clearTimeout(cpTimer); cpTimer = setTimeout(() => el.classList.remove('on'), 2200);
});
// Karty sygnałów odświeżają się co chwilę. Nie podmieniamy ich, gdy ktoś właśnie naciska przycisk – inaczej kliknięcie by przepadło.
let cpHold = 0;
document.addEventListener('pointerdown', e => { if (e.target.closest && e.target.closest('.cp')) cpHold = Date.now() + 1500; }, true);
document.addEventListener('click', () => { cpHold = 0; });
document.addEventListener('pointercancel', () => { cpHold = 0; });
const cpBusy = () => Date.now() < cpHold;

function asOrders(trades, sname, now) {
  if (cpBusy()) return;
  const el = document.getElementById('asOrders');
  if (!el || !AS) return;
  const { m } = AS;
  const open = trades.filter(t => !t.final), done = trades.filter(t => t.final);
  const card = t => {
    const L = lots(m, t.sd), buy = t.dir > 0, tp = t.target != null ? Math.abs(t.target - t.entry) : null;
    const size = L.lot >= L.ml ? `<b>${num(L.lot, 3).replace(/0$/, '')} lota</b> <span class="muted">(ryzyko ok. ${num(L.lot * t.sd * L.pv, 0)} zł)</span>`
      : `<span class="down">nawet ${num(L.ml, 3).replace(/0$/, '')} lota to ryzyko ok. ${num(L.min, 0)} zł – więcej niż ${num(L.riskZl, 0)} zł z ustawień</span>`;
    return `<div class="card asorder ${buy ? 'buy' : 'sell'}" data-key="${t.strategy}|${t.entryT}" style="border-left:5px solid ${CFD_COLOR[t.strategy]}">
      <div class="row spread"><span class="asdir">${t.fresh ? `${buy ? '⬆ KUP' : '⬇ SPRZEDAJ'} ${esc(m.xtb)} po rynku` : `${buy ? '⬆ long' : '⬇ short'} ${esc(m.xtb)} – pozycja trwa`}</span><span class="small muted">${esc(sname[t.strategy])} · ${hm(t.entryT)}</span></div>
      <div class="asgrid">
        ${t.strategy === 'noise' ? `<span>Stop loss</span><b>brak</b><span class="muted">ta wersja wychodzi tylko przy sprawdzeniu co 30 min (1 R = ${num(t.sd, 1)} pkt) – ze stopem gra „Szum + stop”</span>`
          : `<span>Stop loss</span><b>${num(t.sd, 1)} pkt</b><span class="muted">${PX(m.id)}: ${num(D(m.id, t.stop), 1)}</span>`}
        <span>Take profit</span><b>${tp != null ? `${num(tp, 1)} pkt` : 'bez TP'}</b><span class="muted">${tp != null ? `${PX(m.id)}: ${num(D(m.id, t.target), 1)}` : t.strategy.startsWith('noise') ? 'zamkniesz, gdy cena wróci do szumu – dam znać' : 'zamkniesz o czasie – dam znać'}</span>
        <span>Wielkość</span>${size}<span></span>
      </div>
      ${orderBtns(m, { ...t, entry_t: t.entryT }, x => D(m.id, x), !AS.demo)}
      ${(() => { const lot = Math.max(L.lot, L.ml), dep = marginZl(m, lot, t.entry, L.pv), sh = dep / L.cap * 100;
        return sh >= 30 ? `<div class="why ${sh >= 80 ? 'down' : ''}">💰 Depozyt w XTB ok. <b>${num(dep, 0)} zł</b> za ${num(lot, 3).replace(/0$/, "")} lota (dźwignia 1:${Math.round(1 / (MARGIN[m.id] || 0.1))}) – to ${num(sh, 0)}% kapitału ${num(L.cap, 0)} zł.${sh >= 100 ? ' Za mało środków na tę pozycję.' : ' Mały stop = duża pozycja, więc niewielki ruch przeciw zjada dużą część konta.'}</div>` : ''; })()}
      ${!t.final && !t.closeNow ? `<div class="small muted">⏱ pozycja trwa ${minTxt(((AS.demo ? AS.bars[AS.bars.length - 1][0] + AS.a.bar_min * 60e3 : now) - t.entryT) / 60e3)}</div>` : ''}
      ${t.closeNow ? '<div class="why down">⏰ Czas strategii mija – zamknij pozycję po rynku.</div>' : !t.fresh ? `<div class="small muted">Sygnał z ${hm(t.entryT)} (wejście po ${num(D(m.id, t.entry), 1)}). Wg zasad pozycja wciąż trwa, teraz ${rr(t.unrealR)} – wejście teraz byłoby po innej cenie.</div>` : '<div class="small up">Nowy sygnał – wpisz zlecenie teraz.</div>'}
    </div>`;
  };
  el.innerHTML = (open.length ? open.map(card).join('') : `<div class="card small muted" style="margin-top:10px">Brak otwartych sygnałów. Asystent czeka – zagra dźwięk, gdy coś się pojawi.</div>`)
    + (done.length ? `<div class="small" style="margin-top:8px"><b>Dziś zakończone:</b> ${done.map(t => `${esc(sname[t.strategy])} ${t.dir > 0 ? '⬆' : '⬇'} ${hm(t.entryT)}→${hm(t.exitT)} ${esc(t.reason)} ${rr(t.r)}`).join(' · ')}</div>` : '');
  void now;
}

// Poziomy strategii włączonych w asystencie (najwyżej trzy rodzaje, w kolejności z levels.js). Tylko gdy coś się zmieniło.
function asLevels(asOn) {
  if (!window.Levels || !AS.bars.length) return;
  const s = lvSession(AS.a, { bars: AS.bars, prev: AS.prev, sigma: AS.a.sigma, openT: AS.openT, complete: false, now: AS.demo ? 0 : Date.now() });
  const fams = Levels.families(asOn).filter(f => f !== 'ema').slice(0, 3), groups = Levels.build(asOn, s, fams), off = D(AS.m.id, 0);
  const key = JSON.stringify([groups, off]);
  if (chart.__lvKey === key) return;
  chart.__lvKey = key;
  chart.removeOverlay({ groupId: 'aslv' });
  lvDraw('aslv', groups, s, off, id => CFD_COLOR[id]);
  lvFit(Levels.fit(new Set([...asOn].filter(id => fams.includes(Levels.FAM[id]))), s), off);
}

function asDraw(trades, redraw) {
  if (!chart || !AS) return;
  if (redraw) { chart.removeOverlay({ groupId: 'as' }); AS.drawn.clear(); }
  const asOn = new Set(asCfg()['s-' + AS.m.id] || AS.m.strategies.filter(x => (x.test?.avg_r ?? 0) >= 0.05).map(x => x.id));
  asLevels(asOn);
  for (const t of trades) {
    const col = CFD_COLOR[t.strategy], st = { text: { backgroundColor: col, borderColor: col }, line: { color: col } };
    const k1 = `e|${t.strategy}|${t.entryT}`, k2 = `x|${t.strategy}|${t.entryT}`;
    if (!AS.drawn.has(k1)) {
      AS.drawn.add(k1);
      chart.createOverlay({ name: 'simpleAnnotation', groupId: 'as', lock: true, extendData: `${t.dir > 0 ? '⬆' : '⬇'}`, styles: st, points: [{ timestamp: t.entryT, value: D(AS.m.id, t.entry) }] });
    }
    if (t.final && !AS.drawn.has(k2)) {
      AS.drawn.add(k2);
      chart.createOverlay({ name: 'segment', groupId: 'as', lock: true, styles: { line: { color: col, size: 2 } }, points: [{ timestamp: t.entryT, value: D(AS.m.id, t.entry) }, { timestamp: t.exitT, value: D(AS.m.id, t.exit) }] });
      chart.createOverlay({ name: 'simpleAnnotation', groupId: 'as', lock: true, extendData: `${t.r >= 0 ? '+' : ''}${num(t.r, 1)} R`, styles: st, points: [{ timestamp: t.exitT, value: D(AS.m.id, t.exit) }] });
    }
  }
}

function asPush(bar) {
  if (!AS) return;
  const f = x => D(AS.m.id, x);
  AS.feed && AS.feed({ timestamp: bar[0], open: f(bar[1]), high: f(bar[2]), low: f(bar[3]), close: f(bar[4]), volume: 0 });
  if (chart && AS.sp && AS.bars.length !== AS.shown) {          // cała sesja na ekranie: przesuwamy „teraz” w prawo
    AS.shown = AS.bars.length;
    chart.setOffsetRightDistance(Math.max(10, (AS.total - AS.shown) * AS.sp));
    chart.scrollToRealTime();
  }
}

// Tryb próbny: zapisana sesja świeca po świecy, z tymi samymi dźwiękami i zleceniami (bez zapisu do dziennika).
async function asDemo(m, s, ms) {
  const openT = Assist.sessionOpen(s.bars[0][0], m.assist.tz, m.assist.open);
  const A = asStart(m, [s.bars[0].slice(0, 5)], openT, true);
  A.prev = s.prev_close;
  const a0 = m.assist;
  A.a = { ...a0, sigma: s.sigma || {} };
  await asChart(m, A.bars, s.prev_close);
  let i = 1;
  const step = () => {
    if (!AS || AS !== A) return;
    if (i >= s.bars.length) { clearInterval(A.timer); asStatus(`🎬 Tryb próbny: koniec sesji z ${dmyy(s.date)}. Wyniki strategii są na wykresie.`); return; }
    const b = s.bars[i++].slice(0, 5);
    A.bars.push(b); asPush(b);
    asStatus(`🎬 Tryb próbny: sesja z ${dmyy(s.date)}, ${hm(b[0])} (świeca ${i}/${s.bars.length}). Sygnały pojawiają się tak, jak na żywo.`);
    asEval(false);
  };
  A.timer = setInterval(step, ms);
  asStatus(`🎬 Tryb próbny: sesja z ${dmyy(s.date)} startuje.`);
  asEval(false);
}

// Najbliższa sesja (otwarcie i zamknięcie w UTC ms) od chwili `now`: dziś, jeśli jeszcze trwa, inaczej następny dzień roboczy.
// Święta giełdowe nie są znane – wtedy asystent po prostu czeka bez notowań.
function asNextSession(now, a) {
  const wd = ms => new Intl.DateTimeFormat('en-US', { timeZone: a.tz, weekday: 'short' }).format(new Date(ms));
  for (let d = 0; d < 8; d++) {
    const ref = now + d * 864e5;
    if (['Sat', 'Sun'].includes(wd(ref))) continue;
    const openT = Assist.sessionOpen(ref, a.tz, a.open), closeT = openT + Assist.sessMinFor(a, openT) * 60e3;
    if (now < closeT) return { openT, closeT, date: tzDate(openT, a.tz) };
  }
  return null;
}
const asWhen = ms => new Date(ms).toLocaleString('pl-PL', { weekday: 'long', day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Warsaw' });

// Na żywo: transakcje ETF-u z Finnhub (WebSocket), przeliczone na punkty indeksu, sklejane w świece 5-min.
// Włącznik: asystent czeka w gotowości na najbliższą sesję i sam przechodzi na kolejne, dopóki strona jest otwarta.
async function asLive(m, key) {
  if (!key) { asStatus('<span class="down">Wpisz klucz API Finnhub.</span>'); return; }
  const sym = LIVE_SRC[m.id];
  asStatus('Łączę z Finnhub…');
  const quote = () => fetch(`https://finnhub.io/api/v1/quote?symbol=${sym}&token=${encodeURIComponent(key)}`)
    .then(r => r.ok ? r.json() : Promise.reject(new Error(r.status)));
  let q0;
  try { q0 = await quote(); } catch (e) { asStatus(`<span class="down">Finnhub nie odpowiada (${esc(e.message)}). Sprawdź klucz.</span>`); asToggleUi(false); return; }
  if (!q0 || !q0.pc) { asStatus('<span class="down">Finnhub nie zwrócił notowań – sprawdź klucz.</span>'); asToggleUi(false); return; }
  asSet({ key, on: true });
  window.NOTIFY.start();
  asToggleUi(true);
  const A = asStart(m, [], 0, false);
  A.sym = sym; A.sess = null; A.ready = false; A.pending = [];
  document.getElementById('kchart').style.display = 'none';
  try { A.lock = await navigator.wakeLock?.request('screen'); } catch { /* bez blokady ekranu */ }

  // Przygotowanie sesji tuż przed otwarciem: świeże parametry (wczorajsze zamknięcie, szum) i przelicznik ETF → indeks.
  const prepare = async () => {
    A.preparing = true;
    try {
      delete cache['cfd.json'];
      const c2 = await load('cfd.json').catch(() => null);
      const m2 = (c2 && c2.markets.find(x => x.id === m.id)) || m;
      const t = m2.today && m2.today.date === A.sess.date ? m2.today : null;
      const q = await quote().catch(() => null);
      A.a = m2.assist; A.m = { ...m, ...m2 };
      A.prev = t ? t.prev_close : m2.assist.prev_close;
      // w trakcie sesji „pc” to wczorajsze zamknięcie ETF-u; przed otwarciem jeszcze może być przedwczorajsze
      const pc = q && (Date.now() >= A.sess.openT ? q.pc : q.c);
      if (!pc) return;
      A.k = Assist.scaleOf(A.a, A.prev, pc);
      A.openT = A.sess.openT;
      // świece zapisane wcześniej w tej przeglądarce (np. przed odświeżeniem strony) uzupełniają te z eksportu
      A.bars = Assist.mergeBars(t ? t.bars : [], asSaved(m.id, A.sess.date)).filter(b => b[0] >= A.openT);
      A.known.clear(); A.drawn.clear(); A.hole = null; A.lastTick = null;
      if (A.bars.length) await asChart(A.m, A.bars, A.prev);
      else { disposeChart(); document.getElementById('kchart').style.display = 'none'; }
      A.ready = true;
      const p = A.pending; A.pending = [];
      if (p.length) await onTrades(p);
      asEval(true);
    } finally { A.preparing = false; }
  };
  const onTrades = async data => {
    if (!A.ready) { A.pending.push(...data); return; }
    const a = A.a;
    let changed = false;
    for (const x of data) {
      if (x.t < A.sess.openT || x.t >= A.sess.closeT) continue;
      const px = Math.round(x.p * A.k * 100) / 100, last = A.bars.at(-1);
      if (last && x.t < last[0]) continue;
      if (!last && x.t - A.openT > 60e3) A.hole = x.t;               // włączony po otwarciu, bez świec z eksportu
      if (last && x.t >= last[0] + 2 * a.bar_min * 60e3) A.hole = A.hole || x.t;
      Assist.addTick(A.bars, x.t, px, A.openT, a.bar_min);
      A.lastTick = Date.now(); changed = true;
    }
    if (!changed) return;
    if (!A.savedAt || Date.now() - A.savedAt > 10e3) { A.savedAt = Date.now(); asSaveBars(m.id, A.sess.date, A.bars); }
    if (!chart) await asChart(A.m, A.bars, A.prev);
    else asPush(A.bars.at(-1));
    asEval(false);
  };
  const msg = () => {
    const n = Date.now(), s = A.sess;
    // po odświeżeniu strony przeglądarka blokuje dźwięk do pierwszego kliknięcia
    const mute = actx && actx.state === 'running' ? '' : ' <span class="down">🔇 Dźwięk zablokowany: kliknij raz w tę stronę, a potem możesz przejść na inną kartę.</span>';
    if (!s) return 'Szukam najbliższej sesji…';
    if (n < s.openT) return `${A.cfd ? `CFD teraz (OANDA, prawie jak w XTB): <b>${num(A.cfd, 1)}</b> · ` : ''}⏳ <b>Asystent w gotowości.</b> Najbliższa sesja ${esc(m.name)}: <b>${asWhen(s.openT)}</b>. Zostaw tę stronę otwartą z włączonym dźwiękiem – o otwarciu sam zacznie liczyć sygnały.${mute}`;
    if (!A.ready) return 'Sesja się zaczyna – pobieram parametry…';
    const last = A.bars.at(-1);
    const gap = last ? Math.round((n - last[0]) / 60e3) : null;
    return `🟢 Na żywo: ${esc(sym)} → ${esc(m.xtb)}, ostatnia cena${asOff(m.id) ? ' (jak w XTB)' : ''} <b>${last ? num(D(m.id, last[4]), 1) : '–'}</b>${A.lastTick ? ` (${Math.round((n - A.lastTick) / 1000)} s temu)` : ' · czekam na pierwsze notowania'}`
      + (A.cfd ? ` · CFD (OANDA, jak w XTB): <b>${num(A.cfd, 1)}</b>` : '')
      + (gap != null && gap > 2 * A.a.bar_min ? ` · <span class="down">brak danych od ${gap} min</span>` : '')
      + (A.hole ? ` · <span class="muted">luka w danych przed włączeniem – sygnały do ${hm(A.hole)} mogą się różnić od bota</span>` : '')
      + mute;
  };
  const tick = async () => {
    if (AS !== A) return;
    const n = Date.now();
    if (!A.sess || n >= A.sess.closeT + 60e3) {            // pierwsze uruchomienie albo koniec sesji → następna
      if (A.sess && A.ready) { asEval(false); }
      A.sess = asNextSession(n, m.assist); A.ready = false; A.pending = [];
    }
    if (A.sess && !A.ready && !A.preparing && n >= A.sess.openT - 60e3) await prepare();
    asStatus(msg());
    if (A.ready) asEval(false);
    if (A.sess && n < A.sess.openT) xpWait(m, A.sess.openT); else if (!A.bars.length) xpWait(m, null);
  };
  let ws;
  const connect = () => {
    ws = A.ws = window.NOTIFY.socket(key);
    ws.onopen = () => { ws.send(JSON.stringify({ type: 'subscribe', symbol: sym })); if (CFD_SRC[m.id]) ws.send(JSON.stringify({ type: 'subscribe', symbol: CFD_SRC[m.id] })); };
    ws.onmessage = ev => {
      let d; try { d = JSON.parse(ev.data); } catch { return; }
      if (d.type === 'error') { asStatus(`<span class="down">Finnhub: ${esc(d.msg)}</span>`); return; }
      if (d.type !== 'trade' || !d.data) return;
      const cf = d.data.filter(x => x.s === CFD_SRC[m.id]);
      if (cf.length) A.cfd = cf.at(-1).p;
      const st = d.data.filter(x => x.s === sym);
      if (st.length && A.sess) onTrades(st);
    };
    ws.onclose = () => { if (!A.stopped && AS === A) setTimeout(() => { if (!A.stopped && AS === A) connect(); }, 5000); };
  };
  connect();
  A.timer = setInterval(tick, 2000);
  // co 5 min świece z eksportu (indeks) zastępują sklejone w przeglądarce i uzupełniają dziury sprzed włączenia
  A.refresh = setInterval(async () => {
    if (AS !== A || !A.ready) return;
    const off = asOff(m.id);
    delete cache['cfd.json'];
    const c2 = await load('cfd.json').catch(() => null);
    const m2 = c2 && c2.markets.find(x => x.id === m.id);
    if (!m2 || !m2.today || m2.today.date !== A.sess.date) return;
    const k = Assist.scaleOf(m2.assist, 0, 0) || A.k, had = JSON.stringify(A.bars);
    A.bars = Assist.mergeBars(m2.today.bars, A.bars, k / A.k).filter(b => b[0] >= A.openT); A.k = k;
    if (JSON.stringify(A.bars) === had && asOff(m.id) === off) return;      // przesunięcie na ceny XTB też się zmienia
    await asChart(A.m, A.bars, A.prev);
    asEval(true);
  }, 5 * 60e3);
  await tick();
}

// Świece bieżącej sesji w przeglądarce: po odświeżeniu strony wykres i sygnały wracają, zamiast liczyć się od zera.
// as-bars2: od 28.12.2026 ceny są odsiewane, a stare zapisy (as-bars) mogły mieć w środku błędną świecę.
function asSaveBars(mid, date, bars) {
  try { localStorage.setItem('as-bars2-' + mid, JSON.stringify({ date, bars })); } catch { /* brak miejsca */ }
}
function asSaved(mid, date) {
  try { const s = JSON.parse(localStorage.getItem('as-bars2-' + mid) || 'null'); return s && s.date === date ? s.bars : []; } catch { return []; }
}

function asToggleUi(on) {
  const b = document.getElementById('asGo');
  if (!b) return;
  b.textContent = on ? '⏹ Wyłącz asystenta' : '▶ Włącz asystenta';
  b.classList.toggle('on', on);
  b.dataset.on = on ? '1' : '';
}

function asLogAdd(m, t) {
  const l = asLog(), id = `${m.id}|${t.strategy}|${t.entryT}`;
  if (l.some(x => x.id === id)) return;
  l.push({ id, mid: m.id, date: tzDate(t.entryT, m.assist.tz), strategy: t.strategy, dir: t.dir, entryT: t.entryT, entry: t.entry, sd: t.sd,
    stop: t.stop, target: t.target, exitT: null, exit: null, r: null, reason: null, executed: false });
  asLogSave(l); asRenderLog();
}
function asLogClose(m, t) {
  const l = asLog(), x = l.find(y => y.id === `${m.id}|${t.strategy}|${t.entryT}`);
  if (!x) return;
  Object.assign(x, { exitT: t.exitT, exit: t.exit, r: t.r, reason: t.reason });
  asLogSave(l); asRenderLog();
}
// Sygnały bez wyniku (np. strona zamknięta w trakcie) – wynik z archiwum sesji bota, jeśli jest to samo zagranie.
async function asResolveLog() {
  const l = asLog(), todo = l.filter(x => x.r == null && Date.now() - x.entryT > 8 * 36e5);
  if (!todo.length) return;
  for (const mid of new Set(todo.map(x => x.mid))) {
    const ss = await load(`sessions/${mid}.json`).catch(() => []);
    for (const x of todo.filter(y => y.mid === mid)) {
      const s = ss.find(y => y.date === x.date);
      const b = s && (s.trades || []).find(y => y.strategy === x.strategy && y.dir === x.dir && Math.abs(y.entry_t - x.entryT) <= 10 * 60e3);
      if (b && b.r != null) Object.assign(x, { exitT: b.exit_t, exit: b.exit, r: b.r, reason: b.reason, from_bot: true });
      else if (s) x.reason = 'brak wyniku';
    }
  }
  asLogSave(l);
}
function asRenderLog() {
  const el = document.getElementById('asLog');
  if (!el) return;
  const l = asLog().slice().reverse();
  if (!l.length) { el.innerHTML = '<p class="small muted">Tu zapiszą się sygnały z trybu na żywo: kiedy, w którą stronę i jaki byłby wynik po kosztach. Zaznacz, które zlecenia trafiły naprawdę do XTB.</p>'; return; }
  const sum = xs => { const d = xs.filter(x => x.r != null); return d.length ? `${d.length} zamkniętych · trafione ${Math.round(d.filter(x => x.r > 0).length / d.length * 100)}% · razem ${rr(d.reduce((s, x) => s + x.r, 0))}` : 'jeszcze bez wyników'; };
  const ex = l.filter(x => x.executed);
  el.innerHTML = `<p class="small">Wszystkie sygnały: ${sum(l)}${ex.length ? ` · <b>złożone w XTB</b>: ${sum(ex)}` : ''}</p>
    <div class="tablewrap"><table class="sortable"><thead><tr><th>Data</th><th>Rynek</th><th>Strategia</th><th>Kierunek</th><th class="num">Stop</th><th class="num">Wynik</th><th>W XTB</th></tr></thead><tbody>
    ${l.map(x => `<tr><td>${dmy(x.date)} ${hm(x.entryT)}</td><td>${esc(x.mid)}</td><td><i class="dot" style="background:${CFD_COLOR[x.strategy]}"></i>${esc(x.strategy)}</td>
      <td>${x.dir > 0 ? '⬆ long' : '⬇ short'}</td><td class="num">${num(x.sd, 1)} pkt</td>
      <td class="num">${x.r != null ? `${rr(x.r)} <span class="small muted">${esc(x.reason || '')}</span>` : `<span class="muted">${esc(x.reason || 'w grze')}</span>`}</td>
      <td><input type="checkbox" data-id="${esc(x.id)}" ${x.executed ? 'checked' : ''} aria-label="złożone w XTB"></td></tr>`).join('')}
    </tbody></table></div>`;
  el.querySelectorAll('input[type=checkbox]').forEach(i => i.onchange = () => {
    const all = asLog(), x = all.find(y => y.id === i.dataset.id);
    if (x) { x.executed = i.checked; asLogSave(all); asRenderLog(); }
  });
}

// --- Na żywo co do sekundy: notowania z Finnhub (ten sam klucz co w Asystencie), sygnały liczone w przeglądarce ---------
let LV = null;
function stopLive() {
  if (!LV) return;
  xpSay({ id: LV.m.id, state: 'off' });
  LV.stopped = true;
  try { LV.ws && LV.ws.close(); } catch { /* zamknięte */ }
  clearInterval(LV.timer);
  LV = null;
}

// Poza sesją: tylko bieżąca cena CFD (jeśli Finnhub ją daje), bez sygnałów – strategie grają w godzinach sesji.
function cfdTicker(m, key, info) {
  const sym = CFD_SRC[m.id];
  if (!sym || LV) return;
  const L = LV = { m, ticker: true, bars: [], trades: [] };
  const base = info.innerHTML;
  const connect = () => {
    const ws = L.ws = window.NOTIFY.socket(key);
    ws.onopen = () => ws.send(JSON.stringify({ type: 'subscribe', symbol: sym }));
    ws.onmessage = ev => {
      let d; try { d = JSON.parse(ev.data); } catch { return; }
      if (d.type !== 'trade' || !d.data || LV !== L) return;
      const x = d.data.filter(y => y.s === sym).at(-1);
      if (x) info.innerHTML = `${base} · <span class="up">● CFD na żywo</span> (OANDA, prawie jak w XTB): <b>${num(x.p, 1)}</b> · ${new Date(x.t).toLocaleTimeString('pl-PL', { timeZone: 'Europe/Warsaw' })}`;
    };
    ws.onclose = () => { if (!L.stopped && LV === L) setTimeout(() => { if (!L.stopped && LV === L) connect(); }, 5000); };
  };
  connect();
  // o otwarciu sesji przechodzimy na pełny tryb na żywo (wykres i sygnały)
  const next = m.assist && asNextSession(Date.now(), m.assist);
  if (next) xpWait(m, next.openT);
  L.timer = setInterval(() => {
    if (LV !== L || !next) return;
    if (Date.now() >= next.openT + 30e3) { stopLive(); route(); } else xpWait(m, next.openT);
  }, 30e3);
}

async function cfdLive(m, t0) {
  const info = document.getElementById('cfdLiveInfo');
  const sym = LIVE_SRC[m.id], a = m.assist, key = asCfg().key;
  if (!sym || !a || !info) return;
  if (!key) { info.innerHTML = `· odświeżane co ~15 min · <a href="#/asystent/${m.id}">co do sekundy: dodaj darmowy klucz Finnhub</a>`; return; }
  const now = Date.now(), s = asNextSession(now, a);
  if (!s || now < s.openT || (t0 && t0.date === s.date && t0.complete)) { cfdTicker(m, key, info); return; }   // poza sesją: sama cena CFD
  let q = null;
  try { q = await fetch(`https://finnhub.io/api/v1/quote?symbol=${sym}&token=${encodeURIComponent(key)}`).then(r => r.ok ? r.json() : null); } catch { /* bez sieci */ }
  if (!q || !q.pc) { info.textContent = '· Finnhub nie odpowiada – dane co ~15 min'; return; }
  if (!location.hash.startsWith('#/cfd') || LV) return;               // użytkownik zdążył przejść gdzie indziej
  const today = t0 && t0.date === s.date ? t0 : null;
  const prev = today ? today.prev_close : a.prev_close;
  const bars = Assist.mergeBars(today ? today.bars : [], asSaved(m.id, s.date)).filter(b => b[0] >= s.openT);
  const L = LV = { m, bars, openT: s.openT, closeT: s.closeT, date: s.date, prev, k: Assist.scaleOf(a, prev, q.pc), feed: null, trades: [] };
  // świece 1-min: z serwera (L.srv1) i z transakcji ETF-u zebranych we wspólnym połączeniu (NOTIFY.minutes)
  const minutes = () => { L.m1 = Assist.minuteBars(L.srv1 && L.srv1.days[L.date], window.NOTIFY.minutes(sym), L.k, L.openT, L.closeT); return L.m1; };
  const mount = () => (L.mounting ||= mountNow().finally(() => { L.mounting = null; }));   // nie dwa naraz: notowania przychodzą też w trakcie
  const mountNow = async () => {
    if (tf1() && !L.srv1) L.srv1 = await loadM1(m.id);
    if (LV !== L) return;
    const m1 = tf1() ? minutes() : [];
    if (!m1.length && !L.bars.length) { m1Note(m.id, null, [], true); return; }
    const ph = document.getElementById('cfdNoChart');
    if (ph) ph.outerHTML = '<div id="kchart" class="chartbox pzchart"></div>';
    await mountCfdChart({ ...m, today: { date: L.date, prev_close: prev, bars: L.bars, trades: L.trades, ema_seed: today?.ema_seed || (a.ema && a.ema.nd >= 3 ? a.ema : null) }, m1: m1.length ? m1 : null });
    L.fed = 0; L.mounted = true;
    cfdFocusTap(); m1Note(m.id, L.srv1, m1, true);
  };
  L.remount = async () => { await L.mounting; await mount(); if (LV === L) cfdFocus(CFD_FOCUS, true); };
  if (bars.length) await mount(); else xpWait(m, null);
  const sname = Object.fromEntries(m.strategies.map(x => [x.id, x]));
  const update = () => {
    if (LV !== L || !L.bars.length) return;
    const n = Date.now(), nb = L.bars.length;
    const complete = n >= L.closeT;
    const nClosed = L.bars.filter(b => b[0] + a.bar_min * 60e3 <= n).length;
    const raw = Assist.simulate(L.bars, prev, a.sigma, a, { nClosed: complete ? nb : nClosed, complete, openT: L.openT });
    const cur = L.bars[nb - 1][4], sessMin = Assist.sessMinFor(a, L.openT), lastOff = (L.bars[nb - 1][0] - L.openT) / 60e3;
    for (const x of raw) {
      x.final = x.exitI != null && (x.reason !== 'czas' || complete || x.exitI < nClosed);
      x.closeNow = !x.final && !Assist.SCALP.includes(x.strategy) && lastOff >= asCloseAt(x.strategy, a, sessMin);
    }
    xpSend(m, raw, { bars: L.bars, now: n, f: x => x + xtbOff(m.id), tickAt: L.lastTick, eng: { prev, a, nClosed: complete ? nb : nClosed, openT: L.openT, complete } });
    L.trades = raw.map(x => {
      const final = x.final;
      return { strategy: x.strategy, dir: x.dir, entry_t: x.entryT, entry: x.entry, stop: x.stop, target: x.target,
        exit_t: final ? x.exitT : null, exit: final ? x.exit : null, reason: x.reason, r: final ? x.r : null, pnl: null, open: !final,
        notes: { now: cur, unreal_r: Math.round(((x.dir * (cur - x.entry)) / x.sd) * 100) / 100, unreal_pnl: null } };
    });
    const tt = { complete, trades: L.trades };
    if (!cpBusy()) document.querySelectorAll('.cfdtoday[data-s]').forEach(el => { const st = sname[el.dataset.s]; if (st) el.innerHTML = cfdToday(st, tt, m.assist, m); });
    if (chart) cfdDrawTrades(m, L.trades);
    const stEl = document.getElementById('cfdState');
    if (stEl) stEl.textContent = `${complete ? '⚪ sesja zamknięta' : '🟢 sesja trwa'} · dzisiaj ${dmyy(L.date)}, dane do ${hm(n)}`;
    info.innerHTML = complete ? '· sesja zakończona' : `· <span class="up">● na żywo co do sekundy</span> (${esc(sym)} → ${esc(m.xtb)}), ostatnia cena${NZOFF ? ' (jak w XTB)' : ''} <b>${num(NZ(cur), 1)}</b>${L.lastTick ? `, ${Math.round((n - L.lastTick) / 1000)} s temu` : ''}${L.cfd ? ` · CFD (OANDA, jak w XTB): <b>${num(L.cfd, 1)}</b>` : ''}`;
  };
  const connect = () => {
    const ws = L.ws = window.NOTIFY.socket(key);
    ws.onopen = () => { ws.send(JSON.stringify({ type: 'subscribe', symbol: sym })); if (CFD_SRC[m.id]) ws.send(JSON.stringify({ type: 'subscribe', symbol: CFD_SRC[m.id] })); };
    ws.onmessage = async ev => {
      let d; try { d = JSON.parse(ev.data); } catch { return; }
      if (d.type !== 'trade' || !d.data || LV !== L) return;
      const cf = d.data.filter(x => x.s === CFD_SRC[m.id]);
      if (cf.length) L.cfd = cf.at(-1).p;
      let added = false, changed = false;
      for (const x of d.data.filter(y => y.s === sym)) {
        if (x.t < L.openT || x.t >= L.closeT) continue;
        const last = L.bars.at(-1);
        if (last && x.t < last[0]) continue;
        const n0 = L.bars.length;
        Assist.addTick(L.bars, x.t, Math.round(x.p * L.k * 100) / 100, L.openT, a.bar_min);
        added = added || L.bars.length > n0; changed = true; L.lastTick = Date.now();
      }
      if (!changed) return;
      if (!L.savedAt || Date.now() - L.savedAt > 10e3) { L.savedAt = Date.now(); asSaveBars(m.id, L.date, L.bars); }
      if (!L.mounted || L.mounting) await mount();
      else {
        const one = chart && chart.__m1, src = one ? minutes() : L.bars;
        if (tf1() && !one && minutes().length) { await L.remount(); return; }      // pierwsza świeca 1-min tej sesji
        // wszystkie świece od ostatnio podanej: paczka notowań może domknąć jedną minutę i zacząć następną
        for (const b of L.fed ? src.filter(b => b[0] >= L.fed) : src.slice(-1)) {
          L.feed && L.feed({ timestamp: b[0], open: NZ(b[1]), high: NZ(b[2]), low: NZ(b[3]), close: NZ(b[4]), volume: 0 });
          L.fed = b[0];
        }
        if (added && chart && L.space) chart.setOffsetRightDistance(Math.max(10, (L.total - L.bars.length) * L.space));
      }
      if (!L.lastUi || Date.now() - L.lastUi > 500) { L.lastUi = Date.now(); update(); }
    };
    ws.onclose = () => { if (!L.stopped && LV === L) setTimeout(() => { if (!L.stopped && LV === L) connect(); }, 5000); };
  };
  // nowy eksport (co ~15 min): świece indeksu z serwera zastępują sklejone w przeglądarce, więc ewentualny błąd sam znika
  L.heal = async () => {
    const c2 = await load('cfd.json').catch(() => null), m2 = c2 && c2.markets.find(x => x.id === m.id);
    if (LV !== L || !m2 || !m2.today || m2.today.date !== L.date) return;
    const k = Assist.scaleOf(m2.assist, 0, 0) || L.k, had = JSON.stringify(L.bars);
    L.bars = Assist.mergeBars(m2.today.bars, L.bars, k / L.k).filter(b => b[0] >= L.openT); L.k = k;
    const old1 = L.srv1;
    if (tf1()) L.srv1 = await loadM1(m.id) || old1; else L.srv1 = null;       // cache jest czyszczony przy nowym eksporcie
    if (LV !== L || (JSON.stringify(L.bars) === had && !tf1())) return;
    const pos = chartPos();
    await mount();
    if (LV !== L) return;
    chartBack(pos);
    update(); cfdFocus(CFD_FOCUS, true);
  };
  connect();
  L.timer = setInterval(update, 2000);
  update();
}

// --- 🔬 Analiza zagrań: dziennik każdego zagrania strategii CFD (jak daleko cena poszła na plus i minus,
// powód wyjścia, czas trwania) i porównanie starych wersji z nowymi. Wnioski dopiero od 50 zagrań –
// mniej to głównie przypadek. Poprawek nie wprowadzamy automatycznie: sprawdzamy je na danych z kilku lat.
const JR_MIN = 50;
const VERSIONS = [['orb5', 'orb5m'], ['orb15d', 'orb15d2'], ['orb30', 'orb30s'], ['noise', 'noise1r'], ['noise1r', 'noise1g']];
const REASON_PL = { stop: 'stop', cel: 'cel', czas: 'koniec czasu', 'powrót do szumu': 'powrót do szumu', 'ochrona zysku': 'ochrona zysku' };
function jrStats(rows) {
  const n = rows.length, rs = rows.map(x => x.r);
  const mean = a => (a.length ? a.reduce((s, x) => s + x, 0) / a.length : null);
  const avg = mean(rs);
  const sd = n > 1 ? Math.sqrt(rs.reduce((s, x) => s + (x - avg) ** 2, 0) / (n - 1)) : null;
  const stops = rows.filter(x => x.reason === 'stop');
  const wins = rows.filter(x => x.r > 0);
  // ruch na minus ponad 1,3 R przy stopie 1 R = świeca 5-min większa niż cały stop; wtedy „Max +/−” nic nie mówią
  const withMae = rows.filter(x => x.mae != null);
  const coarse = withMae.length ? withMae.filter(x => x.mae > 1.3).length / withMae.length : 0;
  const ok = coarse < 0.2 || !stops.length;   // bez stopu (Szum) ruch ponad 1 R na minus jest prawdziwy
  return {
    n, avg, coarse, ok, t: sd ? avg / (sd / Math.sqrt(n)) : null, hit: n ? wins.length / n * 100 : null,
    mfe: ok ? mean(rows.filter(x => x.mfe != null).map(x => x.mfe)) : null, mae: ok ? mean(withMae.map(x => x.mae)) : null,
    stopsAfterProfit: ok && stops.length ? stops.filter(x => (x.mfe || 0) >= 1).length / stops.length * 100 : null,
    nStops: stops.length,
    givenBack: ok && wins.length ? mean(wins.filter(x => x.mfe != null).map(x => x.mfe - x.r)) : null,
    deepWins: ok && wins.length ? wins.filter(x => (x.mae || 0) >= 0.7).length / wins.length * 100 : null,
  };
}
function jrHints(s) {
  if (s.n < JR_MIN) return [`Za mało zagrań na wnioski (${s.n} z ${JR_MIN}). Do tego czasu różnice to głównie przypadek.`];
  const h = [];
  if (!s.ok) return [`Stop jest mniejszy niż typowa świeca 5-minutowa (w ${num(s.coarse * 100, 0)}% zagrań świeca przekracza cały stop), więc z tych danych nie widać, jak daleko cena szła na plus i minus przed wyjściem. Wnioski o stopie i celu sprawdzam na danych minutowych z kilku lat.`];
  if (s.stopsAfterProfit != null && s.nStops >= 15 && s.stopsAfterProfit >= 35)
    h.push(`${num(s.stopsAfterProfit, 0)}% stopów było wcześniej co najmniej +1 R na plusie – do sprawdzenia: stop na zero albo kroczący po +1 R.`);
  if (s.givenBack != null && s.givenBack >= 1)
    h.push(`Wygrane oddają średnio ${num(s.givenBack, 1)} R z najlepszego momentu – do sprawdzenia: wcześniejsze zabieranie zysku albo kroczący stop.`);
  if (s.deepWins != null && s.deepWins >= 30)
    h.push(`${num(s.deepWins, 0)}% wygranych było blisko stopu (−0,7 R) – ciaśniejszy stop zabrałby wiele z nich.`);
  if (!h.length) h.push('Nic nie odstaje: rozkład ruchów na plus i minus nie podpowiada prostej poprawki.');
  return h;
}
async function viewTradeAnalysis(mid) {
  const c = await load('cfd.json');
  const m = pickMarket(c, mid);
  if (!m) { $view.innerHTML = '<p class="muted">Brak danych CFD.</p>'; return; }
  const j = await load(`journal/${m.id}.json`).catch(() => null);
  const rows = j ? j.rows.filter(x => x.r != null) : [];
  const live = j && j.live_start ? rows.filter(x => x.date >= j.live_start) : [];
  const ids = m.strategies.map(s => s.id), name = Object.fromEntries(m.strategies.map(s => [s.id, s.short]));
  const by = sid => rows.filter(x => x.strategy === sid);
  const st = Object.fromEntries(ids.map(id => [id, jrStats(by(id))]));
  const cell = (v, f) => (v == null ? '–' : f(v));
  const table = `<div class="tablewrap"><table class="sortable"><thead><tr><th>Strategia</th><th class="num">Zagrań</th><th class="num">Średnio</th><th class="num hide-sm">Trafione</th>
      <th class="num" title="Najdalej na plus, średnio">Max +</th><th class="num" title="Najdalej na minus, średnio">Max −</th><th class="num hide-sm" title="Stopy, które były wcześniej +1 R">Stop po +1 R</th></tr></thead><tbody>
    ${ids.map(id => { const s = st[id]; return `<tr class="click" data-s="${id}"><td><span class="dot" style="background:${CFD_COLOR[id]}"></span>${esc(name[id])}</td>
      <td class="num">${s.n}</td><td class="num">${cell(s.avg, rr)}</td><td class="num hide-sm">${cell(s.hit, x => num(x, 0) + '%')}</td>
      <td class="num">${cell(s.mfe, x => '+' + num(x, 1) + ' R')}</td><td class="num">${cell(s.mae, x => '−' + num(x, 1) + ' R')}</td>
      <td class="num hide-sm">${cell(s.stopsAfterProfit, x => num(x, 0) + '%')}</td></tr>`; }).join('')}</tbody></table></div>`;
  const pairs = VERSIONS.filter(([a, b]) => ids.includes(a) && ids.includes(b)).map(([a, b]) => {
    const A = st[a], B = st[b];
    const LA = jrStats(live.filter(x => x.strategy === a)), LB = jrStats(live.filter(x => x.strategy === b));
    const lead = LA.n && LB.n ? (LB.avg > LA.avg ? `na niby prowadzi nowa wersja` : `na niby prowadzi stara wersja`) : 'na niby jeszcze bez zagrań';
    return `<div class="card"><b><span class="dot" style="background:${CFD_COLOR[a]}"></span>${esc(name[a])} → <span class="dot" style="background:${CFD_COLOR[b]}"></span>${esc(name[b])}</b>
      <div class="small">Historia (${A.n} / ${B.n} zagrań): ${cell(A.avg, rr)} → ${cell(B.avg, rr)} na zagranie</div>
      <div class="small">Na niby od ${j.live_start ? dmyy(j.live_start) : '–'} (${LA.n} / ${LB.n}): ${cell(LA.avg, rr)} → ${cell(LB.avg, rr)} · ${lead}${Math.min(LA.n, LB.n) < JR_MIN ? ` <span class="muted">(rozstrzygnięcie od ${JR_MIN} zagrań)</span>` : ''}</div></div>`;
  }).join('');
  $view.innerHTML = `<h1>🔬 Analiza zagrań</h1>
    <div class="chips">${c.markets.map(x => `<a class="chip ${x.id === m.id ? 'on' : ''}" href="#/zagrania/${x.id}">${esc(x.xtb)}</a>`).join('')}</div>
    <p class="small muted">Każde zakończone zagranie strategii CFD na ${esc(m.name)}: jak daleko cena poszła na plus i na minus (w R, czyli w wielkościach stopu), dlaczego się zamknęło i ile trwało.
      Wnioski pokazujemy dopiero od ${JR_MIN} zagrań, a poprawki najpierw sprawdzamy na danych z kilku lat i dodajemy jako nową wersję obok starej – żeby nie uczyć strategii przypadku.</p>
    <div data-ai="weekly"></div>
    ${rows.length ? table : '<div class="card muted">Brak zakończonych zagrań.</div>'}
    ${pairs ? `<h2>Stare i nowe wersje</h2><p class="small muted">Nowe wersje powstały z testu na 1967 sesjach z lat 2019–2026. Tu widać, jak radzą sobie dalej.</p><div class="grid">${pairs}</div>` : ''}
    <h2>Szczegóły strategii</h2>
    <select id="jrSel" class="trsel">${ids.map(id => `<option value="${id}">${esc(m.strategies.find(s => s.id === id).name)}</option>`).join('')}</select>
    <div id="jrOne"></div>`;
  const one = sid => {
    const rs = by(sid), s = st[sid];
    const reasons = [...new Set(rs.map(x => x.reason))].map(r => { const q = jrStats(rs.filter(x => x.reason === r)); return `<tr><td>${esc(REASON_PL[r] || r)}</td><td class="num">${q.n}</td><td class="num">${rr(q.avg)}</td><td class="num">${cell(s.ok ? q.mfe : null, x => '+' + num(x, 1) + ' R')}</td></tr>`; }).join('');
    const buckets = [[0, 15, 'do 15 min'], [15, 60, '15–60 min'], [60, 180, '1–3 h'], [180, 1e9, 'ponad 3 h']].map(([a, b, l]) => { const q = jrStats(rs.filter(x => x.dur != null && x.dur > a && x.dur <= b)); return q.n ? `<tr><td>${l}</td><td class="num">${q.n}</td><td class="num">${rr(q.avg)}</td></tr>` : ''; }).join('');
    document.getElementById('jrOne').innerHTML = `
      <div class="card"><b>Wnioski</b><ul class="small">${jrHints(s).map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>
      <div class="grid">
        <div class="card"><b>Według powodu wyjścia</b><table class="small"><tr><th></th><th class="num">Zagrań</th><th class="num">Średnio</th><th class="num">Max +</th></tr>${reasons || ''}</table></div>
        <div class="card"><b>Według czasu trwania</b><table class="small"><tr><th></th><th class="num">Zagrań</th><th class="num">Średnio</th></tr>${buckets}</table></div>
      </div>
      <div class="tablewrap"><table class="small"><thead><tr><th>Dzień</th><th>Wejście</th><th>Kier.</th><th class="num">Wynik</th><th class="num">Max +</th><th class="num">Max −</th><th class="hide-sm">Wyjście</th><th class="num hide-sm">Czas</th></tr></thead><tbody>
      ${rs.slice(-60).reverse().map(x => `<tr class="click" data-ask="cfd|${m.id}|${x.date}|${sid}|${esc(x.entry_time || '')}"><td>${dmyy(x.date)}</td><td>${esc(x.entry_time || '')}</td><td>${x.dir > 0 ? '⬆' : '⬇'}</td><td class="num">${rr(x.r)}</td>
        <td class="num">${cell(s.ok ? x.mfe : null, v => '+' + num(v, 1))}</td><td class="num">${cell(s.ok ? x.mae : null, v => '−' + num(v, 1))}</td><td class="hide-sm">${esc(REASON_PL[x.reason] || x.reason)}</td><td class="num hide-sm">${x.dur != null ? x.dur + ' min' : '–'}</td></tr>`).join('')}</tbody></table></div>`;
  };
  const sel = document.getElementById('jrSel');
  sel.onchange = () => one(sel.value);
  $view.querySelectorAll('tr[data-s]').forEach(tr => tr.onclick = () => { sel.value = tr.dataset.s; one(sel.value); sel.scrollIntoView({ behavior: 'smooth', block: 'start' }); });
  one(ids[0]);
}

async function route() {
  const [, page = '', a, b] = location.hash.split('/');
  document.querySelectorAll('nav a').forEach(n => n.classList.toggle('on',
    n.dataset.nav === ({ '': 'home', chart: 'chart', rynek: 'chart', skaner: 'chart', alerty: 'chart', variants: 'variants', variant: 'variants', cfdstrat: 'variants', dziennik: 'variants', history: 'variants', zadania: 'nauka', analiza: 'nauka', nauka: 'nauka', trening: 'nauka', cfd: 'cfd', asystent: 'cfd', zagrania: 'zagrania' }[page])));
  stopAssist(); stopLive(); NZOFF = 0;
  if (!(page === 'chart' && a)) disposeChart();
  try {
    if (page === 'chart') await (a ? viewChart(decodeURIComponent(a)) : viewSymbols());
    else if (page === 'rynek') await window.MARKET.viewMap();
    else if (page === 'skaner') await window.MARKET.viewScreener();
    else if (page === 'alerty') await window.MARKET.viewAlerts();
    else if (page === 'variants') await viewVariants(a);
    else if (page === 'nauka') await viewNauka();
    else if (page === 'trening') await viewTrener(a);
    else if (page === 'dziennik') await viewJournalEntry(a);
    else if (page === 'variant') await viewVariant(a);
    else if (page === 'history') await viewHistory();
    else if (page === 'zadania') await (a ? viewPuzzle(a) : viewPuzzles());
    else if (page === 'analiza') await (a ? viewConcept(a) : viewAnalysis());
    else if (page === 'cfd') await viewCfd(a, b);
    else if (page === 'cfdstrat') await viewCfdStrat(a, b);
    else if (page === 'zagrania') await viewTradeAnalysis(a);
    else if (page === 'asystent') await viewAssist(a);
    else await viewHome();
    if (window.AI) await window.AI.fill($view);
  } catch (e) {
    console.error(e);
    $view.innerHTML = `<p class="warn">Nie udało się wczytać danych (${esc(e.message)}).</p>`;
  }
}

// przeglądarka pozwala na dźwięk dopiero po dotknięciu strony – przygotowujemy go przy pierwszym kliknięciu
const unlockSound = () => { try { actx = actx || new (window.AudioContext || window.webkitAudioContext)(); actx.resume(); } catch { /* bez dźwięku */ } };
for (const e of ['pointerup', 'keydown']) document.addEventListener(e, unlockSound, { once: true });
window.NOTIFY.init({ beep, cfg: asCfg, src: LIVE_SRC, next: asNextSession, saved: asSaved, save: asSaveBars });
$fresh.onclick = () => $fresh.classList.toggle('open');
window.addEventListener('hashchange', () => { route(); window.scrollTo(0, 0); });
renderFresh();
route();
window.postMessage({ type: 'xtb-gotowa' }, location.origin);      // dodatek może oddać zaległe wpisy do dziennika
// Odświeżanie danych co minutę, ale widok przebudowuje się TYLKO gdy przyszły nowe dane (nowy eksport, co ~15 min)
// i tylko na ekranach z danymi na bieżąco (Dziś, Na żywo, Strategie). Nauka, Zadania, dziennik, wykres spółki,
// asystent nie są ruszane; Na żywo co do sekundy podmienia tylko świece na te z serwera (LV.heal). Gdy ktoś coś wpisuje, przebudowa czeka na następną okazję.
// Zgłoszenie właściciela 24.12.2026: „strona co jakiś czas się resetuje”.
let LAST_GEN = null;
load('meta.json').then(m => { LAST_GEN = m.generated_utc; }).catch(() => {});
const AUTO_PAGES = new Set(['', 'cfd', 'variants', 'rynek']);
// położenie wykresu, jeśli ktoś go cofnął – do przywrócenia po przebudowie
function chartPos() {
  if (!chart) return null;
  const list = chart.getDataList(), vr = chart.getVisibleRange();
  return list.length && vr.realTo < list.length - 1 ? { space: chart.getBarSpace().bar, ts: list[Math.max(0, vr.realTo - 1)].timestamp } : null;
}
function chartBack(p) { if (p && chart) { chart.setBarSpace(p.space); chart.scrollToTimestamp(p.ts, 0); } }
async function refreshIfNew() {
  if (document.hidden) return;
  let gen = null;
  try { gen = (await fetch('data/meta.json', { cache: 'no-cache' }).then(r => r.ok ? r.json() : null))?.generated_utc; } catch { return; }
  if (!gen || gen === LAST_GEN) return;                                  // nic nowego – nic nie ruszamy
  const ae = document.activeElement;
  if (ae && $view.contains(ae) && /^(INPUT|TEXTAREA|SELECT)$/.test(ae.tagName)) return;   // ktoś pisze – spróbujemy za minutę
  LAST_GEN = gen;
  for (const k of Object.keys(cache)) delete cache[k];
  renderFresh();
  const [, page = ''] = location.hash.split('/');
  if (LV && LV.heal) { await LV.heal(); return; }
  if (!AUTO_PAGES.has(page) || (page === 'cfd' && /^\d{4}-/.test(location.hash.split('/')[3] || '')) || LV) return;
  // widok zostaje: przewinięcie strony, otwarte sekcje, wyróżniona strategia i – jeśli ktoś cofnął wykres – jego położenie
  const keep = { y: window.scrollY, open: [...$view.querySelectorAll('details')].map(d => d.open), focus: CFD_FOCUS, pin: CFD_PIN, hash: location.hash, chart: chartPos() };
  await route();
  if (location.hash !== keep.hash) return;
  $view.querySelectorAll('details').forEach((d, i) => { if (keep.open[i] != null) d.open = keep.open[i]; });
  chartBack(keep.chart);
  if (keep.focus && page === 'cfd') { CFD_PIN = keep.pin || null; cfdFocus(keep.focus, true); }
  window.scrollTo(0, keep.y);
}
setInterval(refreshIfNew, 60e3);
window.appRefresh = refreshIfNew;   // do testów
window.appFocus = sid => cfdFocus(sid, true);
window.appHits = (x, y, coarse) => cfdHits(x, y, coarse);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshIfNew(); });
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
