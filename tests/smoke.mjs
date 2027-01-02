// Samotest aplikacji: otwiera każdy widok (pulpit, lista spółek, wykres we wszystkich interwałach i zakresach,
// wskaźniki, strategie, każda wersja, historia) i okno zgłoszeń. Pada na każdym błędzie JavaScript.
// Wymaga zbudowanej strony: cp -r app/. _site/ && python -m bot.cli export --out _site/data
// Uruchom: node tests/smoke.mjs [katalog=_site]  (sam startuje serwer na wolnym porcie)
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", process.argv[2] || "_site");
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json", ".css": "text/css",
  ".png": "image/png", ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json" };
const srv = http.createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, "http://x").pathname).replace(/^\/trading-bot/, "");
  if (p.endsWith("/")) p += "index.html";
  const f = path.join(ROOT, p);
  if (!f.startsWith(ROOT) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { "Content-Type": TYPES[path.extname(f)] || "application/octet-stream" });
  fs.createReadStream(f).pipe(res);
});
await new Promise((r) => srv.listen(0, r));
const URL0 = `http://localhost:${srv.address().port}/trading-bot/`;

const fails = [];
let checks = 0;
const ok = (cond, msg) => { checks++; if (!cond) fails.push(msg); };
const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, serviceWorkers: "block" });
const posted = [];
await ctx.route(/^https:\/\/(?!localhost)/, async (route) => {
  const u = route.request().url();
  if (u.includes("firestore.googleapis.com")) {
    if (route.request().method() === "POST") { posted.push(route.request().postDataJSON()); return route.fulfill({ json: { name: "x/y" } }); }
    return route.fulfill({ json: { documents: [{ name: "a/b/test1", fields: { opis: { stringValue: "Test" }, status: { stringValue: "nie-blad" }, odpowiedz: { stringValue: "Odp" }, createdAt: { stringValue: "2026-12-15T10:00:00Z" } } }] } });
  }
  if (u.includes("finnhub.io/api/v1/quote")) return route.fulfill({ json: { c: 610, pc: 600, o: 605, h: 612, l: 601, t: 0 } });
  return route.fulfill({ status: 204, body: "" });
});

// Finnhub na żywo: podstawiony WebSocket (bez sieci), żeby test nie zależał od zewnętrznej usługi
if (ctx.routeWebSocket) await ctx.routeWebSocket(/finnhub\.io/, () => {});
const page = await ctx.newPage();
const errs = [];
page.on("pageerror", (e) => errs.push(e.message));
page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errs.push(m.text()); });
const check = (name) => { ok(!errs.length, `${name}: ${errs.join(" | ")}`); errs.length = 0; };
async function go(hash, name, selector) {
  await page.goto(URL0 + hash);
  await page.waitForLoadState("networkidle");
  if (selector) ok(await page.waitForSelector(selector, { timeout: 8000 }).catch(() => null), `${name}: brak elementu ${selector}`);
  ok(!(await page.textContent("#view")).includes("Nie udało się wczytać"), `${name}: błąd wczytywania danych`);
  check(name);
}

await go("#/", "Dziś", ".today .tcard");
ok((await page.textContent(".hometop")).includes("Wynik dnia") && (await page.textContent(".daysent")).length > 20, "Dziś: brak wyniku dnia albo zdania o dniu na górze");
ok(!(await page.textContent("#fresh")).includes("Brak danych"), "Pasek świeżości: brak danych");
await go("#/chart", "Lista spółek", "#rows tr");
{ // sortowanie po kolumnie „Dzień” (klik w nagłówek, drugi klik odwraca)
  const col = async () => page.$$eval("#rows tr", (rs) => rs.map((r) => parseFloat(r.cells[4].textContent.replace(/[^\d,+\-−]/g, "").replace(",", ".").replace("−", "-"))).filter((x) => !Number.isNaN(x)));
  await page.click("thead th:nth-child(5)");
  const d1 = await col();
  await page.click("thead th:nth-child(5)");
  const d2 = await col();
  const sorted = (a, f) => a.every((x, i) => !i || f(a[i - 1], x));
  ok(d1.length > 3 && sorted(d1, (a, b) => a >= b) && sorted(d2, (a, b) => a <= b), "Sortowanie tabeli po kolumnie nie działa");
  check("Sortowanie");
}
const syms = await page.$$eval("#rows tr", (rows) => rows.map((r) => r.getAttribute("onclick").match(/chart\/([^']+)/)[1]));
ok(syms.length > 20, `Lista spółek: tylko ${syms.length}`);
await page.fill("#q", "orlen");
ok((await page.$$("#rows tr")).length >= 1, "Szukaj: nie znajduje Orlenu");
check("Szukaj");

// wykres: pierwsza spółka ze wszystkimi przyciskami, co dziesiąta na szybko
for (const [i, s] of syms.entries()) {
  if (i % 25) continue;
  await go(`#/chart/${s}`, `Wykres ${s}`, "#kchart canvas");
  if (i > 0) continue;
  for (const b of await page.$$eval("[data-per]:not([disabled])", (x) => x.map((e) => e.dataset.per))) {
    await page.click(`[data-per="${b}"]`); await page.waitForTimeout(150); check(`Wykres ${s} ${b}`);
  }
  if (await page.$(".sig")) {
    await page.click('[data-per="W1"]'); await page.waitForTimeout(200);
    ok(await page.evaluate(() => window.appChart.getOverlays({ groupId: "auto" }).length > 0), "Sygnały: brak znaczników na W1");
  }
  {
    // sygnał z dnia D na świecach intraday: ostatnia świeca dnia; kupno: pierwsza świeca dnia
    const r = await page.evaluate(() => {
      const d0 = Date.UTC(2026, 11, 14, 8, 0), bars = [0, 1, 2, 3].map((k) => [d0 + k * 2 * 36e5, 1, 2, 0.5, 1.5]).concat([[Date.UTC(2026, 11, 15, 8, 0), 1, 2, 0.5, 1.5]]);
      const at = window.__markerLocator({ market: "GPW" }, bars, "H1");
      return [at("2026-12-14", "last")[0] === bars[3][0], at("2026-12-14", "first")[0] === bars[0][0], at("2026-12-13", "last") === null];
    });
    ok(r.every(Boolean), `Sygnały na interwałach intraday: złe świece ${r}`);
  }
  await page.click('[data-per="D1"]');
  const count = () => page.$$eval("#kchart canvas", (c) => c.length);
  const before = await count();
  for (const k of ["rsi", "macd"]) await page.click(`[data-ind="${k}"]`);
  const more = await count();
  for (const k of ["rsi", "macd"]) await page.click(`[data-ind="${k}"]`);
  const after = await count();
  ok(more > before && after === before, `Wskaźniki: włącz/wyłącz nie działa (${before} → ${more} → ${after})`);
  if (await page.isHidden("#indbar")) await page.click("#indtoggle");
  for (const m of ["signals", "trades", "signals", "trades"]) await page.click(`[data-mark="${m}"]`);
  if (await page.$(".sig")) { await page.click(".sig"); ok(await page.isVisible("#sigbox"), "Klik w opis sygnału: brak okienka z wyjaśnieniem"); }
  check(`Wykres ${s} przyciski`);
}

{
  // ostrzeżenie o wynikach spółki: podstawione terminy (bliski, przedział, daleki, miniony)
  // dzień liczony w strefie giełdy spółki – tak jak w aplikacji (earnInfo): GPW/Xetra wg Warszawy, reszta wg Nowego Jorku.
  // Wcześniej wszystko wg Nowego Jorku, więc między północą w Warszawie a północą w NY „jutro” dla spółki z GPW
  // wychodziło „dziś” i samotest padał (nocne publikacje 24–26.12.2026).
  const tzOf = (s) => (/\.(WA|DE)$/.test(s || "") ? "Europe/Warsaw" : "America/New_York");
  const day = (n, s) => new Date(Date.parse(new Intl.DateTimeFormat("en-CA", { timeZone: tzOf(s) }).format(new Date())) + n * 864e5).toISOString().slice(0, 10);
  const vs = await (await fetch(`${URL0}data/variants.json`)).json();
  const held = vs.filter((v) => v.role !== "retired").flatMap((v) => v.positions.map((p) => p.symbol))[0];
  const E = { AAPL: [day(3)], MSFT: [day(2), day(6)], NVDA: [day(40)], AMZN: [day(-1)], "PKN.WA": [day(4, "PKN.WA")], ...(held ? { [held]: [day(1, held)] } : {}) };
  await page.route(/data\/earnings\.json/, (r) => r.fulfill({ json: E }));
  await page.reload();
  // widok może się jeszcze dorysować (np. notowania na żywo w publikacji) – czekamy chwilę na oczekiwany napis
  const waitView = (re) => page.waitForFunction(([src, fl]) => new RegExp(src, fl).test(document.querySelector("#view")?.textContent || ""), [re.source, re.flags], { timeout: 5000 }).catch(() => null);
  const text = async (s, re) => { await go(`#/chart/${s}`, `Wyniki ${s}`, "#kchart canvas"); if (re) await waitView(re); return page.textContent("#view"); };
  ok(/Uwaga, wyniki za 3 dni/.test(await text("AAPL", /Uwaga, wyniki za 3 dni/)), "Wyniki spółki: brak ostrzeżenia przy bliskim terminie");
  ok(/Uwaga, wyniki między/.test(await text("MSFT", /Uwaga, wyniki między/)), "Wyniki spółki: brak ostrzeżenia przy przedziale dat");
  const far = await text("NVDA", /Najbliższe wyniki kwartalne/);
  ok(/Najbliższe wyniki kwartalne/.test(far) && !/Uwaga, wyniki/.test(far), "Wyniki spółki: zły opis dalekiego terminu");
  ok(/Uwaga, wyniki.*Termin wg Yahoo jest przybliżony/.test(await text("PKN.WA", /Uwaga, wyniki.*Termin wg Yahoo jest przybliżony/)), "Wyniki spółki: brak dopisku o przybliżonym terminie GPW");
  ok(!/yniki kwartalne|Uwaga, wyniki/.test(await text("AMZN")), "Wyniki spółki: pokazuje miniony termin");
  if (held) { await go("#/", "Pulpit z wynikami", ".today"); await waitView(/wyniki jutro/); ok(/wyniki jutro/.test(await page.textContent("#view")), "Wyniki spółki: brak znaku przy otwartej pozycji"); }
  await page.unroute(/data\/earnings\.json/);
  await page.reload(); await page.waitForTimeout(800);
}
// mapa rynku i skaner
await go("#/rynek", "Mapa rynku", ".mkt");
ok((await page.$$(".mkt")).length > 100, "Mapa rynku: za mało spółek na mapie S&P 500");
for (const k of ["gpw", "dax", "ndx", "us"]) { await page.click(`#mkM [data-k="${k}"]`); ok((await page.$$(".mkt")).length > 20, `Mapa rynku: pusto dla ${k}`); }
await page.click('#mkP [data-k="m1"]');
ok((await page.$$("#mkMoves tr.click")).length >= 8, "Mapa rynku: brak listy największych ruchów");
{
  const over = await page.evaluate(() => { const b = document.getElementById("mkMap").getBoundingClientRect(); return [...document.querySelectorAll(".mkt")].filter((x) => { const r = x.getBoundingClientRect(); return r.right > b.right + 1 || r.bottom > b.bottom + 1; }).length; });
  ok(!over, `Mapa rynku: ${over} kafelków wychodzi poza mapę`);
}
check("Mapa rynku");
await go("#/skaner", "Skaner", "#scF button");
{
  await page.evaluate(() => localStorage.removeItem("mk-scan")); await page.reload(); await page.waitForSelector("#scF button");
  const count = async () => parseInt(await page.textContent("#scOut h2"), 10);
  if (await page.$('#scF [data-f=""]')) await page.click('#scF [data-f=""]');
  const all = await count();
  await page.click('#scF [data-f="up"]'); const up = await count();
  await page.click('#scF [data-f="down"]'); const down = await count();
  ok(all > 400 && up > 0 && down > 0 && up + down <= all, `Skaner: filtry EMA 200 nie działają (${all}, ${up}, ${down})`);
  ok(await page.$eval('#scF [data-f="up"]', (b) => !b.classList.contains("on")), "Skaner: sprzeczne filtry włączone naraz");
  await page.click('#scF [data-f=""]');
  check("Skaner");
}
// alerty cenowe: dodanie na wykresie, linia, lista, usunięcie (wszystko w przeglądarce)
const local = (k) => page.evaluate((k) => JSON.parse(localStorage.getItem(k) || "[]"), k);
{
  await go(`#/alerty/kod/${"ab".repeat(20)}`, "Alerty ze starego linku", 'a[href="#/chart"].primary');
  ok(/#\/alerty$/.test(page.url()), "Alerty: stary kod zostaje w adresie strony");
  await go("#/chart/PKN.WA", "Alert na wykresie", "#kchart canvas");
  await page.waitForTimeout(400);
  const last = await page.evaluate(() => window.appChart.getDataList().at(-1).close);
  await page.click("#alBtn");
  await page.fill("#alNew [name=v]", (last * 1.1).toFixed(2).replace(".", ",")); await page.click("#alSave");
  ok(/Ustawione/.test(await page.textContent("#alMsg")), "Alerty: brak potwierdzenia");
  const d = (await local("alerty"))[0];
  ok(d?.sym === "PKN.WA" && d.dir === "up" && Math.abs(d.v - last * 1.1) < 0.01, `Alerty: zły zapis ${JSON.stringify(d)}`);
  const lines = () => page.evaluate(() => window.appChart.getOverlays({ groupId: "alerty" }).length);
  ok(await lines() === 1, "Alerty: brak linii na wykresie");
  await page.click('[data-per="W1"]'); await page.waitForTimeout(300);
  ok(await lines() === 1, "Alerty: linia znika po zmianie interwału");
  await page.click('[data-per="D1"]');
  await go("#/alerty", "Lista alertów", ".alrow");
  await page.click(".alrow [data-del]"); await page.waitForTimeout(400);
  ok(!(await page.$(".alrow")) && !(await local("alerty")).length, "Alerty: usuwanie nie działa");
  check("Alerty");
}
// powiadomienia: alert dotknięty w nowych danych, sygnał CFD z eksportu, brak powtórek, lista pod dzwoneczkiem
{
  const reset = () => page.evaluate(() => { for (const k of ["powiadomienia", "powiadomienia-akcje", "alerty"]) localStorage.removeItem(k); });
  await reset(); await page.evaluate(() => localStorage.setItem("powiadomienia-cfg", JSON.stringify({ stocks: false })));
  await go("#/", "Powiadomienia", "#bell");
  const now = Date.now(); let day = "2099-01-01";
  await page.route(/data\/cfd\.json/, async (route) => {
    const r = await route.fetch(), j = await r.json(), m = j.markets.find((x) => x.id === "US100");
    m.today = { ...(m.today || { bars: [], prev_close: 100 }), date: day, trades: [
      { strategy: "noise1r", dir: 1, entry_t: now - 6 * 60e3, entry: 100, stop: 90, target: null, exit_t: null, open: true },
      { strategy: "orb30", dir: -1, entry_t: now - 3 * 3600e3, entry: 100, stop: 110, target: null, exit_t: now - 2 * 3600e3, reason: "stop", r: -1.1, open: false },
      { strategy: "mom", dir: 1, entry_t: now - 6 * 60e3, entry: 100, stop: 90, target: null, exit_t: null, open: true }] };
    await route.fulfill({ response: r, json: j });
  });
  await page.route(/data\/symbols\/PKN\.WA\.json/, async (route) => {
    const r = await route.fetch(), j = await r.json();
    j.intraday = [...(j.intraday || []), [now - 60e3, 50, 200, 40, 150, 1]];
    await route.fulfill({ response: r, json: j });
  });
  await page.evaluate((t) => localStorage.setItem("alerty", JSON.stringify([
    { id: "a1", sym: "PKN.WA", name: "Orlen", market: "GPW", unit: "zł", v: 180, dir: "up", at: t - 120e3, hit: null },
    { id: "a2", sym: "PKN.WA", name: "Orlen", market: "GPW", unit: "zł", v: 300, dir: "up", at: t - 120e3, hit: null }])), now);
  await page.evaluate(() => window.NOTIFY.sync(true));
  const l = (await local("powiadomienia")).map((x) => x.id);
  ok(l.includes("cfd|US100|noise1r|1|in") && l.includes("cfd|US100|orb30|-1|out") && !l.some((x) => x.includes("|mom|")), `Powiadomienia: złe sygnały CFD (${l})`);
  ok(l.includes("alert|a1") && !l.includes("alert|a2") && (await local("alerty")).find((x) => x.id === "a1").hit, `Powiadomienia: alert cenowy nie zadziałał (${l})`);
  const toasts = await page.$$eval("#toasts .toast b", (e) => e.map((x) => x.textContent));
  ok(toasts.length === 2 && toasts.some((t) => /KUP/.test(t)) && toasts.some((t) => /Orlen/.test(t)), `Powiadomienia: złe dymki (${toasts})`);
  const again = await page.evaluate((t) => { const n = JSON.parse(localStorage.powiadomienia).length, m = { id: "US100", xtb: "US100" }, s = { id: "noise1r", name: "x" };
    const dup = window.NOTIFY.cfdIn(m, s, { dir: 1, entry: 100, stop: 90, entryT: t - 60e3 }); return [dup, JSON.parse(localStorage.powiadomienia).length - n]; }, now);
  await page.evaluate(() => window.NOTIFY.sync(true));
  ok(again[0] === false && again[1] === 0 && (await local("powiadomienia")).length === l.length, "Powiadomienia: ten sam sygnał zgłoszony dwa razy");
  ok(await page.$("#bell b"), "Powiadomienia: brak licznika na dzwoneczku");
  await page.click("#bell");
  ok(await page.$$eval("#bellPanel .bellit", (e) => e.length) === l.length && !(await page.$("#bell b")), "Powiadomienia: zła lista pod dzwoneczkiem");
  await page.click("#bellS");
  ok(/wyłączony/.test(await page.textContent("#bellS")), "Powiadomienia: nie da się wyłączyć dźwięku");
  await page.click("#bellC"); await page.evaluate(() => window.NOTIFY.sync(true));
  ok(!(await page.$("#bellPanel .bellit")), "Powiadomienia: wyczyszczone wracają na listę");
  // przypomnienie 15 min przed końcem sesji, także skróconej (27.11.2026 koniec o 19:00 w Polsce), raz na rynek
  for (const [d, early, late] of [["2026-12-28", "2026-12-28T20:40:00Z", "2026-12-28T20:50:00Z"], ["2026-11-27", "2026-11-27T17:40:00Z", "2026-11-27T17:50:00Z"]]) {
    day = d;
    const n = await page.evaluate(async ([d, a, b]) => { await window.NOTIFY.sync(true);
      const cnt = () => JSON.parse(localStorage.powiadomienia).filter((x) => x.id === `close|US100|${d}`).length, out = [];
      for (const t of [a, b, b]) { window.NOTIFY.remind(Date.parse(t)); out.push(cnt()); }
      return out; }, [d, early, late]);
    ok(n.join() === "0,1,1", `Powiadomienia: przypomnienie o końcu sesji ${d} (${n})`);
  }
  await page.keyboard.press("Escape");
  ok(!(await page.isVisible("#bellPanel")), "Powiadomienia: panel się nie zamyka");
  check("Powiadomienia");
  await page.unroute(/data\/cfd\.json/); await page.unroute(/data\/symbols\/PKN\.WA\.json/);
  await reset(); await page.evaluate(() => localStorage.removeItem("powiadomienia-cfg"));
  await page.reload(); await page.waitForLoadState("networkidle"); await page.waitForTimeout(500);
}
await go("#/variants", "Strategie", "details.how");
await go("#/zagrania/US100", "Analiza zagrań", "#jrSel");
ok((await page.$$("#view table tr[data-s]")).length >= 5, "Analiza zagrań: brak tabeli strategii");
await page.selectOption("#jrSel", "noise"); await page.waitForTimeout(300);
ok(/Według powodu wyjścia/.test(await page.textContent("#jrOne")), "Analiza zagrań: brak szczegółów strategii");
ok((await page.$$("#view .grid .card")).length >= 3, "Analiza zagrań: brak porównania wersji");
check("Analiza zagrań");
const ids = await page.$$eval('a[href^="#/variant/"]', (a) => a.map((x) => x.getAttribute("href").split("/").pop()));
for (const id of ids) await go(`#/variant/${id}`, `Wersja ${id}`, ".howlist");
await go("#/cfd", "Na żywo (CFD)", ".cfdcard");
for (const m of ["US100", "US30", "US500"]) await go(`#/cfd/${m}`, `Na żywo ${m}`, ".cfdcard");
{ // znacznik zagrania na wykresie Na żywo: napis stoi ~68 px nad punktem; najechanie wyróżnia, klik/dotknięcie przypina
  const keepF = await page.evaluate(() => localStorage.getItem("cfd-show"));
  await go("#/cfd/US100", "Znacznik na wykresie", "#kchart canvas");
  await page.waitForTimeout(800);
  if (!(await page.$$eval("#cfdF input", (xs) => xs.every((x) => x.checked)))) await page.click("#cfdAll");
  await page.waitForTimeout(300);
  const at = await page.evaluate(() => {
    const ch = window.appChart, k = document.getElementById("kchart"); k.scrollIntoView({ block: "center" });
    const r = k.getBoundingClientRect();
    for (const o of ch.getOverlays({ groupId: "tr" }).filter((o) => o.name === "simpleAnnotation")) {
      const px = ch.convertToPixel([{ timestamp: o.points[0].timestamp, value: o.points[0].value }], { paneId: "candle_pane" });
      const q = Array.isArray(px) ? px[0] : px;
      if (q && q.x > 30 && q.x < r.width - 60 && q.y > 90) return [r.left + q.x, r.top + q.y - 68];
    }
    return null;
  });
  if (at) {
    { await page.mouse.move(at[0], at[1]); await page.waitForTimeout(300); ok(/Wyróżnione/.test(await page.textContent("#cfdFocus")), "Na żywo: najechanie na znacznik nie wyróżnia strategii"); await page.mouse.click(at[0], at[1]); await page.mouse.move(5, 5); }
    await page.waitForTimeout(300);
    ok(/Wyróżnione/.test(await page.textContent("#cfdFocus")), "Na żywo: kliknięcie znacznika nie przypina wyróżnienia");
    await page.click("#cfdFocusX");
  }
  await page.evaluate((v) => { if (v == null) localStorage.removeItem("cfd-show"); else localStorage.setItem("cfd-show", v); }, keepF);
  check("Znacznik na wykresie");
}
{ // odsiew strategii: znaczek wyniku testu (dotknięcie pokazuje zdanie, nie przechodzi do strategii), słabe zwinięte na dole
  await go("#/variants/cfd", "Odsiew CFD", ".stb");
  const before = page.url();
  await page.click(".stb");
  ok(page.url() === before && (await page.$(".stwhy")) !== null, "Odsiew: dotknięcie znaczka nie pokazuje wyjaśnienia albo przechodzi dalej");
  ok((await page.$$("details.weakgrp")).length === 1, "Odsiew CFD: brak zwiniętej grupy strategii, które nie przeszły testu");
  await go("#/variants/akcje", "Odsiew akcji", ".stb");
  ok((await page.$$eval(".stb", (xs) => xs.map((x) => x.textContent))).some((t) => /nie przeszła/.test(t)), "Odsiew akcji: brak znaczka „nie przeszła testu”");
  await go("#/cfd/US100", "Na żywo z EMA", ".cfdcard");
  ok((await page.$$(".cfdcard .stb")).length > 0, "Na żywo: brak znaczków przy strategiach");
  check("Odsiew strategii");
}
{ // day trading: ile strategia zwykle trzyma pozycję
  await go("#/cfd/US100", "Czas pozycji", ".cfdcard");
  ok((await page.textContent("#view")).includes("zwykle trzyma pozycję"), "Na żywo: brak informacji, ile strategia zwykle trzyma pozycję");
  check("Czas pozycji");
}
{ // „sprawdzona” tylko tam, gdzie był długi test (US100); na US500/US30 uwaga zamiast znaczka
  await go("#/cfd/US100", "Sprawdzone: US100", ".cfdcard");
  ok(await page.$("#cfdF .feat") && !(await page.$("#view p.warn")), "Sprawdzone: na US100 brak ✓ albo zbędna uwaga");
  await go("#/cfd/US500", "Sprawdzone: US500", ".cfdcard");
  ok(!(await page.$("#cfdF .feat")) && (await page.textContent("#view")).includes("S&P 500 żadna strategia"), "Sprawdzone: US500 ma ✓ albo brak uwagi o teście");
  check("Sprawdzone tylko na US100");
}
{
  await go("#/cfd/US100", "Na żywo US100 (archiwum)", ".cfdcard");
  const opts = await page.$$eval("#cfdDay option", (o) => o.map((x) => x.value));
  if (opts.length > 1) { await page.selectOption("#cfdDay", opts[opts.length - 1]); await page.waitForTimeout(800); check("Na żywo: archiwum sesji");
    ok(await page.$eval("#view", (e) => /archiwum/.test(e.textContent)) && !!(await page.$("#kchart canvas")), "Archiwum: brak wykresu sesji"); }
}
{
  // Asystent zleceń: tryb próbny na zapisanej sesji (wszystkie strategie) i połączenie z (podstawionym) Finnhub
  for (const m of ["US30", "US500"]) await go(`#/asystent/${m}`, `Asystent ${m}`, "#asDemo");
  await go("#/asystent/US100", "Asystent US100", "#asDemo");
  for (const v of await page.$$eval("#asStrat input", xs => xs.map(x => x.value))) await page.check(`#asStrat input[value="${v}"]`);
  await page.selectOption("#asSpeed", "80");
  await page.click("#asDemo");
  await page.waitForSelector("#kchart canvas");
  await page.waitForFunction(() => /koniec sesji/.test(document.getElementById("asStat")?.textContent || ""), null, { timeout: 60000 });
  check("Asystent: tryb próbny");
  ok(await page.$eval("#asOrders", (e) => /zakończone|KUP|SPRZEDAJ/.test(e.textContent)), "Asystent: tryb próbny nie pokazał żadnego sygnału");
  const nAnn = await page.evaluate(() => window.appChart.getOverlays ? window.appChart.getOverlays({ groupId: "as" }).length : 1);
  ok(nAnn > 0, "Asystent: brak zagrań na wykresie w trybie próbnym");
  await page.evaluate(() => localStorage.setItem("asystent", JSON.stringify({})));
  await go("#/asystent/US100", "Asystent US100 (na żywo)", "#asGo");
  await page.fill("#asKey", "test-key");
  await page.click("#asGo");
  await page.waitForFunction(() => /gotowości|Na żywo|Sesja się zaczyna/.test(document.getElementById("asStat")?.textContent || ""), null, { timeout: 15000 });
  check("Asystent: połączenie na żywo");
  ok(/Wyłącz/.test(await page.textContent("#asGo")), "Asystent: przycisk nie zmienił się na „Wyłącz”");
  await go("#/cfd/US100", "Wyjście z asystenta", ".cfdcard");
  await go("#/asystent/US100", "Powrót do asystenta (sam się wznawia)", "#asGo");
  await page.waitForFunction(() => /Wyłącz/.test(document.getElementById("asGo")?.textContent || ""), null, { timeout: 15000 }).catch(() => null);
  ok(/Wyłącz/.test(await page.textContent("#asGo")), "Asystent: po powrocie nie wznowił się sam");
  await page.click("#asGo");
  ok(/wyłączony/.test(await page.textContent("#asStat")) && !JSON.parse(await page.evaluate(() => localStorage.getItem("asystent"))).on, "Asystent: nie da się go wyłączyć");
  check("Asystent: włącznik");
  await go("#/cfd/US100", "Na żywo po asystencie", ".cfdcard");
  ok(!!(await page.$('a[href="#/asystent/US100"]')), "Na żywo: brak przycisku asystenta");
}
{
  // filtr strategii na wykresie Na żywo: tylko „szum”, potem wszystkie
  // z kluczem Finnhub poza sesją (sama cena CFD) – tu był błąd: po zmianie filtra znikały wszystkie zagrania
  await page.evaluate(() => { const c = JSON.parse(localStorage.getItem("asystent") || "{}"); c.key = c.key || "test"; localStorage.setItem("asystent", JSON.stringify(c)); });
  // na otwarciu sesji w USA zakresy ORB (5, 15, 30 min) jeszcze się nie zamknęły, więc ich linii być nie może. Publikacja idzie
  // co 15 min, więc bez tego samotest blokował co dzień aktualizację aplikacji w godz. 14:30–15:00 UTC (28–31.12.2026).
  // Te sprawdzenia przechodzą w każdej innej publikacji (wieczorem, w weekend i od 35. minuty sesji).
  const t100 = JSON.parse(fs.readFileSync(path.join(ROOT, "data/cfd.json"))).markets.find(m => m.id === "US100")?.today;
  const orbReady = !t100 || t100.complete || (t100.bars || []).length >= 7;
  await go("#/cfd/US100", "Na żywo: filtr strategii", "#cfdF");
  await page.waitForTimeout(800);
  // domyślnie na wykresie tylko najlepiej sprawdzone strategie (config/featured.yaml)
  const nDef = (await page.$$("#cfdF input:checked")).length, nChips = (await page.$$("#cfdF input")).length;
  ok(nDef > 0 && nDef < nChips, `Na żywo: domyślnie powinny być zaznaczone tylko sprawdzone strategie (${nDef} z ${nChips})`);
  await page.click("#cfdAll"); await page.waitForTimeout(600);
  const nAll = await page.evaluate(() => window.appChart.getOverlays().length);
  // znaczniki zagrań osobno: przy jednej strategii dochodzą linie poziomów, więc przy małej liczbie zagrań wszystkich nakładek jest więcej
  const marks = () => page.evaluate(() => window.appChart.getOverlays().filter(o => o.name === "simpleAnnotation").length);
  const mAll = await marks();
  const allF = await page.$$eval("#cfdF input", xs => xs.map(x => x.value));
  for (const v of allF.filter(x => x !== "noise")) { await page.uncheck(`#cfdF input[value="${v}"]`); await page.waitForTimeout(150); }
  await page.waitForTimeout(600);
  ok((await marks()) <= mAll && (await page.$$(".cfdcard.dim")).length === allF.length - 1, "Na żywo: filtr strategii nie działa");
  await page.reload(); await page.waitForSelector("#cfdF");
  ok((await page.$$("#cfdF input:checked")).length === 1, "Na żywo: wybór strategii nie jest zapamiętany");
  await page.click("#cfdAll"); await page.waitForTimeout(600);
  ok((await page.$$("#cfdF input:checked")).length === allF.length, "Na żywo: przycisk „wszystkie” nie działa");
  const nBack = await page.evaluate(() => window.appChart.getOverlays().length);
  ok(nBack === nAll, `Na żywo: po ponownym zaznaczeniu strategii zagrania nie wracają (${nBack} z ${nAll})`);
  ok((await page.textContent("#cfdAll")).includes("odznacz"), "Na żywo: przycisk nie zmienia się na „odznacz wszystkie”");
  await page.click("#cfdAll"); await page.waitForTimeout(600);
  ok((await page.$$("#cfdF input:checked")).length === 0, "Na żywo: drugie kliknięcie nie odznacza wszystkich strategii");
  const nNone = await page.evaluate(() => window.appChart.getOverlays().filter(o => o.name !== 'orbLabel').length);
  await page.click("#cfdAll"); await page.waitForTimeout(600);
  ok((await page.$$("#cfdF input:checked")).length === allF.length, "Na żywo: trzecie kliknięcie nie zaznacza wszystkich");
  ok((await page.evaluate(() => window.appChart.getOverlays().length)) === nAll, "Na żywo: po „wszystkie” zagrania nie wracają");
  // wyróżnianie strategii: najechanie na filtr i kliknięcie w zagranie na wykresie
  const hv = allF.find(v => v !== "noise") || allF[0];
  await page.hover(`#cfdF label.chip:has(input[value="${hv}"])`); await page.waitForTimeout(300);
  ok((await page.textContent("#cfdFocus")).includes("Wyróżnione"), "Na żywo: najechanie na strategię jej nie wyróżnia");
  await page.mouse.move(5, 5); await page.waitForTimeout(300);
  ok(!(await page.textContent("#cfdFocus")).includes("Wyróżnione"), "Na żywo: po zjechaniu wyróżnienie zostaje");
  const tp = await page.evaluate(() => {
    const ov = window.appChart.getOverlays().find(o => o.name === 'simpleAnnotation');
    if (!ov) return null;
    const px = window.appChart.convertToPixel([ov.points[0]], { paneId: 'candle_pane' });
    const k = document.getElementById('kchart'); k.scrollIntoView({ block: 'center' });
    const r = k.getBoundingClientRect(), p = Array.isArray(px) ? px[0] : px;
    return { x: r.left + p.x, y: r.top + p.y };
  });
  if (tp) {
    await page.mouse.click(tp.x, tp.y); await page.waitForTimeout(400);
    ok((await page.textContent("#cfdFocus")).includes("Wyróżnione"), "Na żywo: kliknięcie w zagranie nie wyróżnia strategii");
    await page.click("#cfdFocusX"); await page.waitForTimeout(300);
    ok(!(await page.textContent("#cfdFocus")).includes("Wyróżnione"), "Na żywo: „✕ wszystkie” nie wyłącza wyróżnienia");
  }
  void nNone;
  ok((await page.evaluate(() => window.appChart.getOverlays().filter(o => o.name === 'orbLabel').length)) === 0, "Na żywo: linie ORB 15 zaśmiecają widok wszystkich strategii");
  await page.hover('#cfdF label.chip:has(input[value="orb15d"])'); await page.waitForTimeout(300);
  const orb = await page.evaluate(() => window.appChart.getOverlays().filter(o => o.name === 'orbLabel').length);
  await page.mouse.move(5, 5); await page.waitForTimeout(200);
  ok(orb === 4 || !orbReady, `Na żywo: brak linii zakresu ORB 15 (${orb})`);
  check("Na żywo: filtr strategii");
  // poziomy strategii (28.12.2026): Szum ma obie granice, każda strategia z poziomami pokazuje je po wyróżnieniu, przy wszystkich naraz ich nie ma
  const lv = () => page.evaluate(() => { const o = window.appChart.getOverlays(); return { noise: o.filter(x => x.name === 'noiseLine').length, lab: o.filter(x => x.name === 'orbLabel').length, txt: document.getElementById('cfdLevels').textContent }; });
  ok((await lv()).noise === 0 && /Wyróżnij/.test((await lv()).txt), "Na żywo: przy wszystkich strategiach brak podpowiedzi o poziomach");
  for (const [id, noise, lab] of [["noise1r", 2, 0], ["orb30s", 0, 2], ["orb5", 0, 2], ["orb15d2", 0, 4], ["gap", 0, 1], ["mom", 0, 1]]) {
    await page.hover(`#cfdF label.chip:has(input[value="${id}"])`); await page.waitForTimeout(250);
    const g = await lv();
    ok(g.noise === noise && (g.lab === lab || (!orbReady && id.startsWith("orb"))) && g.txt.length > 20, `Na żywo: poziomy ${id}: ${JSON.stringify(g)}`);
    await page.mouse.move(5, 5); await page.waitForTimeout(150);
  }
  await page.click("#cfdFeat"); await page.waitForTimeout(400);
  const def = await lv();
  ok(def.noise === 2 && (def.lab === 2 || !orbReady) && /Szum:/.test(def.txt), `Na żywo: domyślny widok bez granic szumu (${JSON.stringify(def)})`);
  // granice muszą mieścić się na wykresie, nawet gdy cena do nich nie doszła
  ok(await page.evaluate(() => { const c = window.appChart, h = document.getElementById('kchart').clientHeight;
    return c.getOverlays().filter(o => o.name === 'noiseLine').every(o => { const p = c.convertToPixel([o.points[o.extendData.at * 3 + 1]], { paneId: 'candle_pane' }); const y = (Array.isArray(p) ? p[0] : p).y; return y > 0 && y < h; }); }), "Na żywo: granice szumu poza wykresem");
  check("Na żywo: poziomy strategii");
  await page.click("#cfdAll"); await page.waitForTimeout(400);
}
{
  // ceny jak w XTB: bot podaje różnicę kontrakt − indeks, apka dodaje ją sama (Na żywo i asystent)
  // przy publikacji dane mają już prawdziwą różnicę, więc punkt odniesienia też bierzemy z podstawioną (zero)
  let basis = 0;
  await page.route(/data\/cfd\.json/, async (route) => {
    const r = await route.fetch(); const j = await r.json();
    for (const m of j.markets) if (m.id === "US100") m.assist.basis = { value: basis, at: new Date().toISOString(), from: "NQ=F" };
    await route.fulfill({ response: r, json: j });
  });
  await page.reload(); await page.waitForSelector("#cfdF"); await page.waitForTimeout(800);
  const raw = await page.evaluate(() => window.appChart.getDataList().at(-1).close);
  basis = 100;
  await page.reload(); await page.waitForSelector("#cfdF"); await page.waitForTimeout(800);
  const shifted = await page.evaluate(() => window.appChart.getDataList().at(-1).close);
  ok(Math.abs(shifted - raw - 100) < 0.01, `Na żywo: ceny nie przesunięte o różnicę kontraktu (${raw} → ${shifted})`);
  ok(/ceny jak w XTB/.test(await page.textContent("#view")), "Na żywo: brak opisu „ceny jak w XTB”");
  await go("#/asystent/US100", "Asystent: ceny jak w XTB", "#asXtbInfo");
  ok(/automatycznie: \+100/.test(await page.textContent("#asXtbInfo")), "Asystent: brak automatycznej różnicy kontraktu");
  await page.unroute(/data\/cfd\.json/);
  await page.reload(); await page.waitForTimeout(500);
  check("Ceny jak w XTB");
}
await go("#/history", "Dziennik zmian", ".log");
await go("#/variants/cfd", "Strategie CFD", "#view table tr.click");
for (const h of await page.$$eval('a[href^="#/cfdstrat/"]', (a) => [...new Set(a.map((x) => x.getAttribute("href")))].slice(0, 15)))
  await go(h, `Strategia CFD ${h}`, ".how");
{ // zagranie na stronie strategii CFD: dotknięcie pokazuje wykres tamtej sesji z wejściem i wyjściem
  await page.goto(URL0 + "#/cfdstrat/US100/orb30"); await page.waitForSelector("tr[data-tr]");
  await page.click('tr[data-tr="0"]'); await page.waitForSelector("tr.trdet");
  await page.waitForTimeout(800);
  const st = await page.evaluate(() => ({ chart: !!document.querySelector("tr.trdet #kchart canvas"), ov: window.appChart ? window.appChart.getOverlays().length : 0,
    ask: !!document.querySelector("tr.trdet [data-ask]"), note: !!document.querySelector("tr.trdet p.muted") }));
  ok(st.ask, "Zagranie CFD: brak przycisku pytania pod wykresem");
  ok(st.note || (st.chart && st.ov >= 2), `Zagranie CFD: brak wykresu sesji albo znaczników (${JSON.stringify(st)})`);
  await page.click('tr[data-tr="0"]'); await page.waitForTimeout(200);
  ok(!(await page.$("tr.trdet")), "Zagranie CFD: drugie dotknięcie nie zamyka wykresu");
  check("Wykres zagrania CFD");
}
await page.goto(URL0 + "#/chart"); await page.waitForSelector("#segf a");
for (const k of ["idx", "wig20", "mwig40", "us", "all"]) {
  await page.click(`#segf a[data-k="${k}"]`);
  const nrows = (await page.$$("#rows tr")).length;
  if (k === "idx" && !nrows) { console.log("brak indeksów (Yahoo niedostępne przy eksporcie?) – pomijam"); continue; }
  ok(nrows >= (k === "us" ? 100 : k === "idx" ? 1 : 15), `Wykresy: filtr ${k} pusty`);
  if (k === "idx") { const h = await page.$eval("#rows tr", (r) => r.getAttribute("onclick").match(/chart\/([^']+)/)[1]);
    await go(`#/chart/${h}`, `Wykres indeksu ${h}`, "#kchart canvas"); await page.goto(URL0 + "#/chart"); await page.waitForSelector("#segf a"); }
}
await go("#/variants/dziennik", "Dziennik pusty", "a[href='#/dziennik/nowe']");
await go("#/dziennik/nowe", "Nowe zagranie", "#jSave");
await page.fill("#jSym", "US100"); await page.fill("#jEntry", "20000"); await page.fill("#jStop", "19950"); await page.fill("#jQty", "2");
await page.fill("#jExit", "20100"); await page.click(".chip input");
ok(/2,00 R/.test(await page.$eval("#jCalc", (e) => e.textContent)), "Dziennik: zły wynik w R");
await page.click("#jSave"); await page.waitForSelector(".calgrid");
ok(/\+2,00 R/.test(await page.$eval("#view", (e) => e.textContent)), "Dziennik: brak wyniku w tabeli");
await page.click("#view tbody tr.click"); await page.waitForSelector("#jDel");
await page.click("#jDel"); await page.click("#jDel"); await page.waitForSelector("a[href='#/dziennik/nowe']");
ok(!(await page.$(".calgrid")), "Dziennik: zagranie nie usunięte");
check("Dziennik");
{ // własna transakcja a strategia, kopiowanie cen do XTB i wpis do dziennika przy otwartym sygnale CFD
  const mk = (await (await fetch(`${URL0}data/cfd.json`)).json()).markets.find((x) => x.id === "US100");
  const x = mk.strategies.find((q) => q.id === "noise1r").recent.find((q) => q.r != null && q.complete);
  await go("#/dziennik/nowe", "Dziennik: porównanie", "#jSave");
  await page.fill("#jSym", "US100"); await page.selectOption("#jDir", x.dir > 0 ? "long" : "short"); await page.fill("#jDin", x.date);
  await page.fill("#jEntry", String(x.entry)); await page.fill("#jStop", String(x.stop)); await page.fill("#jExit", String(x.exit)); await page.selectOption("#jSetup", "Wyjście z szumu");
  const v = () => page.$eval("#jCmp .cmpbox", (e) => e.dataset.v);
  ok(await v() === "time", "Porównanie: brak prośby o godzinę wejścia");
  await page.fill("#jTin", x.entry_time);
  ok(await v() === "match" && /Szum/.test(await page.textContent("#jCmp")), `Porównanie: nie znalazło sygnału strategii (${await v()})`);
  await page.click("#jSave"); await page.waitForSelector("#cmpCard");
  ok(/Zgodnie z sygnałem/.test(await page.textContent("#cmpCard tbody")) && (await local("dziennik"))[0].cmp?.v === "match", "Porównanie: brak podsumowania w dzienniku albo nie zapamiętane");
  await page.evaluate(() => localStorage.removeItem("dziennik"));
  await page.route(/data\/cfd\.json/, async (route) => {
    const r = await route.fetch(), j = await r.json(), m = j.markets.find((q) => q.id === "US100"), t = m.today;
    m.assist.basis = { value: 100, from: "NQ", at: new Date().toISOString() };
    t.complete = false; t.trades = [{ strategy: "orb30s", dir: 1, entry_t: Date.now() - 6e5, entry: 20000.04, stop: 19950, target: 20100.5, exit_t: null, exit: null, reason: "", r: null, pnl: null, open: true, notes: { now: 20010, unreal_r: 0.2 } }];
    await route.fulfill({ response: r, json: j });
  });
  const keepAs = await page.evaluate(() => { const o = localStorage.getItem("asystent"); localStorage.removeItem("asystent"); return o; });
  await page.reload();
  await go("#/cfd/US100", "Przyciski do XTB", ".cfdtoday .cps");
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: new URL(URL0).origin });
  const cps = await page.$$eval(".cfdtoday .cp[data-copy]", (b) => b.map((q) => q.dataset.copy));
  ok(cps.join() === "20100.0,20050.0,20200.5", `Przyciski do XTB: złe ceny (${cps})`);
  await page.click(".cfdtoday .cp[data-copy] >> nth=1"); await page.waitForSelector("#cpMsg.on");
  ok(await page.evaluate(() => navigator.clipboard.readText()) === "20050.0", "Przyciski do XTB: cena nie trafiła do schowka");
  await page.click(".cfdtoday .cp[data-jr]"); await page.waitForSelector("#jSave");
  ok(await page.inputValue("#jEntry") === "20100" && await page.inputValue("#jStop") === "20050" && await page.inputValue("#jTin") !== "", "Do dziennika: formularz niewypełniony");
  await page.unroute(/data\/cfd\.json/);
  await page.evaluate((o) => { if (o) localStorage.setItem("asystent", o); }, keepAs);
  await page.reload(); await page.waitForLoadState("networkidle");
  check("Porównanie i przyciski do XTB");
}
await go("#/nauka", "Nauka", ".step");
await go("#/trening", "Zagraj sesję", "#trL");
for (const k of await page.$$eval("[data-tind]", (x) => x.map((e) => e.dataset.tind))) {
  await page.click(`[data-tind="${k}"]`); await page.click(`[data-tind="${k}"]`);
}
ok(await page.evaluate(() => window.appChart.getIndicators().length > 0), "Trening: brak wskaźników na wykresie");
await page.click('[data-draw="horizontalStraightLine"]'); await page.click('[data-draw="clear"]');
check("Trening: wskaźniki i rysowanie");
await page.click("#trN6"); await page.click("#trL");
ok(/long/.test(await page.$eval("#trinfo", (e) => e.textContent)), "Trening: pozycja nie otwarta");
await page.click("#trN");
if (await page.$eval("#trX", (e) => !e.hidden)) await page.click("#trX");   // stop mógł już zamknąć pozycję
ok(/1 zagr/.test(await page.$eval("#trinfo", (e) => e.textContent)), "Trening: zagranie nie zostało zapisane");
for (let k = 0; k < 20 && !(await page.$("#trend .card")); k++) await page.click("#trN6");
ok(!!(await page.$("#trend .card")), "Trening: brak podsumowania sesji");
check("Trening");
await go("#/analiza", "Analiza", ".ancard");
for (const c of (await (await fetch(`${URL0}data/analysis/index.json`)).json()).concepts) {
  await go(`#/analiza/${c.id}`, `Analiza ${c.id}`, ".anitem");
  await page.waitForTimeout(300);
  ok(await page.evaluate(() => !!window.appChart && window.appChart.getDataList().length > 50), `Analiza ${c.id}: pusty wykres`);
  const items = await page.$$(".anitem");
  if (items.length > 1) { await items[items.length - 1].click(); await page.waitForTimeout(300); }
  ok(await page.evaluate(() => window.appChart.getOverlays().length >= 1), `Analiza ${c.id}: brak znacznika na wykresie`);
  check(`Analiza ${c.id} wykres`);
}
await go("#/zadania", "Zadania", ".pzstat");
// kilka zadań: wykres, odpowiedź, wynik z wyjaśnieniem
const pzIds = (await (await fetch(`${URL0}data/puzzles/index.json`)).json()).puzzles.slice(0, 5).map((p) => p.id);
for (const id of pzIds) {
  await go(`#/zadania/${id}`, `Zadanie ${id}`, ".pzbtn");
  await page.click(id % 2 ? ".pzbtn.up" : ".pzbtn.down");
  await page.waitForSelector(".pzcard", { timeout: 5000 }).catch(() => {});
  ok(await page.isVisible(".pzcard"), `Zadanie ${id}: brak wyniku po odpowiedzi`);
  ok(await page.evaluate(() => window.appChart.getDataList().length > 300), `Zadanie ${id}: wykres bez pełnej historii`);
  check(`Zadanie ${id} odpowiedź`);
}

// telefon: pulpit, wykres i dotknięcie znacznika sygnału
{
  const { devices } = await import("playwright");
  const m = await browser.newContext({ ...devices["iPhone 13"], serviceWorkers: "block" });
  await m.route(/^https:\/\/(?!localhost)/, (r) => r.fulfill({ status: 204, body: "" }));
  const mp = await m.newPage();
  mp.on("pageerror", (e) => errs.push(e.message));
  await mp.goto(URL0 + "#/"); await mp.waitForSelector(".today .tcard");
  {
    const navOk = await mp.evaluate(() => { const n = document.querySelector("nav"), r = n.getBoundingClientRect(), as = [...n.querySelectorAll("a")];
      return getComputedStyle(n).position === "fixed" && Math.abs(r.bottom - innerHeight) < 2 && as.every((a) => { const b = a.getBoundingClientRect(); return b.width >= 44 && b.height >= 44 && b.right <= innerWidth + 1; }); });
    ok(navOk, "Telefon: dolny pasek zakładek nie mieści się albo przyciski są mniejsze niż 44 px");
    const bugOver = await mp.evaluate(() => { const b = document.querySelector(".poebug"), n = document.querySelector("nav"); if (!b) return false; return b.getBoundingClientRect().bottom > n.getBoundingClientRect().top; });
    ok(!bugOver, "Telefon: przycisk zgłoszeń zasłania pasek zakładek");
    for (const h of ["#/rynek", "#/skaner", "#/alerty", "#/chart", "#/cfd", "#/asystent/US100", "#/zagrania", "#/variants", "#/variants/cfd", "#/variants/dziennik", "#/dziennik/nowe", "#/nauka", "#/trening", "#/analiza", "#/zadania", "#/history"]) {
      await mp.goto(URL0 + h); await mp.waitForTimeout(500);
      const w = await mp.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      ok(w <= 2, `Telefon: ${h} szersze niż ekran o ${w}px`);
    }
    await mp.goto(URL0 + "#/"); await mp.waitForSelector(".today .tcard");
  }
  { // dziennik z porównaniem na telefonie: karta i formularz mieszczą się na ekranie
    await mp.evaluate(() => localStorage.setItem("dziennik", JSON.stringify([{ id: "x1", symbol: "US100", name: "Nasdaq 100 (US100)", dir: "long", account: "paper", date_in: "2026-12-22", time_in: "16:05", entry: 27500, stop: 27400, exit: 27600, date_out: "2026-12-22", qty: 1, fees: 5 }])));
    for (const h of ["#/variants/dziennik", "#/dziennik/x1"]) { await mp.goto(URL0 + h); await mp.waitForSelector("#cmpCard, #jCmp"); await mp.waitForTimeout(300);
      ok(await mp.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 2, `Telefon: porównanie w ${h} szersze niż ekran`);
      ok(await mp.$$eval(".cmpt", (e) => e.every((x) => x.scrollWidth - x.clientWidth <= 2)), "Telefon: tabela porównania ucięta z boku"); }
    await mp.evaluate(() => localStorage.removeItem("dziennik")); await mp.goto(URL0 + "#/"); await mp.waitForSelector(".today .tcard");
  }
  { // dzwoneczek na telefonie: panel mieści się na ekranie i nie wchodzi pod pasek zakładek
    await mp.tap("#bell"); await mp.tap("#bellPanel summary");
    const r = await mp.evaluate(() => { const p = document.querySelector("#bellPanel").getBoundingClientRect(), n = document.querySelector("nav").getBoundingClientRect(); return p.left >= 0 && p.right <= innerWidth && p.bottom <= n.top; });
    ok(r, "Telefon: panel powiadomień nie mieści się na ekranie");
    await mp.tap("#bellX");
  }
  const sx = await mp.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  ok(sx <= 2, `Telefon: pulpit szerszy niż ekran o ${sx}px`);
  const sym = syms.find(Boolean);
  for (const s of syms) {
    await mp.goto(URL0 + `#/chart/${s}`); await mp.waitForSelector("#kchart canvas");
    const pos = await mp.evaluate(() => {
      const c = window.appChart, list = c.getDataList(); const sig = [...document.querySelectorAll(".sig")].map((e) => +e.dataset.t);
      const last = sig.find((t) => list.length && t >= list[Math.max(0, list.length - 40)].timestamp);
      if (!last) return null;
      const bar = list.find((b) => b.timestamp === last);
      const px = c.convertToPixel({ timestamp: last, value: (bar.high + bar.low) / 2 }, { paneId: "candle_pane" });
      const r = document.getElementById("kchart").getBoundingClientRect();
      return { x: r.left + px.x, y: r.top + px.y };
    });
    if (!pos) continue;
    // niedokładny palec: obok świecy i nad nią
    await mp.touchscreen.tap(pos.x + 12, pos.y - 25);
    await mp.waitForTimeout(300);
    ok(await mp.isVisible("#sigbox"), `Telefon: dotknięcie sygnału na wykresie ${s} nie pokazuje wyjaśnienia`);
    const top = await mp.evaluate(() => document.getElementById("kchart").getBoundingClientRect().top);
    ok(top < 844, "Telefon: wykres poza pierwszym ekranem");
    break;
  }
  // zadania z wykresów na telefonie
  await mp.goto(URL0 + "#/zadania"); await mp.waitForSelector(".btn.primary");
  await mp.click(".btn.primary"); await mp.waitForSelector(".pzbtn");
  await mp.click(".pzbtn.down"); await mp.waitForSelector(".pzcard", { timeout: 5000 }).catch(() => {});
  ok(await mp.isVisible(".pzcard"), "Telefon: zadanie nie pokazuje wyniku po odpowiedzi");
  const sx2 = await mp.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  ok(sx2 <= 2, `Telefon: zadanie szersze niż ekran o ${sx2}px`);
  check("Telefon");
  await m.close();
}

// odświeżanie danych nie resetuje widoku (zgłoszenie właściciela 24.12.2026)
{
  // bez klucza Finnhub (z kluczem Na żywo aktualizuje się samo, co do sekundy)
  const savedKey = await page.evaluate(() => { const k = Object.keys(localStorage).find((x) => /asyst|assist/i.test(x)); const v = k && localStorage.getItem(k); if (k) localStorage.removeItem(k); return [k, v]; });
  await go("#/cfd", "Odświeżanie: Na żywo", "#kchart");
  await page.evaluate(() => { document.getElementById("view").firstElementChild.dataset.mark = "1"; });
  await page.evaluate(() => window.appRefresh());
  ok(await page.evaluate(() => document.getElementById("view").firstElementChild?.dataset.mark === "1"), "Odświeżanie: widok przebudowany, choć dane się nie zmieniły");
  const sid = await page.evaluate(() => document.querySelector("#cfdF input:checked")?.value);
  if (sid) await page.evaluate((s) => window.appFocus(s), sid);
  await page.route("**/data/meta.json", async (r) => { const res = await r.fetch(); const j = await res.json(); j.generated_utc = "2099-01-01T00:00:00Z"; await r.fulfill({ json: j }); });
  await page.evaluate(() => window.appRefresh());
  await page.waitForTimeout(800);
  ok(await page.evaluate(() => !document.getElementById("view").firstElementChild?.dataset.mark), "Odświeżanie: nowe dane nie odświeżyły Na żywo");
  if (sid) ok((await page.textContent("#cfdFocus")).includes("Wyróżnione"), "Odświeżanie: wyróżniona strategia znika po odświeżeniu");
  await page.unroute("**/data/meta.json");
  // Zadania nie są przebudowywane, nawet gdy przyjdą nowe dane
  await go("#/zadania", "Odświeżanie: Zadania", ".btn.primary");
  await page.evaluate(() => { document.getElementById("view").firstElementChild.dataset.mark = "1"; });
  await page.route("**/data/meta.json", async (r) => { const res = await r.fetch(); const j = await res.json(); j.generated_utc = "2099-01-02T00:00:00Z"; await r.fulfill({ json: j }); });
  await page.evaluate(() => window.appRefresh());
  await page.waitForTimeout(500);
  ok(await page.evaluate(() => document.getElementById("view").firstElementChild?.dataset.mark === "1"), "Odświeżanie: Zadania przebudowane w trakcie");
  await page.unroute("**/data/meta.json");
  if (savedKey[0]) await page.evaluate(([k, v]) => localStorage.setItem(k, v), savedKey);
  check("Odświeżanie bez resetu");
}

// okno zgłoszeń
await page.click(".poebug");
ok(await page.isVisible(".poebugd"), "Zgłoś błąd: okno się nie otwiera");
await page.waitForSelector(".poebugd li");
ok((await page.textContent(".poebugd ul")).includes("Odp"), "Zgłoś błąd: brak odpowiedzi na liście");
await page.fill(".poebugd textarea", "test zgłoszenia");
await page.click(".poebugd button.pri");
await page.waitForTimeout(300);
ok(posted.length === 1 && posted[0].fields.status.stringValue === "nowe", "Zgłoś błąd: zgłoszenie nie zostało wysłane");
check("Zgłoś błąd");

await browser.close();
srv.close();
if (fails.length) { console.error(`❌ ${fails.length} z ${checks} sprawdzeń:\n- ` + fails.join("\n- ")); process.exit(1); }
console.log(`✅ ${checks} sprawdzeń OK`);
