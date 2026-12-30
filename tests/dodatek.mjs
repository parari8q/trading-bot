// Test dodatku do przeglądarki (dodatek-xtb/) w prawdziwym Chromium: aplikacja w trybie próbnym w jednej karcie,
// podstawiona strona XTB w drugiej. Pilnuje też obietnicy: dodatek nie czyta strony XTB, nie wysyła danych i nie składa zleceń.
// Uruchom: node tests/dodatek.mjs [katalog=_site]
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const HERE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SITE = path.resolve(HERE, process.argv[2] || "_site"), EXT = path.join(HERE, "dodatek-xtb");
const fails = []; let checks = 0;
const ok = (c, msg) => { checks++; if (!c) fails.push(msg); };

// 1. Uprawnienia i kod
const man = JSON.parse(fs.readFileSync(path.join(EXT, "manifest.json"), "utf8"));
ok(JSON.stringify(man.permissions) === '["storage","sidePanel"]' && !man.host_permissions && !man.optional_permissions && !man.optional_host_permissions && !man.externally_connectable, "Manifest: dodatek chce więcej, niż obiecaliśmy");
ok(man.content_scripts.length === 1 && JSON.stringify(man.content_scripts[0].matches) === '["https://parari8q.github.io/trading-bot/*"]' && !/xtb\.com/.test(JSON.stringify(man)), "Manifest: dodatek ma dostęp do strony innej niż aplikacja");
ok(fs.readdirSync(EXT).every((f) => ["manifest.json", "start.js", "most.js", "panel.html", "panel.js", "INSTRUKCJA.md"].includes(f)), "Dodatek: nieoczekiwany plik");
const code = (f) => fs.readFileSync(path.join(EXT, f), "utf8").replace(/^\s*\/\/.*$/gm, "");
for (const f of ["start.js", "most.js", "panel.js"]) {
  const bad = code(f).match(/fetch|XMLHttp|WebSocket|EventSource|sendBeacon|import\(|eval|Function\(|innerHTML|outerHTML|cookie|localStorage|sessionStorage|sendMessage|\bsrc\b|\.click\(|dispatchEvent|chrome\.(tabs|scripting|debugger|windows)|readText/);
  ok(!bad, `${f}: niedozwolone „${bad}”`);
}

// 2. Działanie
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "dodatek-"));
const ctx = await chromium.launchPersistentContext(dir, { ...(process.env.CHROME ? { executablePath: process.env.CHROME } : { channel: "chromium" }), headless: true,
  viewport: { width: 1280, height: 800 }, serviceWorkers: "block", args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`] });
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png" };
const xtbReq = [];
await ctx.route(/^https?:/, (route) => {
  const u = new URL(route.request().url());
  if (u.host === "xstation5.xtb.com") {
    xtbReq.push(u.pathname);
    return route.fulfill({ contentType: "text/html; charset=utf-8", body: `<!doctype html><title>x</title><body style="background:#222;color:#ccc;height:100vh"><h1>Strona zastępcza XTB</h1>
      <form><input id="u"><input id="p" type="password"><input id="cena"><button type="button" id="kup" onclick="window.kliki=1">KUP</button></form>
      <script>window.got=[];addEventListener('message',e=>got.push(e.data))</script>` });
  }
  if (u.host === "parari8q.github.io") {
    let p = decodeURIComponent(u.pathname).replace(/^\/trading-bot/, ""); if (p.endsWith("/")) p += "index.html";
    const f = path.join(SITE, p);
    if (f.startsWith(SITE) && fs.existsSync(f)) return route.fulfill({ contentType: TYPES[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
    return route.fulfill({ status: 404, body: "" });
  }
  return route.fulfill({ status: 204, body: "" });
});
const xtb = await ctx.newPage(), errs = [];
xtb.on("pageerror", (e) => errs.push("XTB: " + e.message));
await xtb.goto("https://xstation5.xtb.com/");
// panel.html otwarty w zwykłej karcie: ta sama strona, którą przeglądarka pokazuje w bocznym panelu
const sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent("serviceworker", { timeout: 10000 });
ok((await sw.evaluate(() => chrome.sidePanel.getPanelBehavior())).openPanelOnActionClick === true, "Ikona dodatku nie otwiera panelu");
const panel = await ctx.newPage();
panel.on("pageerror", (e) => errs.push("Panel: " + e.message));
// Playwright daje stronie „gest użytkownika” przy każdym evaluate, więc blokadę dźwięku do pierwszego kliknięcia podstawiamy
await panel.addInitScript(() => {
  let klik = false; addEventListener("pointerdown", (e) => { klik = klik || e.isTrusted; }, true);
  const st = Object.getOwnPropertyDescriptor(BaseAudioContext.prototype, "state").get;
  Object.defineProperty(AudioContext.prototype, "state", { get() { return klik ? st.call(this) : "suspended"; } });
});
await panel.addInitScript(() => { window.dzw = 0; const f = OscillatorNode.prototype.start; OscillatorNode.prototype.start = function (...a) { window.dzw++; return f.apply(this, a); }; });
const rings = () => panel.evaluate(() => window.dzw / 4);
await panel.setViewportSize({ width: 360, height: 800 });
await panel.goto(`chrome-extension://${new URL(sw.url()).host}/panel.html`);
const text = () => panel.innerText("body");
async function until(re, ms = 15000) {
  for (const t0 = Date.now(); Date.now() - t0 < ms;) { const t = await text(); if (t && re.test(t)) return t; await new Promise((r) => setTimeout(r, 40)); }
  return null;
}
ok(await until(/Brak połączenia z aplikacją/), "Panel: brak informacji, że aplikacja nie jest połączona");

// dźwięk: bez kliknięcia przeglądarka go blokuje i panel mówi o tym wprost
ok(await until(/Kliknij tutaj, żeby włączyć dźwięk/, 3000), "Panel: brak informacji o zablokowanym dźwięku");
await panel.click("#snd");
ok(await until(/Dźwięk włączony/, 3000) && (await rings()) === 1, "Panel: kliknięcie nie włącza dźwięku");

// hasło i pola na stronie XTB
await xtb.fill("#u", "jan@example.com"); await xtb.type("#p", "TajneHaslo123"); await xtb.fill("#cena", "1");

const app = await ctx.newPage();
app.on("pageerror", (e) => errs.push("Aplikacja: " + e.message));
await app.goto("https://parari8q.github.io/trading-bot/#/asystent/US100");
await app.waitForSelector("#asDemo");
await app.evaluate(() => localStorage.setItem("asystent", JSON.stringify({ capital: 98765, key: "" })));
for (const v of await app.$$eval("#asStrat input", (xs) => xs.map((x) => x.value))) await app.check(`#asStrat input[value="${v}"]`);
await app.selectOption("#asSpeed", "2000");
await app.click("#asDemo");
const t = await until(/tryb próbny[\s\S]*Wejście/, 40000);
ok(t && /To stara sesja/.test(t) && /(KUP|SPRZEDAJ) US100 po rynku|pozycja trwa/.test(t) && /Stop/.test(t), `Panel: brak sygnału z trybu próbnego: ${t}`);
if (process.env.SHOT) await panel.screenshot({ path: process.env.SHOT });
// ceny w panelu = ceny w aplikacji (sesja próbna biegnie dalej, więc porównujemy chwilę, w której aplikacja się nie zmieniła)
let same = false, appP, panP;
for (let i = 0; i < 100 && !same; i++) {
  const get = () => app.$$eval("#asOrders [data-copy]", (bs) => bs.map((b) => b.dataset.copy).sort());
  appP = await get(); await new Promise((r) => setTimeout(r, 60));
  panP = await panel.$$eval(".c button b", (bs) => bs.map((b) => b.textContent).sort());
  same = appP.length > 1 && JSON.stringify(appP) === JSON.stringify(panP) && JSON.stringify(await get()) === JSON.stringify(appP);
}
ok(same, `Panel pokazuje inne ceny niż aplikacja: ${panP} / ${appP}`);

// kopiowanie prawdziwym kliknięciem; strona XTB zostaje nietknięta
await panel.bringToFront();
const val = await panel.textContent(".c button b");
await panel.click(".c button");
ok(await until(/Skopiowano/, 3000), "Panel: kopiowanie nie działa");
await xtb.bringToFront(); await xtb.focus("#cena"); await xtb.keyboard.press("ControlOrMeta+A"); await xtb.keyboard.press("ControlOrMeta+V");
ok((await xtb.inputValue("#cena")) === val, "Panel: w schowku jest inna cena");
ok((await xtb.inputValue("#p")) === "TajneHaslo123" && (await xtb.evaluate(() => !window.kliki && window.got.length === 0)), "Dodatek zmienił coś na stronie XTB");
ok(await xtb.evaluate(() => document.documentElement.children.length === 2), "Dodatek dołożył coś do strony XTB");
ok(xtbReq.every((p) => p === "/" || p === "/favicon.ico"), `Strona XTB dostała dodatkowe zapytania: ${xtbReq}`);

// co dodatek zapamiętał: żadnych haseł, loginów, kapitału
const mem = () => sw.evaluate(() => chrome.storage.local.get(null).then(JSON.stringify));
const m1 = await mem();
ok(/rynek:demo/.test(m1) && !/TajneHaslo|jan@example|98765/.test(m1), "Pamięć dodatku: brak sygnałów albo są w niej dane z XTB/konta");

// złośliwa albo zepsuta wiadomość nie przechodzi
await app.evaluate(() => { window.postMessage({ type: "xtb-panel", id: "<b>zly", state: "live", signals: [] }, "*"); window.postMessage({ type: "xtb-panel", id: "US30", state: "live", price: "1<img>", signals: [{ entry: "abc" }, { entry: "10.5", dir: 1, name: "<img src=x>", fresh: true }] }, "*"); });
ok(await until(/US30[\s\S]*<img src=x>[\s\S]*10\.5/, 4000), "Panel: poprawny sygnał US30 nie dotarł jako zwykły tekst");
ok(!/zly|abc|1<img>/.test(await mem()), "Most przepuścił zły kształt danych");
ok(await until(/Notowania stoją/, 4000), "Panel: brak ostrzeżenia o starych notowaniach");

// druga karta aplikacji nie gasi pierwszej, wyjście z Asystenta i uśpiona karta mają własny opis
const say = (pg, x) => pg.evaluate((d) => window.postMessage({ type: "xtb-panel", id: "US30", ...d }, "*"), x);
const app2 = await ctx.newPage();
await app2.goto("https://parari8q.github.io/trading-bot/");
await app.evaluate(() => { location.hash = "#/"; });
await app.waitForTimeout(500);
for (const p of [app, app2]) await say(p, { state: "wait", openT: Date.UTC(2026, 11, 28, 14, 30) });
ok(await until(/Czeka na sesję \(15:30\)/, 4000), "Panel: brak oczekiwania na sesję");
await app2.close(); await new Promise((r) => setTimeout(r, 1500));
ok(/Czeka na sesję/.test(await text()), "Panel: zamknięcie drugiej karty zgasiło pierwszą");
// dźwięk przy karcie XTB na wierzchu: nowy sygnał i wyjście po razie, powtórka tego samego i stary sygnał po cichu
await xtb.bringToFront();
{
  const sig = { entry: "10.5", dir: 1, name: "dzwonek", fresh: true, t: Date.now() }, r0 = await rings();
  const n = async (signals) => { await say(app, { state: "live", price: "10.5", signals }); await new Promise((r) => setTimeout(r, 400)); return (await rings()) - r0; };
  ok((await n([sig])) === 1, "Dźwięk: nowy sygnał milczy");
  ok((await n([{ ...sig, fresh: false, t: sig.t + 300e3 }])) === 1, "Dźwięk: ten sam sygnał dzwoni drugi raz");
  ok((await n([{ ...sig, done: true }])) === 2, "Dźwięk: koniec pozycji milczy");
  ok((await n([{ ...sig, name: "dawny", t: Date.now() - 3600e3 }])) === 2, "Dźwięk: sygnał sprzed godziny dzwoni");
  await panel.click("#snd");
  ok((await n([{ ...sig, name: "cichy" }])) === 2 && /Dźwięk wyłączony/.test(await text()), "Dźwięk: wyłącznik nie działa");
  await panel.click("#snd");
}
await say(app, { state: "off" });
ok(await until(/Łączę z aplikacją/, 3000) && await until(/Asystent nie działa/, 9000), "Panel: brak opisu po wyjściu z Asystenta");
await say(app, { state: "live", price: "100.5", signals: [{ entry: "10.5", dir: 1, name: "stary", fresh: true }] });
ok(await until(/stary/, 3000), "Panel: brak sygnału przed uśpieniem");
// uśpiona karta: cofamy czas ostatniego odezwania się w pamięci dodatku
await sw.evaluate(async () => { const a = await chrome.storage.local.get(null); for (const k of Object.keys(a)) if (k.startsWith("rynek:")) a[k].at = Date.now() - 200e3; await chrome.storage.local.set(a); });
const sl = await until(/Karta aplikacji milczy od/, 4000);
ok(sl && !/stary|10\.5/.test(sl), "Panel: po uśpieniu karty aplikacji wisi stary sygnał albo brak opisu");

// własna pozycja: „Wszedłem” → dziennik aplikacji → „ZAMKNIJ TERAZ” → „Wyszedłem”
{
  const t = Date.now(), base = { sid: "noise1r", name: "Szum testowy", status: "✓ sprawdzona", grade: "ok", why: "bo test", dir: 1, t, entry: "100.0", stop: "90.0", target: "130.0", line: "90.0", hold: 95, until: t + 36e5, age: 1, fresh: true };
  const live = (price, s = {}, x = {}) => say(app, { state: "live", price, tickAt: Date.now(), closeT: t + 36e5, left: 60, signals: [{ ...base, ...s }], ...x });
  const jr = (pg) => pg.evaluate((k) => JSON.parse(localStorage.getItem(k) || "[]"), "dziennik");
  const has = async (re, msg, ms = 4000) => ok(await until(re, ms), `${msg}: ${await text()}`);
  await live("101.0", {}, { soon: [{ name: "EMA", grade: "wip", dir: 1, level: "105.0", at: t + 6e5 }] });
  await has(/✓ sprawdzona[\s\S]*Zwykle trwa ok\. 1 godz\. 35 min[\s\S]*Do sygnału \(kupno\) brakuje 4,0 pkt/, "Panel: brak oceny, czasu trwania albo zapowiedzi");
  ok(!/Za późno/.test(await text()), "Panel: niesłuszne ostrzeżenie o spóźnieniu");
  await live("103.0"); await has(/Za późno, odpuść: cena uciekła już o 3,0 pkt/, "Panel: brak ostrzeżenia o uciekającej cenie");
  await live("99.0", { age: 20 }); await has(/od sygnału minęło 20 min/, "Panel: brak ostrzeżenia o starym sygnale");
  await live("101.0", { grade: "fail" }); await has(/nie przeszła testów\. Lepiej odpuść/, "Panel: brak ostrzeżenia o słabej strategii");
  await live("101.0"); await until(/✓ sprawdzona/);
  await panel.click("text=✓ Wszedłem");
  await panel.fill("#f input >> nth=1", "200"); await panel.click("text=Zapisz wejście");
  await has(/stop musi być poniżej wejścia/, "Panel: przyjął stop po złej stronie");
  await live("102.0"); await panel.waitForTimeout(300);
  ok((await panel.inputValue("#f input >> nth=1")) === "200", "Panel: nowa cena skasowała wpisywane dane");
  await panel.fill("#f input >> nth=0", "101,5"); await panel.fill("#f input >> nth=1", "90"); await panel.click("text=Zapisz wejście");
  await has(/Twoja pozycja: US30 long[\s\S]*Trwa 0 min, ta strategia zwykle trzyma ok\. 1 godz\. 35 min[\s\S]*Do stopa 12,0 pkt · do celu 28,0 pkt/, "Panel: zły opis pozycji");
  await panel.waitForTimeout(500);
  let j = await jr(app);
  ok(j.length === 1 && j[0].symbol === "US30" && j[0].dir === "long" && j[0].entry === 101.5 && j[0].stop === 90 && j[0].account === "paper" && j[0].exit == null && j[0].qty > 0 && j[0].sig.s === "noise1r", `Dziennik: zły wpis wejścia ${JSON.stringify(j)}`);
  ok(!/wpis:/.test(await mem()), "Dodatek: potwierdzony wpis nie zniknął z kolejki");
  const r0 = await rings();
  await live("104.0", { fresh: false, done: true, reason: "powrót do szumu", out: t, gone: 0 });
  await has(/ZAMKNIJ TERAZ[\s\S]*Strategia wyszła o/, "Panel: brak „ZAMKNIJ TERAZ”");
  ok((await rings()) > r0, "Panel: wyjście strategii milczy");
  await say(app, { state: "live", price: "104.0", tickAt: Date.now(), left: 50, signals: [] }); await panel.waitForTimeout(500);
  ok(/ZAMKNIJ TERAZ/.test(await text()), "Panel: „ZAMKNIJ TERAZ” zniknęło razem z sygnałem");
  // po minucie dzwoni ponownie (cofamy czas ostatniego dzwonka)
  const r1 = await rings();
  await sw.evaluate(async () => { const a = await chrome.storage.local.get(null); for (const k of Object.keys(a)) if (k.startsWith("poz:")) { a[k].rang.at -= 61e3; await chrome.storage.local.set({ [k]: a[k] }); } });
  await panel.waitForTimeout(1500);
  ok((await rings()) === r1 + 1, "Panel: „ZAMKNIJ TERAZ” nie przypomina po minucie");
  // panel otwarty na nowo pamięta pozycję
  await panel.reload(); await has(/ZAMKNIJ TERAZ/, "Panel: po ponownym otwarciu zgubił pozycję");
  await panel.click("text=✓ Wyszedłem"); await panel.fill("#f input", "104"); await panel.click("text=Zapisz wyjście");
  await panel.waitForTimeout(500); j = await jr(app);
  ok(j.length === 1 && j[0].exit === 104 && !!j[0].date_out && !/Twoja pozycja/.test(await text()), `Dziennik: zły wpis wyjścia ${JSON.stringify(j)}`);
  // wpis zrobiony, gdy żadna karta aplikacji nie słucha, trafia do dziennika po jej otwarciu; pomyłkę można usunąć
  await live("101.0", { name: "druga", t: t + 12 * 60e3 }); await until(/druga/);
  await panel.click("text=✓ Wszedłem"); await app.goto("about:blank"); await panel.click("text=Zapisz wejście"); await panel.waitForTimeout(300);
  ok(/wpis:/.test(await mem()), "Dodatek: wpis bez otwartej aplikacji przepadł");
  await app.goto("https://parari8q.github.io/trading-bot/"); await app.waitForTimeout(1500);
  ok((await jr(app)).length === 2 && !/wpis:/.test(await mem()), "Dziennik: zaległy wpis nie dotarł");
  await panel.click("text=Pomyłka, usuń"); await panel.click("text=Na pewno usunąć?"); await panel.waitForTimeout(500);
  ok((await jr(app)).length === 1 && !/Twoja pozycja/.test(await text()), "Dziennik: pomyłka nie została usunięta");
  // „Usuń”: sygnał znika i milczy, inne zostają, „Przywróć” cofa; własna pozycja jest dalej pilnowana
  const two = (x = {}) => say(app, { state: "live", price: "101.0", tickAt: Date.now(), closeT: t + 36e5, left: 60, signals: [{ ...base, sid: "orb30", name: "spóźniony", dir: -1, stop: "110.0", target: "80.0", line: "110.0", ...x }, { ...base, name: "zostaje", t: t + 24 * 60e3 }] });
  await two(); await until(/spóźniony/);
  await panel.click(".s:has-text('spóźniony') >> text=✓ Wszedłem"); await panel.click("text=Zapisz wejście"); await until(/Twoja pozycja/);
  await panel.click("[aria-label='Usuń z listy: spóźniony']"); await has(/Usunięte z listy: 1\. Przywróć/, "Panel: brak możliwości przywrócenia");
  ok(!(await panel.innerText("#b")).includes("spóźniony") && /zostaje/.test(await text()), "Panel: usunięty sygnał został albo zniknął też inny");
  await two(); await panel.reload(); await has(/Usunięte z listy: 1/, "Panel: po ponownym otwarciu zapomniał o usunięciu");
  ok(!(await panel.innerText("#b")).includes("spóźniony"), "Panel: usunięty sygnał wrócił");
  await two({ fresh: false, done: true, reason: "cel", out: t, gone: 0 }); await has(/ZAMKNIJ TERAZ/, "Panel: po usunięciu sygnału przestał pilnować pozycji");
  await panel.click("text=Pomyłka, usuń"); await panel.click("text=Na pewno usunąć?"); await panel.waitForTimeout(300);
  await two(); await panel.waitForTimeout(300);
  const r2 = await rings();
  await two({ fresh: false, done: true, reason: "cel", out: t, gone: 0 }); await panel.waitForTimeout(400);
  ok((await rings()) === r2, "Panel: usunięty sygnał dalej dzwoni");
  await panel.click("text=Przywróć"); await until(/spóźniony/, 3000);
  ok((await panel.innerText("#b")).includes("spóźniony"), "Panel: „Przywróć” nie działa");
  // obcy kształt nie zapisze się w dzienniku
  await app.evaluate(() => window.postMessage({ type: "xtb-wpis", key: "wpis:q", id: "xabcdefgh", op: "in", market: "<b>", entry: 1, stop: 2, t: 1 }, "*")); await app.waitForTimeout(200);
  ok((await jr(app)).length === 1, "Dziennik: przyjął zepsuty wpis");
}

// zamknięcie karty aplikacji czyści panel
await app.close();
ok(await until(/Brak połączenia z aplikacją/, 5000), "Panel: po zamknięciu aplikacji zostały stare sygnały");

// prawdziwa ścieżka na żywo (Asystent, potem „Na żywo”): podstawiony Finnhub i zegar w środku sesji, kurs wybija w górę
const day = new Date(Date.now() + 864e5); while ([0, 6].includes(day.getUTCDay())) day.setUTCDate(day.getUTCDate() + 1);
const nyOpen = [13.5, 14.5].map((x) => Date.UTC(day.getUTCFullYear(), day.getUTCMonth(), day.getUTCDate()) + x * 36e5)
  .find((x) => new Intl.DateTimeFormat("en-GB", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit" }).format(new Date(x)) === "09:30");
for (const [hash, name] of [["#/asystent/US100", "Asystent"], ["#/cfd/US100", "Na żywo"]]) {
  const live = await ctx.newPage(), le = [];
  live.on("pageerror", (e) => le.push(e.message));
  await live.route(/finnhub\.io\/api/, (r) => r.fulfill({ json: { c: 600, pc: 600, o: 600, h: 600, l: 600, t: 0 } }));
  const now = nyOpen + 62 * 60e3;
  await live.routeWebSocket(/finnhub\.io/, (ws) => ws.onMessage((m) => {
    if (JSON.parse(m).symbol !== "QQQ") return;
    const data = [];
    for (let t = nyOpen + 1000; t < now; t += 30e3) { const mn = (t - nyOpen) / 60e3; data.push({ s: "QQQ", t, p: 600 + (mn < 40 ? Math.sin(mn) * 0.4 : (mn - 40) * 0.25) }); }
    const iv = setInterval(() => { try { ws.send(JSON.stringify({ type: "trade", data })); } catch { clearInterval(iv); } }, 500);
    ws.onClose(() => clearInterval(iv));
  }));
  // zegar przesuwamy tylko w karcie aplikacji (page.clock przestawia też panel)
  await live.addInitScript((d) => { const R = Date; window.Date = class extends R { constructor(...x) { if (x.length) super(...x); else super(R.now() + d); } static now() { return R.now() + d; } }; }, now - Date.now());
  await live.addInitScript(() => { const ids = ["orb30", "orb30s", "noise", "noise1r"]; localStorage.setItem("asystent", JSON.stringify({ key: "k", on: true, "s-US100": ids })); });
  await live.goto("https://parari8q.github.io/trading-bot/" + hash);
  const r0 = await rings(), x = await until(/US100[\s\S]*(Wejście|zagranie zakończone)/, 12000);
  ok(x && !/próbny/.test(x) && /US100/.test(x), `${name}: sygnał na żywo nie dotarł do panelu: ${await text()} ${le.join(" | ")}`);
  ok(!le.length, `${name}: ${le.join(" | ")}`);
  if (process.env.SHOT) await panel.screenshot({ path: process.env.SHOT.replace(".png", `-${hash.slice(2, 5)}.png`) });
  await live.close();
  ok(await until(/Brak połączenia/, 5000), `${name}: panel nie wyczyścił się po zamknięciu karty`);
}
ok(!errs.length, errs.join(" | "));
await ctx.close();
fs.rmSync(dir, { recursive: true, force: true });
console.log(fails.length ? `✗ ${fails.length} z ${checks}:\n- ${fails.join("\n- ")}` : `✓ dodatek do XTB: ${checks} sprawdzeń`);
process.exit(fails.length ? 1 : 0);
