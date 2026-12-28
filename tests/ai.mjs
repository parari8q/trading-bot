// Test tekstów Gemini i rozmowy o zagraniu (app/ai.js) na komputerze i telefonie. Gemini i teksty bota są podstawione,
// więc test nie używa klucza ani limitu. Uruchom: node tests/ai.mjs [katalog=_site]   SHOTS=katalog zapisuje zrzuty.
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium, devices } from "playwright";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", process.argv[2] || "_site");
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json", ".css": "text/css", ".svg": "image/svg+xml" };
const srv = http.createServer((q, r) => {
  let p = decodeURIComponent(new URL(q.url, "http://x").pathname); if (p.endsWith("/")) p += "index.html";
  const f = path.join(ROOT, p);
  if (!f.startsWith(ROOT) || !fs.existsSync(f)) { r.writeHead(404); r.end(); return; }
  r.writeHead(200, { "Content-Type": TYPES[path.extname(f)] || "application/octet-stream" }); fs.createReadStream(f).pipe(r);
});
await new Promise((r) => srv.listen(0, r));
const URL0 = `http://localhost:${srv.address().port}/`;
const fails = []; let checks = 0;
const ok = (c, m) => { checks++; if (!c) fails.push(m); };
const today = new Date().toLocaleDateString("en-CA", { timeZone: "Europe/Warsaw" });
const now = new Date().toISOString();
const DATA = {
  "brief.json": { date: today, generated_utc: now, calendar_ok: true, lead: "Po południu inflacja z USA <b>x</b>.",
    calendar: [{ time: "14:30", country: "USA", name: "Inflacja CPI", impact: "High", forecast: "0.3%", previous: "0.2%" }],
    points: [{ markets: ["US100", "US30"], text: "O 14:30 inflacja, ruch może być większy.", src: ["K", "N1"] }],
    news: [{ id: "N1", title: "Tytuł", source: "Źródło", url: "https://example.com/a" }] },
  "weekly.json": { reports: [{ date: today, summary: "Tydzień bez wyraźnego wzoru.", watch: "Wyjścia na czas w ORB 30.",
    items: [{ id: "orb5", name: "ORB 5", n: 187, enough: true, title: "Zyski z kilku zagrań", text: "Opis." }, { id: "A1", name: "A1", n: 1, enough: false, title: "Za wcześnie", text: "Opis." }] }] },
  "reviews.json": Object.fromEntries(["orb5", "A_reversal"].map((k) => [k, { date: today, verdict: "niepewna", summary: "Wynik zależy od kilku dni.",
    holes: [{ title: "Mało sesji", text: "Opis dziury.", test: "Policzyć bez pięciu najlepszych dni.", weight: "wysoka" }] }])),
};
const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});

async function scenario(name, opts) {
  const ctx = await browser.newContext({ ...opts, serviceWorkers: "block" });
  const calls = []; let mode = "ok", minuteFrom = 0; let texts = DATA;
  await ctx.route(/data\/ai\//, (r) => r.fulfill({ json: texts[new URL(r.request().url()).pathname.split("/").pop()] || {} }));
  await ctx.route(/^https:\/\/(?!localhost)/, async (r) => {
    const q = r.request(), u = q.url();
    if (!u.includes("generativelanguage")) return r.fulfill({ status: 204, body: "" });
    ok(!u.includes("klucz-test"), `${name}: klucz w adresie zapytania`);
    if (u.includes("pageSize")) return r.fulfill({ json: { models: ["gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.8-flash-tts", "gemini-3.5-flash", "gemini-3-flash-preview", "gemini-2.5-flash", "gemini-3.5-flash-lite"].map((m) => ({ name: `models/${m}`, supportedGenerationMethods: ["generateContent"] })) } });
    calls.push({ u, body: q.postDataJSON(), key: q.headers()["x-goog-api-key"] });
    if (mode === "busy" && u.includes("3.8")) return r.fulfill({ status: 503, body: "{}" });
    const day = JSON.stringify({ error: { details: [{ violations: [{ quotaId: "GenerateRequestsPerDayPerProjectPerModel-FreeTier" }] }, { retryDelay: "20s" }] } });
    if (mode === "limit" || (mode === "day" && !u.includes("lite"))) return r.fulfill({ status: 429, body: day });
    if (mode === "minute") { if (calls.length - minuteFrom >= 5) mode = "ok"; else return r.fulfill({ status: 429, body: JSON.stringify({ error: { details: [{ retryDelay: "1s" }] } }) }); }
    if (mode === "bad") return r.fulfill({ status: 400, body: JSON.stringify({ error: { message: "API key not valid" } }) });
    return r.fulfill({ json: { candidates: [{ content: { parts: [{ text: "myśl", thought: true }, { text: "**Cena wróciła** o 16:10.\n\n- pierwszy\n- <img src=x onerror=alert(1)>" }] } }] } });
  });
  const page = await ctx.newPage(), errs = [];
  page.on("pageerror", (e) => errs.push(e.message));
  const shot = (n) => process.env.SHOTS && page.screenshot({ path: path.join(process.env.SHOTS, `${name}-${n}.png`) });
  const fits = async (w) => ok(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 2, `${name}: ${w} szersze niż ekran`);
  const go = async (h, sel) => { await page.goto("about:blank"); await page.goto(URL0 + h); ok(await page.waitForSelector(sel, { timeout: 15000 }).catch(() => null), `${name}: ${h} brak ${sel}`); };

  await go("#/", '[data-ai="brief"] details');
  ok(!(await page.$('[data-ai="brief"] summary b + span b')), `${name}: HTML z tekstu modelu nie jest zamieniony na zwykły tekst`);
  await shot("dzis"); await page.click('[data-ai="brief"] summary');
  ok(/prognoza 0,3%/.test(await page.textContent('[data-ai="brief"]')) && !!(await page.$('[data-ai="brief"] a[href="https://example.com/a"]')), `${name}: skrót bez kalendarza lub źródła`);
  await fits("skrót"); await shot("dzis-otwarty");
  await go("#/zagrania/US100", '[data-ai="weekly"] details');
  await page.click('[data-ai="weekly"] summary');
  ok(/za mało na wnioski/.test(await page.textContent('[data-ai="weekly"]')), `${name}: komentarz bez ostrzeżenia o małej liczbie zagrań`);
  await fits("komentarz"); await shot("komentarz");
  await go("#/cfdstrat/US100/orb5", '[data-ai="review"] details');
  await page.click('[data-ai="review"] summary'); await fits("recenzja"); await shot("recenzja");
  const vid = JSON.parse(fs.readFileSync(path.join(ROOT, "data/variants.json"))).find((v) => v.strategy === "A_reversal").id;
  await go(`#/variant/${vid}`, '[data-ai="review"] details');

  // rozmowa: najpierw klucz, potem pytanie, ciąg dalszy, zapasowy model, limit, zły klucz
  await go("#/cfdstrat/US100/orb5", "tr[data-tr]");
  await page.click('tr[data-tr="0"]');                  // dotknięcie zagrania otwiera wykres sesji, pytanie jest na przycisku pod nim
  await page.waitForSelector("tr.trdet [data-ask]"); await page.click("tr.trdet [data-ask]");
  await page.waitForSelector("#aiKey"); await shot("klucz");
  await page.fill("#aiKey", "klucz-test"); await page.click(".aikey button[type=submit]");
  await page.click("#aiChips button");
  await page.waitForSelector(".aia b");
  const sys = calls[0]?.body.systemInstruction.parts[0].text || "";
  ok(calls[0]?.key === "klucz-test" && calls[0].u.includes("gemini-3.8-flash:"), `${name}: zły klucz albo model`);
  ok(/ŚWIECE 5-MIN/.test(sys) && /najdalej_na_plus_R":\d/.test(sys) && /15:30 \d/.test(sys), `${name}: w pytaniu brakuje świec lub ruchu ceny`);
  ok(!(await page.$(".aia img")) && !(await page.textContent(".ailog")).includes("myśl"), `${name}: odpowiedź pokazana niebezpiecznie`);
  await fits("rozmowa"); await shot("rozmowa");
  mode = "busy"; await page.fill("#aiQ", "A stop?"); await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.querySelectorAll(".aia b").length === 2);
  ok(calls.at(-1).u.includes("3.6") && calls.at(-1).body.contents.length === 3, `${name}: brak zapasowego modelu albo historii rozmowy`);
  const n0 = calls.length; await page.fill("#aiQ", "Dalej"); await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.querySelectorAll(".aia b").length === 3);
  ok(calls.length === n0 + 1 && !calls.at(-1).u.includes("3.8"), `${name}: przeciążony model nadal pytany jako pierwszy`);
  // limit na minutę we wszystkich modelach: aplikacja sama czeka i pyta jeszcze raz
  mode = "minute"; minuteFrom = calls.length; await page.fill("#aiQ", "A cel?"); await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.querySelectorAll(".aia b").length === 4, null, { timeout: 15000 }).catch(() => ok(false, `${name}: brak ponowienia po limicie na minutę`));
  // limit dzienny nowszych modeli: odpowiada Flash-Lite, a następne pytanie idzie od razu do niego
  await page.waitForTimeout(2100); mode = "day"; await page.fill("#aiQ", "A wejście?"); await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.querySelectorAll(".aia b").length === 5, null, { timeout: 15000 }).catch(() => ok(false, `${name}: Flash-Lite nie przejął rozmowy`));
  const before = calls.length; await page.fill("#aiQ", "A wyjście?"); await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.querySelectorAll(".aia b").length === 6, null, { timeout: 15000 }).catch(() => ok(false, `${name}: brak drugiej odpowiedzi Flash-Lite`));
  ok(calls.length === before + 1 && calls.at(-1).u.includes("lite"), `${name}: model z wyczerpanym limitem jest pytany ponownie`);
  mode = "limit"; await page.fill("#aiQ", "Jeszcze"); await page.keyboard.press("Enter");
  await page.waitForSelector(".aia.warn");
  ok(/Dzienny darmowy limit.*około \d\d:\d\d/.test(await page.textContent(".aia.warn")) && (await page.inputValue("#aiQ")) === "Jeszcze", `${name}: limit bez komunikatu albo pytanie przepadło`);
  await shot("limit"); await page.evaluate(() => localStorage.removeItem("gemini-limits"));
  mode = "bad"; await page.keyboard.press("Enter"); await page.waitForSelector("#aiKey");
  ok(!(await page.evaluate(() => localStorage.getItem("gemini-key"))), `${name}: odrzucony klucz nie został usunięty`);
  mode = "ok"; await page.click("[data-x]");

  // pozostałe rodzaje zagrań: dane da się złożyć (okno pokazuje pytania, a nie „nie mam danych”)
  await page.evaluate(() => { localStorage.setItem("gemini-key", "klucz-test");
    localStorage.setItem("dziennik", JSON.stringify([{ id: "t1", symbol: "US100", name: "Nasdaq 100", dir: "long", account: "paper", date_in: "2026-12-18", entry: 25000, stop: 24950, exit: 25100, date_out: "2026-12-18", mistakes: [], note: "test" }])); });
  const opens = async (h, sel, what) => { await go(h, sel); await page.click(sel); ok(await page.waitForSelector("#aiChips button", { timeout: 8000 }).catch(() => null), `${name}: pytanie nie działa: ${what}`); await page.click("[data-x]"); };
  await opens("#/dziennik/t1", '[data-ask^="own|"]', "własny dziennik");
  await opens("#/zagrania/US100", "#jrOne tr[data-ask]", "Analiza");
  // zaraz po otwarciu nie ma jeszcze zagrań albo są tylko w zwiniętej grupie – to nie błąd (28.12.2026 wstrzymało to publikację na godzinę)
  await go("#/cfd/US100", ".cfdcard");
  if (await page.$(".cfdcard [data-ask]")) {
    await page.$$eval("details.weakgrp", (d) => d.forEach((x) => { x.open = true; }));
    await page.click(".cfdcard [data-ask]"); ok(await page.waitForSelector("#aiChips button", { timeout: 8000 }).catch(() => null), `${name}: pytanie nie działa: Na żywo`); await page.click("[data-x]");
  }
  const vs = JSON.parse(fs.readFileSync(path.join(ROOT, "data/variants.json"))), t = vs.flatMap((v) => v.trades)[0];
  if (t) await opens(`#/chart/${t.symbol}`, 'tr[data-ask^="stock|"]', "transakcja na wykresie");
  const sg = JSON.parse(fs.readFileSync(path.join(ROOT, `data/symbols/${t.symbol}.json`)));
  if (sg.signals.length) { await go(`#/chart/${t.symbol}`, ".sig"); await page.click(".sig"); await page.click('#sigbox [data-ask]'); ok(await page.waitForSelector("#aiChips button", { timeout: 8000 }).catch(() => null), `${name}: pytanie o sygnał nie działa`); await page.click("[data-x]"); }

  // bez tekstów bota i ze starym skrótem nic się nie pokazuje
  texts = { "brief.json": { ...DATA["brief.json"], date: "2026-01-01" } };
  await go("#/", ".today .tcard"); await page.waitForTimeout(400);
  ok(!(await page.$('[data-ai="brief"] details')), `${name}: stary skrót nadal widoczny`);
  ok(!errs.length, `${name}: ${errs.join(" | ")}`);
  await ctx.close();
}
await Promise.all([scenario("komputer", { viewport: { width: 1280, height: 900 } }), scenario("telefon", { ...devices["iPhone 13"] })]);
await browser.close(); srv.close();
if (fails.length) { console.error(`❌ ${fails.length} z ${checks}:\n- ` + fails.join("\n- ")); process.exit(1); }
console.log(`✅ Gemini w aplikacji: ${checks} sprawdzeń OK`);
