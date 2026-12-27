/* Mapa rynku, skaner spółek i własne alerty cenowe (zakładka Wykresy).
   Mapa i skaner: data/market.json (bot/market.py). Alerty: Firestore spaces/{kod}/profiles, sprawdza je bot/alerts.py
   (Telegram, także przy zamkniętej aplikacji). Kod dostępu jest tylko w localStorage tego urządzenia. */
(function () {
  "use strict";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (x, d = 2) => x == null ? "–" : Number(x).toLocaleString("pl-PL", { minimumFractionDigits: d, maximumFractionDigits: d });
  const sgn = (x, d = 1) => x == null ? "–" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${num(Math.abs(x), d)}%`;
  const pct = (x, d = 1) => x == null ? "–" : `<span class="${x >= 0 ? "up" : "down"}">${sgn(x, d)}</span>`;
  const CUR = { GPW: "zł", US: "$", DE: "€" };
  const get = p => fetch(`data/${p}`, { cache: "no-cache" }).then(r => { if (!r.ok) throw new Error(`${p}: ${r.status}`); return r.json(); });
  const small = () => matchMedia("(max-width: 700px)").matches;
  const href = s => `#/chart/${encodeURIComponent(s)}`;
  const $v = () => document.getElementById("view");

  const seg = cur => `<div class="seg mkseg">${[["spolki", "#/chart", "📈 Spółki"], ["rynek", "#/rynek", "🗺️ Mapa"], ["skaner", "#/skaner", "🔎 Skaner"], ["alerty", "#/alerty", "🔔 Alerty"]]
    .map(([k, h, l]) => `<a href="${h}" class="${k === cur ? "on" : ""}">${l}</a>`).join("")}</div>`;

  // --- wspólny wybór rynku ------------------------------------------------------------------------
  const MK = { us: ["S&P 500", r => r.sp], ndx: ["Nasdaq 100", r => r.ndx], gpw: ["GPW", r => r.m === "GPW"], dax: ["DAX", r => r.m === "DE"] };
  const market = () => { const k = localStorage.getItem("mk-market"); return MK[k] ? k : "us"; };
  const marketBar = cur => `<div class="seg" id="mkM">${Object.entries(MK).map(([k, [l]]) => `<a href="#" data-k="${k}" class="${k === cur ? "on" : ""}">${esc(l)}</a>`).join("")}</div>`;
  function bindSeg(id, key, redraw) {
    document.querySelectorAll(`#${id} a`).forEach(a => { a.onclick = e => { e.preventDefault(); localStorage.setItem(key, a.dataset.k);
      document.querySelectorAll(`#${id} a`).forEach(x => x.classList.toggle("on", x === a)); redraw(); }; });
  }

  // --- mapa rynku --------------------------------------------------------------------------------
  const PER = { d1: ["Dzień", 3], w1: ["Tydzień", 6], m1: ["Miesiąc", 12] };       // zmiana, przy której kolor jest pełny
  const period = () => { const k = localStorage.getItem("mk-per"); return PER[k] ? k : "d1"; };
  // skala rozbieżna: czerwony – neutralny szary – zielony (jak świece na wykresach, ciemniejsze, żeby biały napis był czytelny)
  const NEUTRAL = [52, 61, 71], UP = [22, 125, 114], DOWN = [198, 58, 56];
  const mix = (a, b, t) => `rgb(${a.map((x, i) => Math.round(x + (b[i] - x) * t)).join(",")})`;
  const color = (x, full) => x == null ? mix(NEUTRAL, NEUTRAL, 0) : mix(NEUTRAL, x >= 0 ? UP : DOWN, Math.min(1, Math.abs(x) / full));

  // „squarified treemap” (Bruls i in. 2000): prostokąty o polu proporcjonalnym do wagi, możliwie kwadratowe
  function treemap(items, x, y, w, h) {
    const out = [], total = items.reduce((s, i) => s + i.v, 0);
    if (!total || w <= 0 || h <= 0) return out;
    const k = (w * h) / total;
    let rest = [...items].sort((a, b) => b.v - a.v);
    while (rest.length) {
      const side = Math.min(w, h), row = [];
      let sum = 0, worst = Infinity;
      while (rest.length) {
        const a = rest[0].v * k, s2 = sum + a, mn = Math.min(a, ...row.map(r => r.a)), mx = Math.max(a, ...row.map(r => r.a));
        const wr = Math.max((side * side * mx) / (s2 * s2), (s2 * s2) / (side * side * mn));
        if (row.length && wr > worst) break;
        row.push({ it: rest.shift(), a }); sum = s2; worst = wr;
      }
      const thick = sum / side;
      let pos = 0;
      for (const r of row) {
        const len = r.a / thick;
        out.push(w >= h ? { it: r.it, x, y: y + pos, w: thick, h: len } : { it: r.it, x: x + pos, y, w: len, h: thick });
        pos += len;
      }
      if (w >= h) { x += thick; w -= thick; } else { y += thick; h -= thick; }
    }
    return out;
  }

  const tip = (r, per) => `<b>${esc(r.n)}</b> <span class="muted">${esc(r.t)} · ${esc(r.sec)}</span><br>${num(r.p)} ${CUR[r.m]} · dzień ${pct(r.d1, 2)} · tydzień ${pct(r.w1)} · miesiąc ${pct(r.m1)}`;

  async function viewMap() {
    const all = await get("market.json");
    let mk = market();
    $v().innerHTML = `${seg("rynek")}
      <div class="row">${marketBar(mk)}<div class="seg" id="mkP">${Object.entries(PER).map(([k, [l]]) => `<a href="#" data-k="${k}" class="${k === period() ? "on" : ""}">${l}</a>`).join("")}</div></div>
      <div id="mkInfo" class="mkinfo small muted"></div>
      <div id="mkMap" class="mkmap"></div>
      <div class="small muted" id="mkNote"></div>
      <div class="cfdgrid" id="mkMoves"></div>`;
    const draw = () => {
      mk = market();
      const per = period(), full = PER[per][1], rows = all.filter(MK[mk][1]);
      const box = document.getElementById("mkMap"), info = document.getElementById("mkInfo");
      if (!box) return;
      const byCap = rows.filter(r => r.cap).length > rows.length * 0.8;
      const weight = r => (byCap ? r.cap : r.to) || 0;
      const max = small() ? 100 : 250;
      // dwie klasy akcji tej samej firmy mają tę samą wartość – na mapie jedna, żeby firma nie liczyła się podwójnie
      const twin = r => byCap && ["GOOG", "FOX", "NWS"].includes(r.s);
      const shown = rows.filter(r => !twin(r) && weight(r) > 0 && r[per] != null).sort((a, b) => weight(b) - weight(a)).slice(0, max);
      const W = box.clientWidth, H = small() ? Math.round(innerHeight * 0.62) : Math.min(620, Math.round(innerHeight * 0.68));
      box.style.height = `${H}px`;
      const groups = {};
      for (const r of shown) (groups[r.sec] ||= []).push(r);
      const G = Object.entries(groups).map(([n, l]) => ({ n, l, v: l.reduce((s, r) => s + weight(r), 0) }));
      let html = "";
      for (const g of treemap(G, 0, 0, W, H)) {
        const head = g.w > 56 && g.h > 44 ? 17 : 0;
        const avg = g.it.l.reduce((s, r) => s + r[per] * weight(r), 0) / g.it.v;
        if (head) html += `<div class="mksec" style="left:${g.x}px;top:${g.y}px;width:${g.w - 2}px" title="${esc(g.it.n)} ${sgn(avg)}">${esc(g.it.n)} ${sgn(avg)}</div>`;
        for (const t of treemap(g.it.l.map(r => ({ r, v: weight(r) })), g.x, g.y + head, g.w, g.h - head)) {
          const r = t.it.r, tw = t.w - 2, th = t.h - 2;
          if (tw < 1 || th < 1) continue;
          const fs = Math.max(10, Math.min(22, tw / (r.t.length * 0.72), th / 2.4));
          const fits = r.t.length * fs * 0.68 <= tw && fs * 1.25 <= th, two = fits && th >= fs * 2.3 && tw >= 40;
          html += `<a class="mkt" href="${href(r.s)}" data-s="${esc(r.s)}" aria-label="${esc(r.n)} ${sgn(r[per])}" style="left:${t.x}px;top:${t.y}px;width:${tw}px;height:${th}px;background:${color(r[per], full)};font-size:${fs}px">${fits ? `<b>${esc(r.t)}</b>${two ? `<span>${sgn(r[per])}</span>` : ""}` : ""}</a>`;
        }
      }
      box.innerHTML = html || '<p class="muted">Brak danych dla tego rynku.</p>';
      const hint = small() ? "Dotknij spółki, żeby zobaczyć szczegóły." : "Najedź na spółkę, żeby zobaczyć szczegóły. Kliknięcie otwiera wykres.";
      info.innerHTML = hint;
      const bySym = Object.fromEntries(shown.map(r => [r.s, r]));
      const pick = el => { const r = el && bySym[el.dataset.s]; if (!r) return; box.querySelectorAll(".mkt.on").forEach(x => x.classList.remove("on")); el.classList.add("on");
        info.innerHTML = `<div class="row spread"><span>${tip(r)}</span>${small() ? `<a class="btn" href="${href(r.s)}">Wykres →</a>` : ""}</div>`; };
      box.onpointerover = e => { if (e.pointerType === "mouse") pick(e.target.closest(".mkt")); };
      box.onfocusin = e => pick(e.target.closest(".mkt"));
      box.onclick = e => { const el = e.target.closest(".mkt"); if (el && small()) { e.preventDefault(); pick(el); } };
      document.getElementById("mkNote").innerHTML = `<div class="mkscale"><span>−${full}%</span><i style="background:linear-gradient(90deg,${mix(NEUTRAL, DOWN, 1)},${mix(NEUTRAL, NEUTRAL, 0)},${mix(NEUTRAL, UP, 1)})"></i><span>+${full}%</span></div>
        Wielkość kafelka to ${byCap ? "wartość firmy na giełdzie" : "średni dzienny obrót z 20 sesji"}, kolor to zmiana kursu.${shown.length < rows.length ? ` Na mapie jest ${shown.length} największych z ${rows.length} spółek, reszta w <a href="#/skaner">skanerze</a>.` : ""}${mk === "gpw" ? " GPW: WIG20 i mWIG40, w trakcie sesji z opóźnieniem ok. 15 min." : ""}${mk === "us" || mk === "ndx" ? " W trakcie sesji część spółek pokazuje poprzednie zamknięcie." : ""}`;
      const have = rows.filter(r => r[per] != null).sort((a, b) => b[per] - a[per]);
      const list = (t, l) => `<div class="card"><h3>${t} <span class="muted small">${PER[per][0].toLowerCase()} · ${esc(MK[mk][0])}</span></h3><table><tbody>${l.map(r => `<tr class="click" onclick="location.hash='${href(r.s)}'"><td class="wrap">${esc(r.n)} <span class="muted small">${esc(r.t)}</span></td><td class="num">${num(r.p)} ${CUR[r.m]}</td><td class="num">${pct(r[per])}</td></tr>`).join("") || '<tr><td class="muted">brak</td></tr>'}</tbody></table></div>`;
      document.getElementById("mkMoves").innerHTML = list("🚀 Największe wzrosty", have.filter(r => r[per] > 0).slice(0, 8)) + list("📉 Największe spadki", have.filter(r => r[per] < 0).slice(-8).reverse());
    };
    bindSeg("mkM", "mk-market", draw); bindSeg("mkP", "mk-per", draw);
    draw();
    let w = innerWidth;
    onresize = () => { if (document.getElementById("mkMap")) { if (innerWidth !== w) { w = innerWidth; draw(); } } else onresize = null; };
  }

  // kafelek na ekranie Dziś
  async function homeTile() {
    const all = await get("market.json").catch(() => null);
    if (!all) return "";
    const line = (l, f) => { const r = all.filter(x => f(x) && x.d1 != null).sort((a, b) => b.d1 - a.d1); if (r.length < 2) return "";
      const a = r[0], b = r[r.length - 1]; return `${l}: ${esc(a.t)} ${pct(a.d1)} · ${esc(b.t)} ${pct(b.d1)}`; };
    return `<a class="tcard" href="#/rynek"><div class="k">🗺️ Mapa rynku</div><div class="s" style="line-height:1.6;color:var(--text)">${[line("USA", r => r.sp), line("GPW", r => r.m === "GPW")].filter(Boolean).join("<br>")}</div></a>`;
  }

  // --- skaner -----------------------------------------------------------------------------------
  // [id, napis, warunek, grupa wykluczająca się, potrzebuje danych finansowych]
  const FILTERS = [
    ["up", "Nad EMA 200", r => r.ema > 0, "ema"], ["down", "Pod EMA 200", r => r.ema < 0, "ema"],
    ["hi", "Blisko rocznego szczytu", r => r.hi != null && r.hi >= -3, "yr"], ["lo", "Blisko rocznego dołka", r => r.lo != null && r.lo <= 3, "yr"],
    ["os", "RSI poniżej 30", r => r.rsi != null && r.rsi < 30, "rsi"], ["ob", "RSI powyżej 70", r => r.rsi > 70, "rsi"],
    ["vol", "Obrót 2× większy niż zwykle", r => r.vol >= 2],
    ["mup", "Miesiąc +10% i więcej", r => r.m1 >= 10, "m"], ["mdn", "Miesiąc −10% i mniej", r => r.m1 != null && r.m1 <= -10, "m"],
    ["pe", "C/Z poniżej 15", r => r.pe != null && r.pe < 15, null, "pe"], ["dy", "Dywidenda od 3%", r => r.dy >= 3, null, "dy"],
    ["cap", "Duża firma (od 10 mld)", r => r.cap >= 1e10, null, "cap"],
  ];
  async function viewScreener() {
    const all = await get("market.json");
    let st = {};
    try { st = JSON.parse(localStorage.getItem("mk-scan") || "{}") || {}; } catch { /* domyślnie bez filtrów */ }
    let on = new Set(Array.isArray(st.on) ? st.on : ["up", "hi"]), sec = st.sec || "";
    const secs = [...new Set(all.map(r => r.sec))].sort((a, b) => a.localeCompare(b, "pl"));
    $v().innerHTML = `${seg("skaner")}
      <div class="row">${marketBar(market())}<select id="scSec" class="trsel" aria-label="Branża"><option value="">Wszystkie branże</option>${secs.map(s => `<option ${s === sec ? "selected" : ""}>${esc(s)}</option>`).join("")}</select></div>
      <div class="toolbar" id="scF"></div>
      <div id="scOut"></div>
      <p class="small muted">Filtry się łączą: spółka musi spełniać wszystkie zaznaczone. Skaner pomaga znaleźć spółki do obejrzenia, ale nie daje sygnałów:
        samo RSI czy EMA 200 trafiało w naszych testach mniej więcej tak często jak rzut monetą (<a href="#/analiza">sprawdź statystyki</a>).
        C/Z, dywidenda i wartość firmy pochodzą z Yahoo, są odświeżane co ok. tydzień i dla mniejszych spółek z GPW bywają niepełne.</p>`;
    const draw = () => {
      const base = all.filter(MK[market()][1]);
      const cover = k => base.filter(r => r[k] != null).length >= base.length * 0.2;
      const has = { pe: cover("pe"), dy: cover("dy"), cap: cover("cap") };
      const F = FILTERS.filter(f => !f[4] || has[f[4]]);
      const act = F.filter(f => on.has(f[0]));
      const out = base.filter(r => (!sec || r.sec === sec) && act.every(f => f[2](r))).sort((a, b) => (b.cap || b.to || 0) - (a.cap || a.to || 0));
      document.getElementById("scF").innerHTML = F.map(f => `<button data-f="${f[0]}" aria-pressed="${on.has(f[0])}" class="${on.has(f[0]) ? "on" : ""}">${esc(f[1])}</button>`).join("") + (act.length || sec ? '<button data-f="">✕ wyczyść</button>' : "");
      const cap = r => r.cap == null ? '<td class="num" data-v="-1">–</td>' : `<td class="num" data-v="${Math.round(r.cap / 1e6)}">${num(r.cap / 1e9, r.cap >= 1e11 ? 0 : 1)} mld</td>`;
      const cell = (x, h, miss = "-9999") => `<td class="num" data-v="${x == null ? miss : String(x).replace(".", ",")}">${h}</td>`;
      document.getElementById("scOut").innerHTML = `<h2>${out.length} ${out.length === 1 ? "spółka" : [2, 3, 4].includes(out.length % 10) && ![12, 13, 14].includes(out.length % 100) ? "spółki" : "spółek"} <span class="muted small">z ${base.length} · ${esc(MK[market()][0])} · ceny w ${CUR[base[0]?.m] || ""}</span></h2>
        ${out.length ? `<div class="tablewrap symlist"><table class="scan"><thead><tr><th>Spółka</th><th class="num">Kurs</th><th class="num">Dzień</th><th class="num">Miesiąc</th><th class="num" title="Ile kurs jest nad (+) albo pod (−) średnią EMA z 200 sesji">Do EMA 200</th><th class="num" title="Ile brakuje do najwyższej ceny z roku">Od szczytu</th><th class="num">RSI</th><th class="num" title="Obrót z ostatniej zamkniętej sesji wobec średniej z 20 poprzednich">Obrót</th>${has.pe ? '<th class="num" title="Cena do zysku na akcję">C/Z</th>' : ""}${has.dy ? '<th class="num">Dywid.</th>' : ""}${has.cap ? '<th class="num">Wartość</th>' : ""}</tr></thead><tbody>
          ${out.map(r => `<tr class="click" onclick="location.hash='${href(r.s)}'"><td><b>${esc(r.t)}</b> ${esc(r.n.length > 22 ? r.n.slice(0, 21) + "…" : r.n)}</td>${cell(r.p, num(r.p))}${cell(r.d1, pct(r.d1))}${cell(r.m1, pct(r.m1))}${cell(r.ema, pct(r.ema))}${cell(r.hi, r.hi == null ? "–" : sgn(r.hi))}${cell(r.rsi, num(r.rsi, 0))}${cell(r.vol, r.vol == null ? "–" : num(r.vol, 1) + "×")}${has.pe ? cell(r.pe, r.pe == null ? (r.loss ? '<span class="muted">strata</span>' : "–") : num(r.pe, 1)) : ""}${has.dy ? cell(r.dy, r.dy == null ? "–" : r.dy ? num(r.dy, 1) + "%" : "brak") : ""}${has.cap ? cap(r) : ""}</tr>`).join("")}</tbody></table></div>`
          : '<p class="card muted">Żadna spółka nie spełnia wszystkich warunków naraz. Odznacz któryś filtr.</p>'}`;
      localStorage.setItem("mk-scan", JSON.stringify({ on: [...on], sec }));
    };
    bindSeg("mkM", "mk-market", draw);
    document.getElementById("scSec").onchange = e => { sec = e.target.value; draw(); };
    document.getElementById("scF").onclick = e => {
      const b = e.target.closest("button"); if (!b) return;
      const id = b.dataset.f;
      if (!id) { on = new Set(); sec = ""; document.getElementById("scSec").value = ""; }
      else if (on.has(id)) on.delete(id);
      else { const g = FILTERS.find(f => f[0] === id)[3]; if (g) FILTERS.filter(f => f[3] === g).forEach(f => on.delete(f[0])); on.add(id); }
      draw();
    };
    draw();
  }

  // --- alerty -----------------------------------------------------------------------------------
  const FB = { project: "wyszukiwarka-mieszkan", key: "AIzaSyCWPm4HBU9b2oIuamit9ocsZz8tlOM3mSs" };
  const CODE = "alert-space", OK = /^[0-9a-f]{40}$/, MAX = 50;
  const code = () => { const c = localStorage.getItem(CODE); return OK.test(c || "") ? c : null; };
  const url = (id, q = "") => `https://firestore.googleapis.com/v1/projects/${FB.project}/databases/(default)/documents/spaces/${code()}/profiles${id ? "/" + id : ""}?key=${FB.key}${q}`;
  async function api(method, u, fields) {
    let r;
    try { r = await fetch(u, { method, cache: "no-store", headers: fields ? { "Content-Type": "application/json" } : {}, body: fields ? JSON.stringify({ fields }) : undefined }); }
    catch { throw new Error("Brak połączenia. Sprawdź internet i spróbuj jeszcze raz."); }
    if (!r.ok) throw new Error(`Baza alertów nie odpowiada (${r.status}). Spróbuj za chwilę.`);
    return r.json();
  }
  const S = v => ({ stringValue: String(v) });
  async function alerts() {
    const out = []; let tok = "";
    do {
      const j = await api("GET", url("", `&pageSize=300${tok ? `&pageToken=${encodeURIComponent(tok)}` : ""}`));
      for (const d of j.documents || []) {
        const f = d.fields || {};
        if (f.archived?.booleanValue) continue;
        try {
          const c = JSON.parse(f.criteria.stringValue);
          if (c.v > 0) out.push({ id: d.name.split("/").pop(), sym: f.name.stringValue, v: c.v, dir: c.dir, at: f.createdAt?.stringValue || "", hit: f.lastReviewAt?.stringValue || "", price: f.lastReviewNote?.stringValue || "" });
        } catch { /* uszkodzony wpis pomijamy */ }
      }
      tok = j.nextPageToken;
    } while (tok);
    return out.sort((a, b) => b.at.localeCompare(a.at));
  }
  const now = () => new Date().toISOString().slice(0, 19) + "Z";
  const add = (sym, v, dir) => { const a = new Uint8Array(10); crypto.getRandomValues(a);
    return api("POST", url("", `&documentId=${[...a].map(x => (x % 36).toString(36)).join("")}`), { name: S(sym), criteria: S(JSON.stringify({ v, dir })), createdAt: S(now()), archived: { booleanValue: false } }); };
  const drop = id => api("PATCH", url(id, "&updateMask.fieldPaths=archived&currentDocument.exists=true"), { archived: { booleanValue: true } });
  const when = s => s ? new Date(s).toLocaleString("pl-PL", { timeZone: "Europe/Warsaw", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
  const arrow = d => d === "up" ? "⬆ gdy dojdzie do" : "⬇ gdy spadnie do";
  const connect = `<div class="card"><h3>🔔 Połącz aplikację z alertami</h3>
      <p class="small">Bot wysłał Ci na Telegram wiadomość „Alerty cenowe w aplikacji”. Otwórz link z niej na tym urządzeniu albo wklej tu kod. Wystarczy raz.</p>
      <form id="alCode" class="row"><input class="alin" name="c" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Kod z Telegrama" aria-label="Kod z Telegrama"><button class="btn primary">Połącz</button></form>
      <p class="small warn" id="alErr" hidden></p></div>`;
  function bindConnect(root, done) {
    const f = root.querySelector("#alCode"); if (!f) return;
    f.onsubmit = e => { e.preventDefault();
      const c = (f.c.value.match(/[0-9a-f]{40}/i) || [""])[0].toLowerCase();
      if (!OK.test(c)) { const p = root.querySelector("#alErr"); p.hidden = false; p.textContent = "To nie wygląda na kod z Telegrama. Skopiuj go w całości (40 znaków)."; return; }
      localStorage.setItem(CODE, c); done(); };
  }

  async function viewAlerts(a, b) {
    if (a === "kod") {
      // kod od razu znika z adresu (adres trafia m.in. do zgłoszeń błędów)
      history.replaceState(null, "", "#/alerty");
      if (OK.test(b || "")) localStorage.setItem(CODE, b);
    }
    const top = `${seg("alerty")}`;
    if (!code()) { $v().innerHTML = top + connect; bindConnect($v(), () => viewAlerts()); return; }
    const [list, syms] = await Promise.all([alerts(), get("symbols.json").catch(() => [])]);
    if (!/^#\/alerty/.test(location.hash)) return;
    const S1 = Object.fromEntries(syms.map(s => [s.symbol, s]));
    const unit = s => !s ? "" : s.segment === "INDEX" ? (/ETF/.test(s.name) ? "zł" : "pkt") : CUR[s.market] || "";
    const row = x => { const s = S1[x.sym]; const far = s?.close ? (x.v / (s.live?.price || s.close) - 1) * 100 : null;
      return `<div class="card alrow"><div class="row spread"><a href="${href(x.sym)}"><b>${esc(s?.name || x.sym)}</b></a><button data-del="${esc(x.id)}" aria-label="Usuń alert ${esc(s?.name || x.sym)}">Usuń</button></div>
        <div>${arrow(x.dir)} <b>${num(x.v)} ${unit(s)}</b></div>
        <div class="small muted">${x.hit ? `✅ zadziałał ${when(x.hit)}` : `${far == null ? "" : `od ostatniej ceny ${sgn(far)} · `}ustawiony ${when(x.at)}`}</div></div>`; };
    const live = list.filter(x => !x.hit), done = list.filter(x => x.hit).sort((p, q) => q.hit.localeCompare(p.hit)).slice(0, 20);
    $v().innerHTML = `${top}
      <p class="small muted">Gdy cena dotknie poziomu, dostaniesz wiadomość na Telegram, także przy zamkniętej aplikacji. Każdy alert działa raz.
        Nowy ustawisz na wykresie spółki lub indeksu, przyciskiem 🔔 Alert.</p>
      <p><a class="btn primary" href="#/chart">Wybierz spółkę →</a></p>
      <h2>Czekają <span class="muted small">${live.length}</span></h2>
      ${live.length ? `<div class="grid">${live.map(row).join("")}</div>` : '<p class="muted">Nie masz teraz żadnych alertów.</p>'}
      ${done.length ? `<h2>Zadziałały</h2><div class="grid">${done.map(row).join("")}</div>` : ""}
      <details class="small" style="margin-top:16px"><summary class="muted">Jak to działa i inne urządzenia</summary>
        <p>Ceny są sprawdzane mniej więcej co minutę w godzinach sesji (GPW 9:00–17:05, Xetra 9:00–17:35, USA 15:30–22:00). GPW przychodzi z opóźnieniem ok. 15 minut, więc alert też.
          Indeksy sprawdzamy według samego indeksu, a cena CFD w XTB bywa od niego przesunięta o kilkadziesiąt punktów.</p>
        <p>Na innym urządzeniu otwórz ten sam link z Telegrama. <button id="alOff">Odłącz to urządzenie</button></p></details>`;
    $v().querySelectorAll("[data-del]").forEach(x => { x.onclick = async () => { x.disabled = true; try { await drop(x.dataset.del); await viewAlerts(); } catch (e) { x.disabled = false; x.textContent = "Nie udało się, spróbuj jeszcze raz"; } }; });
    document.getElementById("alOff").onclick = () => { localStorage.removeItem(CODE); viewAlerts(); };
  }

  // wykres spółki: przycisk 🔔, panel pod wykresem, linie czynnych alertów
  let F = null, mine = [], picking = false;
  const COL = "#f2c14e";
  function lines() {
    const ch = window.appChart; if (!F || !ch || !document.getElementById("alBox")) return;
    ch.removeOverlay({ groupId: "alerty" });
    for (const x of mine) ch.createOverlay({ name: "horizontalStraightLine", groupId: "alerty", lock: true, points: [{ value: x.v }],
      styles: { line: { color: COL, style: "dashed", size: 1 }, text: { color: COL } } });
  }
  function lastPrice(f) {
    if (f.live?.price) return f.live.price;
    const d = f.bars.at(-1), i = (f.intraday || []).at(-1);
    return i && d && i[0] > d[0] + 864e5 ? i[4] : d?.[4];
  }
  async function chartAlerts(f) {
    F = f; mine = []; picking = false;
    const btn = document.getElementById("alBtn"), box = document.getElementById("alBox");
    if (!btn || !box) return;
    const same = () => F === f && document.body.contains(box);
    const reload = async () => { const l = await alerts(); if (!same()) return; mine = l.filter(x => x.sym === f.symbol && !x.hit); lines(); btn.textContent = mine.length ? `🔔 Alert (${mine.length})` : "🔔 Alert"; return l; };
    if (code()) reload().catch(() => {});
    const price = lastPrice(f);
    const parse = s => { const x = parseFloat(String(s).replace(/[\s\u00a0]/g, "").replace(",", ".")); return x > 0 && isFinite(x) ? x : null; };
    const unpick = () => { picking = false; window.appChart?.removeOverlay?.({ groupId: "alertpick" }); };
    const show = (msg = "", bad = false) => {
      if (!code()) { box.innerHTML = connect; bindConnect(box, () => { reload().catch(() => {}); show(); }); return; }
      box.innerHTML = `<div class="row spread"><h3>🔔 Alert cenowy</h3><button id="alX" aria-label="Zamknij">✕</button></div>
        <form id="alNew" class="row"><label class="small">Poziom <input class="alin num" name="v" inputmode="decimal" autocomplete="off" value="${num(price).replace(/[\s\u00a0]/g, "")}"> ${esc(f.currency)}</label>
          <button type="button" id="alPick">Wskaż na wykresie</button><button class="btn primary" id="alSave">Ustaw alert</button></form>
        <p class="small ${bad ? "warn" : "muted"}" id="alMsg">${msg ? esc(msg) : `Teraz ${num(price)} ${esc(f.currency)}. Gdy cena dotknie poziomu, dostaniesz wiadomość na Telegram.`}</p>
        ${mine.map(x => `<div class="row spread small"><span>${arrow(x.dir)} <b>${num(x.v)} ${esc(f.currency)}</b></span><button data-del="${esc(x.id)}">Usuń</button></div>`).join("")}
        <p class="small"><a href="#/alerty">Wszystkie alerty →</a></p>`;
      const form = box.querySelector("#alNew"), say = (t, w) => { const m = box.querySelector("#alMsg"); m.textContent = t; m.className = `small ${w ? "warn" : "muted"}`; };
      const describe = () => { const v = parse(form.v.value); if (v) say(v === price ? `To jest obecna cena (${num(price)} ${f.currency}). Wpisz wyższą albo niższą.` : `${v > price ? "⬆ Damy znać, gdy kurs dojdzie do" : "⬇ Damy znać, gdy kurs spadnie do"} ${num(v)} ${f.currency} (${sgn((v / price - 1) * 100)} od obecnej ceny).`); };
      form.v.oninput = describe;
      box.querySelector("#alX").onclick = () => { unpick(); box.hidden = true; };
      box.querySelector("#alPick").onclick = () => {
        unpick();
        const set = ({ overlay }) => { const v = overlay.points?.[0]?.value; if (v > 0 && box.contains(form)) { form.v.value = num(v).replace(/[\s\u00a0]/g, ""); describe(); } };
        picking = true;                       // dotknięcie wykresu ma wskazać poziom, a nie otworzyć opis sygnału
        window.appChart.createOverlay({ name: "horizontalStraightLine", groupId: "alertpick", styles: { line: { color: COL, size: 2 } }, onDrawEnd: set, onPressedMoveEnd: set });
        say("Dotknij wykresu na wybranym poziomie. Linię możesz potem przesunąć.");
        document.getElementById("kchart").scrollIntoView({ behavior: "smooth", block: "nearest" });
      };
      form.onsubmit = async e => {
        e.preventDefault();
        const v = parse(form.v.value);
        if (!v) return say("Wpisz poziom ceny, np. 120,50.", true);
        if (v === price) return say("To jest obecna cena. Wpisz wyższą albo niższą.", true);
        const b = box.querySelector("#alSave"); b.disabled = true;
        try {
          const l = await alerts();
          if (l.filter(x => !x.hit).length >= MAX) throw new Error(`Masz już ${MAX} alertów. Usuń któryś, żeby dodać nowy.`);
          const dir = v > price ? "up" : "down";
          if (!l.some(x => !x.hit && x.sym === f.symbol && x.v === v && x.dir === dir)) await add(f.symbol, v, dir);
          unpick(); await reload();
          if (same()) show(`Ustawione: ${num(v)} ${f.currency}. Wiadomość przyjdzie na Telegram.`);
        } catch (err) { b.disabled = false; say(err.message, true); }
      };
      box.querySelectorAll("[data-del]").forEach(x => { x.onclick = async () => { x.disabled = true; try { await drop(x.dataset.del); await reload(); show("Alert usunięty."); } catch (err) { x.disabled = false; say(err.message, true); } }; });
    };
    btn.onclick = () => { box.hidden = !box.hidden; if (box.hidden) unpick(); else { show(); box.scrollIntoView({ behavior: "smooth", block: "nearest" }); } };
  }

  window.MARKET = { seg, viewMap, viewScreener, viewAlerts, chartAlerts, lines, homeTile, isPicking: () => picking };
})();
