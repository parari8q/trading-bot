// Notowania na żywo: błędna cena ze strumienia nie może trafić na wykres ani do sygnałów (zgłoszenie właściciela 28.12.2026:
// „wykres wystrzelił do góry, a na XTB jest normalnie”). Użycie: node tests/live.mjs <katalog strony z data/>
import fs from "fs";
import http from "http";
import path from "path";
import { chromium, devices } from "playwright";
await import("../app/assist.js");
const A = globalThis.Assist, fails = [];
let checks = 0;
const ok = (c, m) => { checks++; if (!c) fails.push(m); };
const run = (xs, o) => { const f = A.tickFilter(o); return xs.flatMap((p, i) => f(Array.isArray(p) ? { p: p[0], t: p[1] } : { p, t: i * 1000 })).map((x) => x.p); };

// --- odsiew cen ---
const calm = [600, 600.1, 600.05, 599.95, 600.02, 600.1];
ok(run(calm).length === 6, "Odsiew: spokojne notowania nie przechodzą w całości");
ok(!run([...calm, 612, 600.1, 600]).includes(612), "Odsiew: pojedyncza błędna cena przeszła");
ok(!run([...calm, 612, 612, 612, 600.1, 612, 600]).includes(612), "Odsiew: seria błędnych cen przeszła");
ok(!run([...calm, [612, 6000], [612, 6000], [612, 6001], [612, 6001], [612, 6002], 600.1]).includes(612), "Odsiew: pakiet błędnych cen z jednej chwili przeszedł");
ok(run([612, ...calm]).join() === calm.join(), "Odsiew: błędna pierwsza cena przeszła albo zablokowała następne");
ok(run([...calm, 606, 606.1, 606.2, 606.1, 606.3]).slice(6).join() === "606,606.1,606.2,606.1,606.3", "Odsiew: prawdziwy skok nie przeszedł w całości");
ok(run([...calm, ...[1, 2, 3, 4, 5].map((i) => [600 * (1 + i * 0.0015), 6000 + i * 800])]).length === 11, "Odsiew: gwałtowne wybicie (0,15% co 0,8 s) nie przeszło w całości");
const trend = Array.from({ length: 200 }, (_, i) => 600 + i * 0.1);
ok(run(trend).length === 200, "Odsiew: szybki trend gubi ceny");
ok(run([50, 50.3, 49.9], { tol: 0.01, need: 3, hold: false }).length === 3, "Odsiew: spółka z alertem czeka na potwierdzenie pierwszej ceny");

// --- łączenie świec i przelicznik ---
const srv = [[1, 10, 11, 9, 10, 5], [2, 10, 11, 9, 10, 5]], own = [[1, 10, 99, 9, 98], [2, 10, 12, 9, 11], [3, 11, 12, 10, 12]];
ok(JSON.stringify(A.mergeBars(srv, own)) === "[[1,10,11,9,10],[2,10,12,9,11],[3,11,12,10,12]]", "Łączenie: świeca z serwera nie zastąpiła błędnej");
ok(A.mergeBars([], own, 0.5)[0][2] === 49.5 && own[0][2] === 99, "Łączenie: poprawka przelicznika");
const now = Date.parse("2026-12-28T15:00:00Z");
ok(A.scaleOf({ scale: { value: 41, at: "2026-12-24T18:00:00Z" } }, 24600, 590, now) === 41, "Przelicznik: nie używa wartości z bota");
ok(A.scaleOf({ scale: { value: 41, at: "2026-12-01T18:00:00Z" } }, 24600, 600, now) === 41 && A.scaleOf({}, 24600, 600, now) === 41, "Przelicznik: brak wartości zapasowej");

// --- świece 1-min ---
const M0 = 1e12 - (1e12 % 3e5), mb = (i, p, h = p + 1, l = p - 1) => [M0 + i * 6e4, p, h, l, p];
const mm = A.minuteBars([mb(0, 100), mb(1, 101)], [[M0 + 6e4, 10, 10.3, 9, 10.2], [M0 + 12e4, 10.2, 10.3, 10.1, 10.3], [M0 + 9e6, 1, 1, 1, 1]], 10, M0, M0 + 9e6);
ok(mm.length === 3 && mm[1][4] === 102 && mm[2][4] === 103, "1 min: serwer i przeglądarka źle połączone");
ok(A.minuteHoles([mb(0, 1), mb(1, 1), mb(5, 1)]).length === 1 && !A.minuteHoles(mm).length, "1 min: dziury");
const five = [mb(0, 100), mb(1, 103), mb(2, 106), mb(3, 103), mb(4, 100), mb(5, 98)], mo = (o) => A.minuteOf({ entry_t: M0, entry: 106, exit_t: M0, exit: 100, reason: "stop", ...o }, five).map((t) => t && (t - M0) / 6e4);
ok(mo({}).join() === "2,4", `1 min: wyjście przed wejściem albo zła minuta (${mo({})})`);
ok(mo({ entry: 100, exit: 100, reason: "czas" }).join() === "0,4", "1 min: wyjście na koniec czasu to ostatnia minuta");
ok(mo({ exit_t: null })[1] === null, "1 min: otwarta pozycja dostała wyjście");

// --- cała ścieżka w przeglądarce: podstawiony Finnhub, zegar w środku sesji ---
const ROOT = path.resolve(process.argv[2] || "_site");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".webmanifest": "application/json" };
const srvr = http.createServer((q, r) => {
  const f = path.join(ROOT, decodeURIComponent(new URL(q.url, "http://x").pathname).replace(/^\/trading-bot\//, "/").replace(/\/$/, "/index.html"));
  if (!f.startsWith(ROOT) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) { r.writeHead(404); return r.end(); }
  r.writeHead(200, { "Content-Type": TYPES[path.extname(f)] || "application/octet-stream" }); fs.createReadStream(f).pipe(r);
});
await new Promise((r) => srvr.listen(0, r));
const base = `http://localhost:${srvr.address().port}/trading-bot/`;
const cfd = JSON.parse(fs.readFileSync(path.join(ROOT, "data/cfd.json"))), us = cfd.markets.find((m) => m.id === "US100");
const day = new Date(Date.now() + 864e5); while ([0, 6].includes(day.getUTCDay())) day.setUTCDate(day.getUTCDate() + 1);
const ny = us.assist.prev_close, openT = A.sessionOpen(day.getTime(), us.assist.tz, us.assist.open), start = openT + 32 * 60e3;
const K = ny / 600, MAX = 600.6 * K, date = new Date(openT).toISOString().slice(0, 10);
const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
for (const [hash, name, one] of [["#/cfd/US100", "Na żywo"], ["#/cfd/US100", "Na żywo 1 min", 1], ["#/cfd/US100", "Na żywo 1 min telefon", 2], ["#/asystent/US100", "Asystent"]]) {
  const ctx = await browser.newContext({ ...(one === 2 ? devices["iPhone 13"] : { viewport: { width: 1280, height: 900 } }), serviceWorkers: "block" }), page = await ctx.newPage(), errs = [];
  page.on("pageerror", (e) => errs.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errs.push(m.text()); });
  // zamknięcie ETF-u z Finnhub sprzed dwóch sesji: bez przelicznika z bota wszystko przesunęłoby się w górę
  const box = { gen: "2026-12-28T14:00:00Z", today: null };
  await ctx.route(/^https:\/\//, (r) => r.request().url().includes("finnhub.io/api") ? r.fulfill({ json: { c: 600, pc: 596, o: 600, h: 600, l: 600, t: 0 } }) : r.fulfill({ status: 204, body: "" }));
  await ctx.route(/data\/cfd\.json/, (r) => r.fulfill({ json: { ...cfd, markets: cfd.markets.map((m) => m.id !== "US100" ? m : { ...m, today: box.today, assist: { ...m.assist, basis: null, scale: { value: K, at: new Date(openT - 2 * 864e5).toISOString() } } }) } }));
  await ctx.route(/data\/meta\.json/, (r) => r.fulfill({ json: { ...JSON.parse(fs.readFileSync(path.join(ROOT, "data/meta.json"))), generated_utc: box.gen } }));
  const p = (t) => 600 + Math.sin((t - openT) / 60e3) * 0.4;
  let sent = 0;
  await page.routeWebSocket(/finnhub\.io/, (ws) => ws.onMessage((m) => {
    if (JSON.parse(m).type !== "subscribe" || JSON.parse(m).symbol !== "QQQ") return;
    const send = (d) => { try { ws.send(JSON.stringify({ type: "trade", data: d.map(([p, t, v = 100]) => ({ s: "QQQ", p, t, v })) })); } catch { /* zamknięte */ } };
    const hist = []; for (let t = openT + 1000; t < start; t += 10e3) hist.push([p(t), t]);
    setTimeout(() => send(hist), 300);
    setTimeout(() => { send([[618, start + 100, 9e6]]); send([[p(start), start + 300], [618, start + 400, 9e6], [618, start + 400, 9e6], [p(start), start + 900]]); sent++; }, 900);
    page.exposeFunction("testTick", () => send([[p(start) + 0.05, start + 27e3], [p(start) + 0.06, start + 61e3]])).catch(() => {});
  }));
  await page.addInitScript((d) => { const R = Date; window.Date = class extends R { constructor(...x) { if (x.length) super(...x); else super(R.now() + d); } static now() { return R.now() + d; } }; }, start + 1000 - Date.now());
  await page.addInitScript(() => { if (!localStorage.getItem("asystent")) localStorage.setItem("asystent", JSON.stringify({ key: "k", on: true })); });
  if (one) {
    await page.addInitScript(() => localStorage.setItem("cfd-tf", "1"));
    await ctx.route(/data\/m1\/US100\.json/, (r) => r.fulfill({ json: { days: { [date]: Array.from({ length: 10 }, (_, i) => [openT + i * 6e4, ny, ny + 3, ny - 3, ny + 1, 5]) }, gap_etf: { typ: 1.5, p95: 5, n: 900 }, gap_fut: { typ: 2.5, p95: 8, n: 900 } } }));
  }
  await page.goto(base + hash);
  // bez wykresu dalsze sprawdzenia nie mają sensu: zgłoś, co pokazała strona, zamiast paść na window.appChart (1–2.01.2027)
  if (!(await page.waitForFunction(() => window.appChart && window.appChart.getDataList().length >= 6, null, { timeout: 15000 }).then(() => true, () => false))) {
    ok(false, `${name}: brak świec na żywo (${(await page.textContent("#view").catch(() => "")).replace(/\s+/g, " ").slice(0, 200)}) ${errs.join(" | ")}`);
    await ctx.close(); continue;
  }
  await page.waitForTimeout(1500);
  const bars = () => page.evaluate(() => window.appChart.getDataList().map((b) => [b.timestamp, b.high, b.low, b.close]));
  const b1 = await bars(), top = Math.max(...b1.map((b) => b[1]));
  ok(sent > 0 && (one || b1.length === 7) && top < MAX, `${name}: błędna cena wystrzeliła wykres: najwyżej ${top}, powinno być poniżej ${MAX.toFixed(1)} (${b1.length} świec)`);
  if (process.env.SHOT) await page.screenshot({ path: `${process.env.SHOT}-${hash.slice(2, 5)}.png` });
  if (one) {
    const gap = b1.filter((b, i) => i && b[0] - b1[i - 1][0] !== 6e4).length, wick = Math.max(...b1.slice(-3).map((b) => (b[1] - b[2]) / K));
    ok(b1.length === 33 && !gap, `${name}: ${b1.length} świec 1-min zamiast 33, dziur ${gap}`);
    ok(Math.abs(b1[3][1] - (ny + 3)) < 0.01, `${name}: minuty z serwera nie mają pierwszeństwa`);
    ok(top < MAX && wick < 0.5, `${name}: błędna cena na świecy 1-min (najwyżej ${top}, knot ${wick})`);
    await page.evaluate(() => window.testTick()); await page.waitForTimeout(400);
    const b2 = await bars();
    ok(b2.length === 34 && b2[33][0] - b2[32][0] === 6e4, `${name}: nowa minuta nie dodała świecy (${b2.length})`);
    ok(b2[32][3] !== b1[32][3], `${name}: poprzednia minuta nie dostała ostatniej ceny z paczki`);
    ok(/strategie dalej liczą/.test(await page.textContent("#cfdM1")), `${name}: brak opisu`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${name}: strona przewija się w bok`);
    if (process.env.SHOT) await page.screenshot({ path: `${process.env.SHOT}-m1-${one}.png` });
    await page.click('#cfdTf [data-tf="5"]'); await page.waitForTimeout(700);
    ok((await bars()).length === 7, `${name}: powrót do 5 min`);
    await page.click('#cfdTf [data-tf="1"]'); await page.waitForTimeout(700);
    ok((await bars()).length === 34, `${name}: powrót do 1 min`);
  } else if (hash.startsWith("#/cfd")) {                // nowe świece z serwera zastępują te z przeglądarki, bez przeładowania strony
    const sb = b1.slice(0, 6).map((b) => [b[0], ny + 1, ny + 2, ny - 2, ny + 1, 1]);
    box.today = { date, complete: false, prev_close: ny, sigma: us.assist.sigma, ema_seed: null, last_bar: new Date(sb[5][0]).toISOString(), open_t: openT, bars: sb, trades: [] };
    box.gen = "2026-12-28T14:15:00Z";
    await page.evaluate(() => window.appRefresh()); await page.waitForTimeout(700);
    const b2 = await bars();
    ok(b2.length === 7 && b2.slice(0, 5).every((b) => Math.abs(b[1] - (ny + 2)) < 0.01), `${name}: świece z serwera nie zastąpiły sklejonych w przeglądarce`);
    ok(await page.evaluate(() => /na żywo co do sekundy/.test(document.getElementById("cfdLiveInfo").textContent)), `${name}: po podmianie świec notowania na żywo stanęły`);
  }
  ok(!errs.length, `${name}: ${errs.join(" | ")}`);
  await ctx.close();
}
await browser.close(); srvr.close();
console.log(fails.length ? `❌ ${fails.length} z ${checks}:\n- ${fails.join("\n- ")}` : `✅ notowania na żywo: ${checks} sprawdzeń OK`);
process.exit(fails.length ? 1 : 0);
