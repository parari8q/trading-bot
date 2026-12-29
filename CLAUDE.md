# Instrukcje dla Claude (cotygodniowe sesje rozwoju bota)

Właściciel zgodził się, żeby Claude samodzielnie wprowadzał zmiany w tym repozytorium
i opisywał je w `state/changelog.md` (aplikacja pokazuje dziennik zmian). Projekt działa wyłącznie **na niby** (wirtualne 1000 zł).
Te zasady obowiązują w każdej sesji.

## Jak przebiega sesja
1. Przeczytaj: `state/changelog.md`, `state/variants.json`, `reports/summary.json`,
   najnowszy plik w `reports/weekly/`, dzienniki transakcji na niby w `state/ledger/`
   (`<id>_trades.csv`, `<id>_equity.csv`) i stany portfeli w `state/portfolios/`.
2. W sesji zwykle nie ma internetu. Do analiz używaj zapisanych danych:
   `python -m bot.cli backtest --no-fetch --strategy A_reversal --years 8 --params '{"z_entry": 2.0}'`
3. Zdecyduj, czy jest coś wartego zmiany (patrz niżej). Brak zmian to też dobra decyzja –
   wtedy niczego nie commituj.
4. Każda zmiana: `python -m pytest -q` musi przechodzić.
5. Dopisz wpis do `state/changelog.md` (data, co, dlaczego, na jakich danych).
6. Commit na `main` z opisem zaczynającym się od `[claude] ` i krótkim podsumowaniem po polsku
   (1–2 krótkie zdania: co się zmieniło i dlaczego – decyzja właściciela z 28.11.2026; szczegóły tylko w changelogu).
7. Przed pushem: `git pull --rebase` (bot codziennie commituje dane i raporty).

## Co wolno
- Naprawiać błędy, poprawiać pobieranie danych, raporty i czytelność wiadomości.
- Dodawać nowe strategie albo nowe parametry – ale nowa wersja wchodzi **tylko jako pretendent**
  (`role: "challenger"`, `paper_start: "auto"`) i musi wygrać z mistrzem na transakcjach na niby
  według zasad z `config/optimizer.yaml`.
- Rozsądnie stroić `config/optimizer.yaml` (z uzasadnieniem w changelogu).
- Aktualizować skład spółek w `config/universe.yaml` (np. zmiany w WIG20).

## Czego NIE wolno
- Zmieniać `config/risk.yaml` ani `tests/test_risk_locked.py` (zasady ryzyka zmienia tylko właściciel).
- Ręcznie mianować mistrza z pominięciem procedury awansu.
- Zmieniać historii: `paper_start` istniejących wersji, starych wpisów w changelogu, plików w `data/prices`
  (poza naprawą ewidentnie błędnych danych – z opisem w changelogu).
- Edytować ani kasować `state/ledger/` i `state/portfolios/` – to zamrożony wynik testu na niby.
  Zmiany kodu działają tylko na przyszłe sesje; jeśli błąd wypaczył wyniki, opisz to w changelogu
  i ewentualnie dodaj nową wersję (pretendenta) zamiast przepisywać historię.
- Wprowadzać więcej niż jednej zmiany strategicznej na tydzień (żeby dało się ocenić jej wpływ).
- Dodawać prawdziwego handlu, kluczy brokera ani czegokolwiek, co składa zlecenia.

## Gemini w aplikacji (decyzja właściciela z 23.12.2026)
- `bot/ai.py` + workflow `ai.yml`: poranny skrót, komentarz tygodnia, recenzje strategii → `state/ai/*.json` → aplikacja.
  Gemini tylko opisuje: nie zmienia zasad, nie daje sygnałów, nie wpływa na portfele. Liczby liczy kod, a zdania
  z liczbą spoza faktów są odrzucane. Nie poluzowuj tego sprawdzania.
- `recenzent.yml`: przy zmianie strategii Gemini komentuje pull request. **Przed scaleniem przeczytaj ten komentarz**,
  każdą poważną uwagę sprawdź na danych i napisz w changelogu, co z niej wynikło. To opinia, nie wyrok: bywa błędna.
- `app/ai.js`: pytania o zagranie z przeglądarki, klucz tylko w localStorage. Klucza nigdy nie dawaj do kodu, danych ani logów.
  Test: `node tests/ai.mjs _site`.

## Powiadomienia, mapa rynku, skaner (27.12.2026)
- **Bez Telegrama** (decyzja właściciela z 27.12.2026): bot nie wysyła tam niczego, także raportów. Nie przywracaj.
- `app/notify.js`: powiadomienia w otwartej aplikacji (dźwięk, dymek, lista pod 🔔). Sygnały i wyjścia CFD, sygnały akcji,
  własne alerty cenowe. Wszystko w przeglądarce (localStorage), nic nie idzie na serwer. Każde nowe źródło sygnału
  zgłaszaj przez `NOTIFY.push`/`cfdIn`/`cfdOut`, żeby to samo zdarzenie nie zadzwoniło dwa razy.
- Finnhub pozwala na jedno połączenie na klucz: używaj `NOTIFY.socket(klucz)`, nigdy własnego `new WebSocket`.
- `app/market.js`: widoki #/rynek, #/skaner, #/alerty i panel alertu na wykresie. To podgląd, nie sygnały strategii.

## Świece 1-min w Na żywo (29.12.2026)
- Tylko podgląd: strategie, sygnały i dziennik na niby liczą na świecach 5-min. Serwer: `cfd.fetch_minutes` → `m1/<rynek>.json`
  (tylko eksport `--live`), przeglądarka: `NOTIFY.minutes(etf)` (ceny ETF-u, ciaśniejszy odsiew), łączenie: `Assist.minuteBars`.
  Test: `node tests/live.mjs _site`.

## Dodatek do przeglądarki przy XTB (28.12.2026)
- `dodatek-xtb/`: boczny panel przeglądarki z sygnałem, stopem i celem. `app.js` (`xpSend`) → `most.js` → pamięć dodatku → `panel.js`.
  Nakładka na stronie XTB (1.0.x) znikała u właściciela, dlatego od 1.1.0 dodatek nie działa na stronie XTB wcale.
- Obietnica dana właścicielowi: dodatek nie ma dostępu do strony XTB ani haseł, nic nie wysyła, nie składa zleceń i nie wypełnia pól.
  Uprawnienia tylko `storage` i `sidePanel`. Pilnuje tego `node tests/dodatek.mjs _site`; nie poluzowuj tego testu.
- Po zmianie podbij `version` w `manifest.json`: dodatek nie aktualizuje się sam, właściciel musi dostać nową paczkę.

## Podstawy (z researchu, listopad 2026)
- A: krótkoterminowe odbicie mierzone względem rynku (Blitz i in. 2013, JFM; de Groot, Huij, Zhou),
  najsilniejsze przy wysokiej zmienności (Nagel 2012, RFS); szeroki stop + limit czasu (Kaminski i Lo 2014).
  Na USA koszty przewalutowania (~1% w obie strony) prawdopodobnie zjadają przewagę – stąd domyślnie tylko GPW.
- B: bliskość 52-tyg. szczytu (George i Hwang 2004, JF), relacja średnich 21/200 (Avramov i in. 2021),
  filtr rynku przeciw krachom momentum (Daniel i Moskowitz 2016, JFE), stop kroczący.
- Model jakości sygnałów (meta-labeling, López de Prado): `bot/meta.py`, wersje z `meta_filter: true` (A4, B4).
  Walk-forward, douczany co tydzień w `state/models/` (nie edytuj ręcznie – to część decyzji na niby).
  Test 12.11.2026: A1 +0,4% → +4,6%, B1 +22,5% → +66,7% (2019–2026), bootstrap 82–84% – nierozstrzygające.
- C (eksperymentalna, `experimental: true`): powrót nad średnią 20 z filtrami trendu i rynku, tylko GPW
  (z repo day-trader-skill). Test 8 lat GPW +156% (t=3,2), USA strata, MA15 −17% – wrażliwa na parametry.
  Jej sygnały nie trafiają do raportu, dopóki właściciel nie zdecyduje inaczej na podstawie wyników na niby.
- Większa baza (B5, `include_mwig40: true`): WIG20 + mWIG40, poślizg 0,3% dla mWIG40 (`slippage_pct_segment`).
  Test 13.11.2026: B1 +25% → +168% (8 lat, t=2,92), odporny na koszty i okresy; dla A nieodporny (przy 0,5% minus).
  Przegląd projektów: Qlib (więcej cech dla modelu – brak spójnej poprawy, nie wdrożone), stonks (korekta do
  średniej 50 – słabo), gpw-reports (skaner raportów ESPI – pomysł na później, gpw.pl niedostępne z sesji).
- Test 13.11.2026: sWIG80 (poślizg 0,5%) pogarsza A, B i C względem WIG20+mWIG40 – nie wdrożone.
- Od 13.11.2026 (decyzja właściciela) symulacja zakłada **rachunek w USD** (`fx_fee_pct: 0`); przy każdym sygnale
  z USA raport przypomina o przewalutowaniu (`fx_fee_pln_account`, życzenie właściciela – nie usuwać).
  Reszta S&P 500 (`stocks_sp500`, segment SP500, poślizg 0,1%) tylko dla wersji z `include_sp500: true` – C2
  (C na WIG20+mWIG40+S&P 500, eksperymentalna). **Uwaga (14.11.2026):** testy z 13.11 z S&P 500 liczono na błędnych
  danych (445 plików z notowaniami innych spółek). Po naprawie: C2 +59% (t=1,39) vs C1 +157%, MA15 +395%, MA25 +152%
  – szum; B5 z S&P +94% vs bez S&P +246%; A z S&P +45%. Decyzja właściciela (14.11.2026): C2 zostaje.
  Kontrola danych wykrywa teraz identyczne notowania różnych spółek i błędne źródła w `_sources.json`.
- Przegląd najpopularniejszych projektów (13.11.2026, wg gwiazdek GitHub): freqtrade (57k) – zabezpieczenia
  (cooldown, StoplossGuard, MaxDrawdown) przetestowane, brak spójnej poprawy, w silniku jako wyłączone opcje
  (`cooldown_days`, `sl_guard_*`, `dd_max`); ich „lookahead-analysis” → `tests/test_lookahead.py` (każda nowa
  strategia musi go przejść). Qlib (50k), daily_stock_analysis (71k, decyzje LLM – nie da się zweryfikować
  na historii), ML4T Jansena (22k – walk-forward z odstępem już stosujemy w modelu jakości).
- Ostrożnie z wynikami historycznymi: data snooping (Park i Irwin 2007), przeuczenie (Bailey i in.).

## Pomysły na później (nie wdrażać bez zgody właściciela)
- **Raporty ESPI/EBI z gpw.pl** przy sygnałach (oficjalne komunikaty spółek, np. wezwania, zawieszenia) –
  wzór: repo pawelkn/gpw-reports. Wymaga dostępu do www.gpw.pl (z GitHub Actions powinien działać).
- **Strategia CFD (na niby):** np. trend na indeksach (WIG20, DAX, S&P 500) z możliwością shortu,
  z uczciwie liczonymi swapami i spreadami, jako pretendent. Właściciel chce wrócić do tematu,
  gdy obecne strategie zbiorą 2–3 miesiące wyników na niby (ok. luty 2027) – wtedy w podsumowaniu
  sesji zaproponuj mu to, z krótkim researchem i wynikami dotychczasowych strategii.
