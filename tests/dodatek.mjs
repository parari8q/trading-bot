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
ok(JSON.stringify(man.permissions) === '["storage"]' && !man.host_permissions && !man.background && !man.optional_permissions, "Manifest: dodatek chce więcej niż pamięci");
ok(man.content_scripts.length === 2 && man.content_scripts.every((c) => c.matches.length === 1 && c.js.length === 1 && !c.all_frames && !c.world), "Manifest: nieoczekiwane strony albo skrypty");
ok(man.content_scripts[1].matches[0] === "https://xstation5.xtb.com/*" && man.content_scripts[1].js[0] === "panel.js", "Manifest: zły adres XTB");
ok(fs.readdirSync(EXT).every((f) => ["manifest.json", "most.js", "panel.js", "INSTRUKCJA.md"].includes(f)), "Dodatek: nieoczekiwany plik");
const code = (f) => fs.readFileSync(path.join(EXT, f), "utf8").replace(/^\s*\/\/.*$/gm, "");
for (const f of ["most.js", "panel.js"]) {
  const bad = code(f).match(/fetch|XMLHttp|WebSocket|EventSource|sendBeacon|import\(|eval|Function\(|innerHTML|outerHTML|cookie|localStorage|sessionStorage|sendMessage|\bsrc\b|\.click\(|dispatchEvent|MutationObserver/);
  ok(!bad, `${f}: niedozwolone „${bad}”`);
}
const bad = code("panel.js").match(/querySelector|getElement|document\.(body|forms|all|title|activeElement|addEventListener)|innerText|keydown|keyup|keypress|'input'|"input"|postMessage|location|readText/);
ok(!bad, `panel.js czyta stronę XTB: „${bad}”`);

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
const cdp = await ctx.newCDPSession(xtb);
// panel siedzi w zamkniętym shadow DOM (strona XTB go nie widzi), więc test sięga do niego przez DevTools
async function inPanel(fn, arg) {
  const { root } = await cdp.send("DOM.getDocument", { depth: -1, pierce: true });
  const find = (n) => (n.shadowRootType === "closed" ? n : [...(n.shadowRoots || []), ...(n.children || [])].map(find).find(Boolean));
  const sr = find(root);
  if (!sr) return null;
  const { object } = await cdp.send("DOM.resolveNode", { backendNodeId: sr.backendNodeId });
  const r = await cdp.send("Runtime.callFunctionOn", { objectId: object.objectId, functionDeclaration: `function(arg){return (${fn})(this,arg)}`, arguments: [{ value: arg }], returnByValue: true });
  return r.result.value;
}
const text = () => inPanel((r) => r.querySelector(".p").innerText);
async function until(re, ms = 15000) {
  for (const t0 = Date.now(); Date.now() - t0 < ms;) { const t = await text(); if (t && re.test(t)) return t; await new Promise((r) => setTimeout(r, 40)); }
  return null;
}
ok(await until(/Brak połączenia z aplikacją/), "Panel: brak informacji, że aplikacja nie jest połączona");

// strona XTB przebudowuje się po zalogowaniu i wyrzuca wszystko, co było na niej wcześniej – panel ma wrócić
await xtb.evaluate(() => { const b = document.body; document.documentElement.replaceChildren(document.head, b); });
ok(await until(/Brak połączenia/, 4000), "Panel: nie wrócił po przebudowaniu strony XTB");
await xtb.evaluate(() => { const x = document.documentElement.innerHTML; document.open(); document.write("<!doctype html><html>" + x + "</html>"); document.close(); });
await xtb.waitForSelector("#p");
ok(await until(/Brak połączenia/, 4000), "Panel: nie wrócił po podmianie dokumentu XTB");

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
if (process.env.SHOT) await xtb.screenshot({ path: process.env.SHOT });
// ceny w panelu = ceny w aplikacji (sesja próbna biegnie dalej, więc porównujemy chwilę, w której aplikacja się nie zmieniła)
let same = false, appP, panP;
for (let i = 0; i < 100 && !same; i++) {
  const get = () => app.$$eval("#asOrders [data-copy]", (bs) => bs.map((b) => b.dataset.copy).sort());
  appP = await get(); await new Promise((r) => setTimeout(r, 60));
  panP = await inPanel((r) => [...r.querySelectorAll(".c button b")].map((b) => b.textContent).sort());
  same = appP.length > 1 && JSON.stringify(appP) === JSON.stringify(panP) && JSON.stringify(await get()) === JSON.stringify(appP);
}
ok(same, `Panel pokazuje inne ceny niż aplikacja: ${panP} / ${appP}`);

// kopiowanie prawdziwym kliknięciem; strona XTB zostaje nietknięta
await xtb.bringToFront();
const pos = await inPanel((r) => { const b = r.querySelector(".c button"), q = b.getBoundingClientRect(); return { x: q.x + q.width / 2, y: q.y + q.height / 2, v: b.querySelector("b").textContent }; });
await xtb.mouse.click(pos.x, pos.y);
ok(await until(/Skopiowano/, 3000), "Panel: kopiowanie nie działa");
await xtb.focus("#cena"); await xtb.keyboard.press("ControlOrMeta+A"); await xtb.keyboard.press("ControlOrMeta+V");
ok((await xtb.inputValue("#cena")) === pos.v, "Panel: w schowku jest inna cena");
ok((await xtb.inputValue("#p")) === "TajneHaslo123" && (await xtb.evaluate(() => !window.kliki && window.got.length === 0)), "Dodatek zmienił coś na stronie XTB");
ok(await xtb.evaluate(() => [...document.documentElement.children].every((e) => !e.shadowRoot)), "Strona XTB widzi wnętrze panelu");
ok(xtbReq.every((p) => p === "/" || p === "/favicon.ico"), `Strona XTB dostała dodatkowe zapytania: ${xtbReq}`);

// co dodatek zapamiętał: żadnych haseł, loginów, kapitału
const ev = [];
cdp.on("Runtime.executionContextCreated", (e) => ev.push(e.context));
await cdp.send("Runtime.enable");
const iso = ev.find((c) => c.origin.startsWith("chrome-extension://"));
const mem = async () => (await cdp.send("Runtime.evaluate", { contextId: iso.id, expression: "chrome.storage.local.get(null).then(JSON.stringify)", awaitPromise: true, returnByValue: true })).result.value;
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
await say(app, { state: "off" });
ok(await until(/Łączę z aplikacją/, 3000) && await until(/Asystent nie działa/, 9000), "Panel: brak opisu po wyjściu z Asystenta");
await say(app, { state: "live", price: "100.5", signals: [{ entry: "10.5", dir: 1, name: "stary", fresh: true }] });
ok(await until(/stary/, 3000), "Panel: brak sygnału przed uśpieniem");
// uśpiona karta: cofamy czas ostatniego odezwania się w pamięci dodatku
await cdp.send("Runtime.evaluate", { contextId: iso.id, awaitPromise: true, expression: `chrome.storage.local.get(null).then(a => { for (const k of Object.keys(a)) if (k.startsWith("rynek:")) a[k].at = Date.now() - 200e3; return chrome.storage.local.set(a); })` });
const sl = await until(/Karta aplikacji milczy od/, 4000);
ok(sl && !/stary|10\.5/.test(sl), "Panel: po uśpieniu karty aplikacji wisi stary sygnał albo brak opisu");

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
  await live.clock.install({ time: now });
  await live.addInitScript(() => { const ids = ["orb30", "orb30s", "noise", "noise1r"]; localStorage.setItem("asystent", JSON.stringify({ key: "k", on: true, "s-US100": ids })); });
  await live.goto("https://parari8q.github.io/trading-bot/" + hash);
  const x = await until(/US100[\s\S]*Wejście/, 12000);
  ok(x && !/próbny/.test(x) && /US100/.test(x), `${name}: sygnał na żywo nie dotarł do panelu: ${await text()} ${le.join(" | ")}`);
  ok(!le.length, `${name}: ${le.join(" | ")}`);
  if (process.env.SHOT) await xtb.screenshot({ path: process.env.SHOT.replace(".png", `-${hash.slice(2, 5)}.png`) });
  await live.close();
  ok(await until(/Brak połączenia/, 5000), `${name}: panel nie wyczyścił się po zamknięciu karty`);
}
ok(!errs.length, errs.join(" | "));
await ctx.close();
fs.rmSync(dir, { recursive: true, force: true });
console.log(fails.length ? `✗ ${fails.length} z ${checks}:\n- ${fails.join("\n- ")}` : `✓ dodatek do XTB: ${checks} sprawdzeń`);
process.exit(fails.length ? 1 : 0);
