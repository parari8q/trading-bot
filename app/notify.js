/* 🔔 Powiadomienia w otwartej aplikacji (na prośbę właściciela 27.12.2026 zamiast wiadomości na Telegramie).
   Działają na każdym ekranie, dopóki strona jest otwarta: dźwięk, dymek i lista pod dzwoneczkiem w nagłówku.
   Co zgłaszają: sygnały i wyjścia strategii CFD, sygnały strategii akcji, własne alerty cenowe (localStorage „alerty”).
   Skąd wiedzą: z kluczem Finnhub (ten sam co w Asystencie) ceny z USA na bieżąco, resztę z eksportu bota co ~15 min.
   Jedno zdarzenie = jeden wpis i jeden dźwięk, także gdy zauważy je też Asystent albo druga karta przeglądarki. */
(function () {
  "use strict";
  const MIN = 60e3, LOUD = 20 * MIN, KEEP = 60;       // starsze niż 20 min zdarzenia trafiają na listę po cichu
  const LIST = "powiadomienia", CFG = "powiadomienia-cfg", ALERTS = "alerty";
  const DEFAULT = { US100: ["noise1r", "orb30"] };    // te same sygnały, które wcześniej szły na Telegram
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (x, d = 2) => x == null ? "–" : Number(x).toLocaleString("pl-PL", { minimumFractionDigits: d, maximumFractionDigits: d });
  const read = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
  const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* brak miejsca */ } };
  const get = p => fetch(`data/${p}`, { cache: "no-cache" }).then(r => r.ok ? r.json() : null).catch(() => null);
  const when = t => new Date(t).toLocaleString("pl-PL", { timeZone: "Europe/Warsaw", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  let H = null;                                        // funkcje z app.js (init)

  // --- jedno wspólne połączenie z Finnhub (darmowy klucz pozwala tylko na jedno naraz) ----------------------
  // socket(klucz) zachowuje się jak WebSocket: onopen, onmessage, send({type: subscribe…}), close.
  const hub = { ws: null, key: null, clients: new Set(), wait: 5e3, timer: null };
  const wanted = () => new Set([...hub.clients].flatMap(c => [...c.subs]));
  // Jedno miejsce, przez które przechodzi każda cena na żywo: wykres, sygnały, dodatek i alerty dostają już odsiane.
  // Ceny CFD (OANDA) to kwotowania tylko do podglądu, więc idą bez zmian.
  const sieve = {};
  const clean = xs => xs.flatMap(x => x.s.includes(":") ? [x]
    : (sieve[x.s] ||= Assist.tickFilter(Object.values(H.src).includes(x.s) ? {} : { tol: 0.01, need: 3, hold: false }))(x));
  // Świece 1-min do wykresu Na żywo, w cenach ETF-u, zbierane z każdej karty aplikacji (Asystent, Dziś…), więc po przejściu
  // na wykres nie ma dziury. Knot świecy 1-min ma kilkanaście punktów, dlatego odsiew jest tu ciaśniejszy niż dla sygnałów:
  // cena dalej niż 0,04% od ostatnich (ok. 10 pkt na US100) musi się potwierdzić kolejnymi transakcjami.
  const MKEY = "minuty-", KEEPM = 960, minutes = {};
  const minOf = s => minutes[s] ||= { bars: read(MKEY + s, []).filter(b => b[0] > Date.now() - 20 * 36e5), f: Assist.tickFilter({ tol: 0.0004, need: 4, span: 1500, hold: false }), saved: 0 };
  function collect(xs) {
    for (const x of xs) if (Object.values(H.src).includes(x.s)) {
      const M = minOf(x.s);
      for (const y of M.f(x)) Assist.addTick(M.bars, y.t, y.p, 0, 1);
      if (M.bars.length > KEEPM) M.bars.splice(0, M.bars.length - KEEPM);
      if (Date.now() - M.saved > 10e3) { M.saved = Date.now(); write(MKEY + x.s, M.bars); }
    }
  }
  const raw = o => { if (hub.ws && hub.ws.readyState === 1) hub.ws.send(JSON.stringify(o)); };
  function hubOpen() {
    clearTimeout(hub.timer);
    const ws = hub.ws = new WebSocket(`wss://ws.finnhub.io?token=${encodeURIComponent(hub.key)}`);
    ws.onopen = () => {
      for (const s of wanted()) raw({ type: "subscribe", symbol: s });
      for (const c of [...hub.clients]) if (!c.opened) { c.opened = true; c.onopen && c.onopen(); }
    };
    ws.onmessage = ev => {
      hub.wait = 5e3;
      let d = null; try { d = JSON.parse(ev.data); } catch { return; }
      if (d.type === "trade" && d.data) {
        d.data = clean(d.data);
        if (!d.data.length) return;
        collect(d.data);
        ev = { data: JSON.stringify(d) };
      }
      const syms = d.type === "trade" && d.data ? new Set(d.data.map(x => x.s)) : null;
      for (const c of [...hub.clients]) if (!syms || [...syms].some(s => c.subs.has(s))) c.onmessage && c.onmessage(ev);
    };
    ws.onclose = () => {
      if (hub.ws !== ws) return;
      hub.ws = null;
      if (hub.clients.size) { hub.timer = setTimeout(hubOpen, hub.wait); hub.wait = Math.min(hub.wait * 2, 60e3); }
    };
  }
  function hubClose() { clearTimeout(hub.timer); const w = hub.ws; hub.ws = null; try { w && w.close(); } catch { /* zamknięte */ } }
  function socket(key) {
    const c = { subs: new Set(), opened: false, onopen: null, onmessage: null, onclose: null,
      send(txt) {
        const o = JSON.parse(txt), had = wanted().has(o.symbol);
        if (o.type === "subscribe") { c.subs.add(o.symbol); if (!had) raw(o); }
        else { c.subs.delete(o.symbol); if (had && !wanted().has(o.symbol)) raw(o); }
      },
      close() {
        if (!hub.clients.has(c)) return;
        const mine = [...c.subs];
        hub.clients.delete(c); c.subs.clear();
        const left = wanted();
        mine.filter(s => !left.has(s)).forEach(symbol => raw({ type: "unsubscribe", symbol }));
        if (!hub.clients.size) hubClose();
      } };
    hub.clients.add(c);
    if (hub.key !== key) { hub.key = key; hubClose(); hub.wait = 5e3; }
    if (!hub.ws) hubOpen();
    else if (hub.ws.readyState === 1) queueMicrotask(() => { if (hub.clients.has(c) && !c.opened) { c.opened = true; c.onopen && c.onopen(); } });
    return c;
  }

  // --- lista, dźwięk, dymek ------------------------------------------------------------------------
  const cfg = () => ({ sound: true, stocks: true, cfd: DEFAULT, ...read(CFG, {}) });
  const setCfg = x => write(CFG, { ...read(CFG, {}), ...x });
  const items = () => { const l = read(LIST, []); return Array.isArray(l) ? l : []; };
  const shown = () => items().filter(x => !x.gone);  // wyczyszczone zostają w pamięci, żeby nie zgłosić ich drugi raz
  // e: {id, t, title, body, href, up, fuzzy?}. Zwraca true, gdy to nowe zdarzenie. `fuzzy` – ta sama rzecz policzona
  // z dwóch źródeł może wypaść w sąsiednich świecach, więc to samo id w odstępie do 10 min to jedno zdarzenie.
  function push(e) {
    const l = items();
    if (l.some(x => x.id === e.id && (!e.fuzzy || Math.abs(x.t - e.t) <= 10 * MIN))) return false;
    const loud = Date.now() - e.t <= LOUD && !e.quiet;
    l.push({ id: e.id, t: e.t, title: e.title, body: e.body, href: e.href, up: !!e.up, seen: false });
    write(LIST, l.sort((a, b) => a.t - b.t).slice(-KEEP));
    if (loud) ring(e);
    badge(); if (isOpen()) panel();
    return true;
  }
  let rang = 0;                                        // kilka zdarzeń naraz = jeden dźwięk
  function ring(e) {
    if (cfg().sound && Date.now() - rang > 1500) { rang = Date.now(); H.beep(e.up); try { navigator.userActivation?.hasBeenActive !== false && navigator.vibrate && navigator.vibrate([200, 100, 200]); } catch { /* brak wibracji */ } }
    try { if (window.Notification && Notification.permission === "granted" && document.hidden) new Notification(e.title, { body: e.body, icon: "icons/icon.svg", tag: e.id }); } catch { /* brak powiadomień systemowych */ }
    let box = document.getElementById("toasts");
    if (!box) { box = document.createElement("div"); box.id = "toasts"; box.setAttribute("role", "status"); box.setAttribute("aria-live", "polite"); document.body.appendChild(box); }
    const el = document.createElement("div");
    el.className = `toast ${e.up ? "tup" : "tdn"}`;
    el.innerHTML = `<a href="${esc(e.href)}"><b>${esc(e.title)}</b><span>${esc(e.body)}</span></a><button aria-label="Zamknij powiadomienie">✕</button>`;
    el.querySelector("button").onclick = () => el.remove();
    el.querySelector("a").onclick = () => { el.remove(); see(e.id); };
    box.prepend(el);
    while (box.children.length > 3) box.lastChild.remove();
    // znika dopiero, gdy ktoś mógł je zobaczyć: w karcie w tle czeka
    const bye = () => setTimeout(() => document.hidden ? document.addEventListener("visibilitychange", bye, { once: true }) : el.remove(), 20e3);
    bye();
  }
  function see(id) { write(LIST, items().map(x => !id || x.id === id ? { ...x, seen: true } : x)); badge(); }
  function badge() {
    const n = shown().filter(x => !x.seen).length, b = document.getElementById("bell");
    document.title = `${n ? `(${n}) ` : ""}Trading na niby`;
    if (!b) return;
    b.innerHTML = `🔔${n ? `<b>${n > 9 ? "9+" : n}</b>` : ""}`;
    b.setAttribute("aria-label", n ? `Powiadomienia, nowe: ${n}` : "Powiadomienia");
  }
  const $p = () => document.getElementById("bellPanel");
  const isOpen = () => !!$p() && !$p().hidden;
  let fresh = new Set(), markets = [];
  function status() {
    const key = H.cfg().key;
    return key ? '<span class="up">●</span> Ceny z USA i sygnały CFD na bieżąco, GPW i DAX co ok. 15 min.'
      : 'Dane przychodzą co ok. 15 min. Żeby sygnały CFD i ceny z USA były na bieżąco, dodaj darmowy klucz Finnhub w <a href="#/asystent/US100">Asystencie</a>.';
  }
  function panel() {
    const p = $p(); if (!p) return;
    const c = cfg(), l = shown().sort((a, b) => b.t - a.t), open = p.querySelector("details")?.open;
    p.innerHTML = `<div class="row spread"><h3>🔔 Powiadomienia</h3><button id="bellX" aria-label="Zamknij powiadomienia">✕</button></div>
      <div class="bellist">${l.length ? l.map(x => `<a class="bellit ${fresh.has(x.id) ? "new" : ""}" href="${esc(x.href)}"><b>${esc(x.title)}</b><span>${esc(x.body)}</span><i>${when(x.t)}</i></a>`).join("")
        : '<p class="muted small">Na razie cisza. Gdy pojawi się sygnał albo cena dotknie Twojego alertu, zobaczysz to tutaj.</p>'}</div>
      <p class="small muted">${status()} Działa, dopóki aplikacja jest otwarta.</p>
      <div class="row"><button id="bellS" class="${c.sound ? "on" : ""}" aria-pressed="${c.sound}">${c.sound ? "🔊 Dźwięk włączony" : "🔇 Dźwięk wyłączony"}</button><button id="bellT">Wypróbuj</button>${l.length ? '<button id="bellC">Wyczyść listę</button>' : ""}</div>
      <details class="small" ${open ? "open" : ""}><summary>O czym powiadamiać</summary>
        <label class="bellop"><input type="checkbox" data-st ${c.stocks ? "checked" : ""}> Sygnały akcji (mistrzowie i sprawdzone wersje A/B/C)</label>
        ${markets.map(m => `<div class="bellm"><b>${esc(m.xtb)}</b> ${m.strategies.map(s => `<label class="bellop"><input type="checkbox" data-m="${esc(m.id)}" value="${esc(s.id)}" ${(c.cfd[m.id] || []).includes(s.id) ? "checked" : ""}> ${esc(s.short || s.name)}</label>`).join("")}</div>`).join("")}
        <p>Alerty cenowe ustawiasz na wykresie spółki, lista jest w zakładce <a href="#/alerty">Alerty</a>.</p></details>`;
    p.querySelector("#bellX").onclick = close;
    p.querySelector("#bellS").onclick = () => { setCfg({ sound: !cfg().sound }); if (cfg().sound) H.beep(true); panel(); };
    p.querySelector("#bellT").onclick = () => {
      try { if (window.Notification && Notification.permission === "default") Notification.requestPermission(); } catch { /* brak powiadomień systemowych */ }
      ring({ id: "proba", title: "Tak wygląda powiadomienie", body: "Przy prawdziwym sygnale zobaczysz tu kierunek i stop.", href: location.hash || "#/", up: true });
    };
    const cl = p.querySelector("#bellC"); if (cl) cl.onclick = () => { write(LIST, items().map(x => ({ ...x, seen: true, gone: true }))); badge(); panel(); };
    p.querySelectorAll(".bellit, .small a").forEach(a => a.addEventListener("click", close));
    p.querySelector("[data-st]").onchange = e => setCfg({ stocks: e.target.checked });
    p.querySelectorAll("[data-m]").forEach(i => { i.onchange = () => {
      const all = { ...cfg().cfd }; all[i.dataset.m] = [...p.querySelectorAll(`[data-m="${i.dataset.m}"]:checked`)].map(x => x.value);
      setCfg({ cfd: all }); start(); exported(true);
    }; });
  }
  function close() { const p = $p(); if (p) p.hidden = true; document.getElementById("bell")?.setAttribute("aria-expanded", "false"); fresh = new Set(); }
  function toggle() { if (isOpen()) { close(); return; } fresh = new Set(shown().filter(x => !x.seen).map(x => x.id)); document.getElementById("toasts")?.replaceChildren(); $p().hidden = false; document.getElementById("bell").setAttribute("aria-expanded", "true"); panel(); see(); }
  const old = t => Date.now() - t > 16 * 60 * MIN;

  // --- sygnały CFD ---------------------------------------------------------------------------------
  // Wspólny opis zdarzenia; używa go też Asystent, żeby ten sam sygnał nie zadzwonił dwa razy.
  const R = x => x == null ? "" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${num(Math.abs(x))} R`;
  function cfdIn(m, s, t) {
    const sd = Math.abs(t.entry - t.stop);
    return push({ id: `cfd|${m.id}|${s.id}|${t.dir}|in`, fuzzy: true, t: t.entryT, up: t.dir > 0, href: `#/cfd/${m.id}`,
      title: `${t.dir > 0 ? "⬆ KUP" : "⬇ SPRZEDAJ"} ${m.xtb}`,
      body: `${s.name}: ${s.id === "noise" ? "bez stopu" : `stop ${num(sd, 1)} pkt`}, ${t.target != null ? `cel ${num(Math.abs(t.target - t.entry), 1)} pkt` : "bez celu"}. Na niby.` });
  }
  const WHY = { stop: "zadziałał stop loss", cel: "cel osiągnięty", "powrót do szumu": "cena wróciła do szumu, zamknij pozycję", "ochrona zysku": "ochrona zysku, zamknij pozycję", czas: "koniec czasu, zamknij pozycję" };
  function cfdOut(m, s, t, r, quiet) {
    return push({ quiet, id: `cfd|${m.id}|${s.id}|${t.dir}|out`, fuzzy: true, t: t.exitT ?? Date.now(), up: r == null || r >= 0, href: `#/cfd/${m.id}`,
      title: `${m.xtb}: ${WHY[t.reason] || "zamknij pozycję"}`, body: `${s.name}${r == null ? "" : `: ${R(r)} po kosztach`}. Na niby.` });
  }

  // Silnik na żywo dla jednego rynku: transakcje ETF-u → świece 5-min indeksu → te same zasady co Asystent (assist.js).
  const eng = {};
  let live = null, dirty = new Set();
  async function prepare(E, s) {
    E.busy = true;
    try {
      const c = await get("cfd.json"), m = c && c.markets.find(x => x.id === E.id);
      const q = await fetch(`https://finnhub.io/api/v1/quote?symbol=${H.src[E.id]}&token=${encodeURIComponent(H.cfg().key)}`).then(r => r.ok ? r.json() : null).catch(() => null);
      if (!m || !m.assist || !q || !q.pc) return;
      const t = m.today && m.today.date === s.date ? m.today : null;
      E.m = m; E.s = s; E.prev = t ? t.prev_close : m.assist.prev_close; E.k = Assist.scaleOf(m.assist, E.prev, q.pc);
      E.bars = Assist.mergeBars(t ? t.bars : [], H.saved(E.id, s.date)).filter(b => b[0] >= s.openT);
      E.date = s.date;
    } finally { E.busy = false; }
  }
  function good(E) {             // pełny ciąg świec od otwarcia – z dziurą zakresy i średnie byłyby złe
    if (!E || !E.bars || !E.bars.length || E.bars[0][0] !== E.s.openT || Date.now() > E.s.closeT + 10 * MIN) return false;
    const bm = (E.m.assist.bar_min || 5) * MIN;
    return E.bars.every((b, i) => !i || b[0] - E.bars[i - 1][0] === bm) && Date.now() - E.bars.at(-1)[0] < 3 * bm;
  }
  function evaluate(E) {
    const pick = cfg().cfd[E.id] || [];
    if (!pick.length || !good(E)) return;
    const a = E.m.assist, bm = (a.bar_min || 5) * MIN, now = Date.now(), n = E.bars.length;
    const complete = now >= E.s.closeT, nClosed = E.bars.filter(b => b[0] + bm <= now).length;
    const lastOff = Math.round((E.bars[n - 1][0] - E.s.openT) / MIN);
    const trades = Assist.simulate(E.bars, E.prev, a.sigma, a, { nClosed: complete ? n : nClosed, complete, openT: E.s.openT });
    const final = t => t.exitI != null && (t.reason !== "czas" || complete || t.exitI < nClosed);
    E.open = trades.filter(t => !final(t)).map(t => t.strategy);
    for (const t of trades) {
      if (!pick.includes(t.strategy)) continue;
      const s = E.m.strategies.find(x => x.id === t.strategy); if (!s) continue;
      if (!old(t.entryT)) cfdIn(E.m, s, t);
      // koniec sesji zapowiada przypomnienie 15 min wcześniej (remind), więc samo zamknięcie wpisujemy po cichu
      if (final(t)) { if (!old(t.exitT)) cfdOut(E.m, s, t, t.r, t.reason === "czas" && t.strategy !== "gap" && !Assist.SCALP.includes(t.strategy)); }
      else if (t.strategy === "gap" && lastOff >= 55) cfdOut(E.m, s, { ...t, exitT: null, reason: "czas" }, null);
    }
  }

  // 15 minut przed końcem sesji: przypomnienie, gdy któraś strategia ma otwartą pozycję (CFD nie zostają na noc).
  // Bez danych na żywo stan pozycji pochodzi z ostatniego eksportu, czyli sprzed ok. 15 min.
  function remind(now = Date.now()) {
    for (const m of markets) {
      const s = H.next(now, m.assist);
      if (!s || now < s.closeT - 15 * MIN || now >= s.closeT) continue;
      const E = eng[m.id], t = m.today && m.today.date === s.date ? m.today : null;
      const open = E && E.open && E.date === s.date && good(E) ? E.open : t ? t.trades.filter(x => x.open).map(x => x.strategy) : [];
      if (!open.length) continue;
      const names = m.strategies.filter(x => open.includes(x.id)).map(x => x.short || x.name);
      push({ id: `close|${m.id}|${s.date}`, t: now, up: false, href: `#/cfd/${m.id}`, title: `⏰ ${m.xtb}: niedługo koniec sesji`,
        body: `O ${new Date(s.closeT).toLocaleTimeString("pl-PL", { timeZone: "Europe/Warsaw", hour: "2-digit", minute: "2-digit" })} strategie zamykają pozycje. Otwarte: ${names.join(", ")}. Zamknij też swoje w XTB.` });
    }
  }

  // --- własne alerty cenowe (tylko w tej przeglądarce) ----------------------------------------------------
  const alerts = () => { const l = read(ALERTS, []); return Array.isArray(l) ? l : []; };
  const waiting = () => alerts().filter(x => !x.hit);
  const addAlert = a => { write(ALERTS, [...alerts(), { id: Math.random().toString(36).slice(2, 12), at: Date.now(), hit: null, ...a }]); start(); };
  const dropAlert = id => { write(ALERTS, alerts().filter(x => x.id !== id)); start(); };
  const crossed = (a, hi, lo) => a.dir === "up" ? hi >= a.v : lo <= a.v;
  function fire(a, t, price) {
    const l = alerts(), x = l.find(y => y.id === a.id);
    if (!x || x.hit) return;
    x.hit = t; x.price = price;
    const done = l.filter(y => y.hit).sort((p, q) => q.hit - p.hit).slice(0, 30);
    write(ALERTS, [...l.filter(y => !y.hit), ...done]);
    push({ id: `alert|${a.id}`, t, up: a.dir === "up", href: `#/chart/${encodeURIComponent(a.sym)}`,
      title: `${a.name}: ${a.dir === "up" ? "⬆ kurs doszedł do" : "⬇ kurs spadł do"} ${num(a.v)} ${a.unit}`, body: `Twój alert cenowy. Cena ${num(price)} ${a.unit}, ${when(t)}.` });
    window.dispatchEvent(new Event("alerty"));
    start();
  }
  // Dotknięcie poziomu w pobranych świecach: [czas, cena] albo null. Świece dzienne liczą się od następnego dnia po ustawieniu.
  function touched(a, f) {
    for (const b of f.intraday || []) if (b[0] >= a.at && crossed(a, b[2], b[3])) return [b[0], b[4]];
    if (f.live && Date.parse(f.live.time) >= a.at && crossed(a, f.live.price, f.live.price)) return [Date.parse(f.live.time), f.live.price];
    for (const b of f.bars || []) if (b[0] > a.at && crossed(a, b[2], b[3])) return [b[0] + 20 * 60 * MIN, b[4]];
    return null;
  }
  const US = a => a.market === "US" && !a.index;
  const IDX = { NDX: "US100", DJI: "US30", GSPC: "US500" };          // indeksy z ETF-ów, tak jak rynki CFD
  const fin = s => s.replace("-", ".");                             // Finnhub: BRK.B, Yahoo: BRK-B

  // --- pętla ---------------------------------------------------------------------------------------
  const need = () => new Set([...Object.entries(cfg().cfd).filter(([k, v]) => v.length && H.src[k]).map(([k]) => k), ...waiting().filter(a => IDX[a.sym]).map(a => IDX[a.sym])]);
  function start() {             // połączenie i subskrypcje według tego, co jest teraz potrzebne
    const key = H.cfg().key;
    if (live && live.key !== key) { live.ws.close(); live = null; for (const k of Object.keys(eng)) delete eng[k]; }
    const mk = [...need()], syms = new Set(key ? [...mk.map(k => H.src[k]), ...waiting().filter(US).map(a => fin(a.sym))] : []);
    for (const k of Object.keys(eng)) if (!mk.includes(k)) delete eng[k];
    for (const k of mk) if (key) eng[k] ||= { id: k };
    if (!syms.size) { if (live) { live.ws.close(); live = null; } return; }
    if (!live) {
      const ws = socket(key);
      live = { key, ws, on: new Set() };
      ws.onopen = () => sub();
      ws.onmessage = onTicks;
    }
    live.want = syms;
    sub();
  }
  function sub() {
    if (!live || !live.ws.opened) return;
    for (const s of live.want) if (!live.on.has(s)) { live.on.add(s); live.ws.send(JSON.stringify({ type: "subscribe", symbol: s })); }
    for (const s of [...live.on]) if (!live.want.has(s)) { live.on.delete(s); live.ws.send(JSON.stringify({ type: "unsubscribe", symbol: s })); }
  }
  function onTicks(ev) {
    let d; try { d = JSON.parse(ev.data); } catch { return; }
    if (d.type !== "trade" || !d.data) return;
    const wait = waiting();
    for (const x of d.data) {
      for (const a of wait) if (US(a) && fin(a.sym) === x.s && x.t >= a.at && crossed(a, x.p, x.p)) fire(a, x.t, x.p);
      for (const E of Object.values(eng)) {
        if (H.src[E.id] !== x.s || !E.s || x.t < E.s.openT || x.t >= E.s.closeT) continue;
        const last = E.bars.at(-1), px = Math.round(x.p * E.k * 100) / 100;
        if (last && x.t < last[0]) continue;
        Assist.addTick(E.bars, x.t, px, E.s.openT, E.m.assist.bar_min);
        dirty.add(E.id);
        for (const a of wait) if (IDX[a.sym] === E.id && x.t >= a.at && crossed(a, px, px)) fire(a, x.t, px);
      }
    }
    work();
  }
  // Liczenie sygnałów najwyżej raz na sekundę; wołane też z notowań, bo przeglądarka spowalnia zegary kart w tle.
  let lastWork = 0;
  function work() {
    if (Date.now() - lastWork < 1000) return;
    lastWork = Date.now();
    for (const id of dirty) {
      const E = eng[id]; if (!E || !E.s) continue;
      evaluate(E);
      if (!E.savedAt || Date.now() - E.savedAt > 10e3) { E.savedAt = Date.now(); H.save(id, E.date, E.bars); }
    }
    dirty = new Set();
    remind();
  }
  function tick() {
    for (const E of Object.values(eng)) {
      const m = E.m || markets.find(x => x.id === E.id); if (!m || !m.assist || E.busy) continue;
      const s = H.next(Date.now(), m.assist);
      if (!s || Date.now() < s.openT) continue;
      if (E.date !== s.date && Date.now() - (E.tried || 0) > MIN) { E.tried = Date.now(); prepare(E, s).then(() => { if (E.s) dirty.add(E.id); }); }
    }
    for (const E of Object.values(eng)) if (E.s) dirty.add(E.id);
    work();
  }

  // Nowy eksport bota (co ~15 min): uzupełnia świece, a rynki bez pełnych danych na żywo bierze wprost z niego.
  let gen = null;
  async function exported(force) {
    const meta = await get("meta.json");
    if (!meta || (!force && meta.generated_utc === gen)) return;
    const first = gen == null; gen = meta.generated_utc;
    const c = await get("cfd.json");
    if (c && c.markets) {
      markets = c.markets.filter(m => m.assist);
      for (const m of markets) {
        const E = eng[m.id], t = m.today;
        if (!t) continue;
        if (E && E.s && E.date === t.date) { const k = Assist.scaleOf(m.assist, 0, 0) || E.k; E.bars = Assist.mergeBars(t.bars, E.bars, k / E.k); E.k = k; dirty.add(m.id); }
        if (E && good(E)) continue;
        for (const x of t.trades || []) {
          const s = m.strategies.find(y => y.id === x.strategy);
          if (!s || !(cfg().cfd[m.id] || []).includes(s.id)) continue;
          const tr = { dir: x.dir, entry: x.entry, stop: x.stop, target: x.target, entryT: x.entry_t, exitT: x.exit_t, reason: x.reason };
          if (!old(x.entry_t)) cfdIn(m, s, tr);
          if (!x.open && x.exit_t && !old(x.exit_t)) cfdOut(m, s, tr, x.r, x.reason === "czas" && s.id !== "gap" && !Assist.SCALP.includes(s.id));
        }
      }
    }
    if (cfg().stocks) {
      const feat = (meta.featured && meta.featured.akcje) || {}, by = {};
      for (const s of await get("signals.json") || []) {
        if (!((s.role === "champion" && !s.experimental) || feat[s.variant])) continue;
        const id = `akcje|${s.symbol}|${s.strategy}|${meta.data[s.market]}`;
        (by[id] ||= { s, v: [] }).v.push(s.variant);
      }
      const cur = m => m === "GPW" ? "zł" : "$", seen = read("powiadomienia-akcje", []);
      for (const [id, { s, v }] of Object.entries(by)) {
        if (seen.includes(id)) continue;
        seen.push(id);
        // przy otwieraniu aplikacji sygnały z wieczora trafiają na listę bez dźwięku
        push({ id, t: Date.now(), quiet: first, up: true, href: `#/chart/${encodeURIComponent(s.symbol)}`, title: `🟢 KUP ${s.name}`,
          body: `${s.strategy_name} (${v.join(", ")}): limit ${num(s.limit)} ${cur(s.market)}, stop ${num(s.stop)}. Na następną sesję, na niby.` });
      }
      write("powiadomienia-akcje", seen.slice(-100));
    }
    for (const sym of new Set(waiting().map(a => a.sym))) {
      const f = await get(`symbols/${encodeURIComponent(sym)}.json`); if (!f) continue;
      for (const a of waiting().filter(x => x.sym === sym)) { const h = touched(a, f); if (h) fire(a, h[0], h[1]); }
    }
    if (isOpen()) panel();
  }

  function init(helpers) {
    H = helpers;
    try { localStorage.removeItem("alert-space"); } catch { /* brak pamięci */ }   // kod dawnych alertów przez Telegram
    const b = document.getElementById("bell");
    b.onclick = toggle;
    const p = document.createElement("section"); p.id = "bellPanel"; p.className = "card"; p.hidden = true; p.setAttribute("aria-label", "Powiadomienia"); document.body.appendChild(p);
    document.addEventListener("pointerdown", e => { if (isOpen() && !p.contains(e.target) && !e.target.closest("#toasts") && !b.contains(e.target)) close(); });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && isOpen()) { close(); b.focus(); } });
    window.addEventListener("storage", e => { if (e.key === LIST) badge(); if ([ALERTS, CFG, "asystent"].includes(e.key)) start(); });
    badge(); start();
    exported().then(tick);
    setInterval(tick, 2000);
    setInterval(() => exported(), MIN);
  }
  // Dla reszty aplikacji: jedno powiadomienie na klucz, powtórzony klucz jest pomijany.
  window.appNotify = (key, title, body, o = {}) => push({ id: key, t: Date.now(), title, body, href: o.href || location.hash || "#/", up: !!o.up });
  window.NOTIFY = { remind, init, socket, minutes: s => minOf(s).bars, push, cfdIn, cfdOut, alerts, addAlert, dropAlert, start, touched, live: s => !!H.cfg().key && (US(s) || !!IDX[s.sym]), sync: exported };
})();
