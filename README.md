# Trading bot – sygnały swingowe GPW + USA (na niby)

Bot po zamknięciu sesji (pon–pt wieczorem, z zapasowym uruchomieniem rano) analizuje WIG20 i kilkanaście dużych spółek z USA, prowadzi **wirtualne
portfele po 1000 zł** i pokazuje w aplikacji plan na najbliższą sesję: co kupić (limit, stop loss,
kwota), co sprzedać i jak radzą sobie poszczególne wersje strategii. Niczego nie kupuje naprawdę.

Co tydzień sam się poprawia: testuje nowe wersje strategii (pretendentów) obok obecnych (mistrzów)
i podmienia mistrza dopiero wtedy, gdy pretendent wyraźnie wygrywa na transakcjach na niby.

## Aplikacja (od 15.12.2026)
Wyniki, sygnały i wykresy są w aplikacji: **https://parari8q.github.io/trading-bot/** (działa na komputerze i telefonie;
na telefonie „Dodaj do ekranu głównego”). Aplikacja jest statyczna – po każdym przebiegu bota workflow
„Aplikacja (GitHub Pages)” eksportuje dane (`python -m bot.cli export`) i publikuje folder `app/`.

- **Pulpit:** sygnały na następną sesję z wyjaśnieniem „dlaczego”, otwarte pozycje na niby, ranking wersji.
- **Wykresy:** świece (3 lata), EMA 200, średnia 20, Bollinger, RSI, MACD, wolumen; znaczniki sygnałów A/B/C,
  wejścia i wyjścia na niby, stop loss otwartych pozycji; narzędzia do rysowania (linie, poziomy, kanał, Fibonacci).
- **Strategie:** krzywa kapitału, transakcje, parametry i pochodzenie każdej wersji.
- **Historia:** dziennik zmian, raporty dzienne i tygodniowe (zaimportowane od 06.11.2026).

Lokalnie: `python -m bot.cli export --out app/data && python -m http.server -d app` → http://localhost:8000

## Strategie

| | A – odbicie | B – wybicie |
|---|---|---|
| Idea | silna spółka (nad średnią 200) spadła w kilka dni **mocniej niż jej indeks** | cena wybija ponad szczyt z 52 tygodni przy większym obrocie |
| Rynek | domyślnie GPW (na USA przewalutowanie zjada przewagę) | GPW + USA |
| Wyjście | odbicie (zamknięcie nad średnią 5-dniową) albo max 10 dni | stop kroczący 3×ATR albo max 20 dni |
| Stop | szeroki, 3×ATR | początkowy 2,5×ATR, potem kroczący |
| Filtr rynku | testowany (wersja A2) | włączony (indeks nad średnią 200) |

**C – powrót nad średnią 20 (eksperymentalna, 🧪):** kurs wraca nad średnią 20-dniową, spółka nad średnią 200, rynek nad średnią 200; tylko GPW; stop kroczący, max 20 sesji. Pomysł ze skanera repo `Jakeschincariol/day-trader-skill`, w teście 8 lat na GPW +156% (t=3,2), ale wrażliwa na długość średniej i traci na USA – dlatego gra tylko na niby, a jej sygnałów nie ma w raporcie.

Gdy sygnałów jest więcej niż wolnych miejsc, wygrywają spółki z najwyższą relacją średnich 21/200.

## Zasady ryzyka (zablokowane, `config/risk.yaml`)
- 1000 zł wirtualnego kapitału na każdy portfel,
- max 2% kapitału (20 zł) straty na transakcję – wielkość pozycji wynika z odległości do stopu,
- max 3 pozycje naraz, pojedyncza pozycja max 50% kapitału.

## Jak symulacja odwzorowuje rzeczywistość
- **Wejście jak w wiadomości:** zlecenie z limitem = zamknięcie z dnia sygnału, ważne jedną sesję. Realizacja po otwarciu, jeśli niższe; w trakcie sesji tylko, gdy cena zejdzie min. 0,3% poniżej limitu (samo dotknięcie nie gwarantuje realizacji); inaczej zlecenie wygasa.
- **Wyjście:** sygnał/limit czasu – po cenie otwarcia; stop loss – po cenie stopu, a przy luce w dół po cenie otwarcia (zakładamy, że SL jest ustawiony w XTB).
- **GPW tylko całe akcje**, USA – ułamki dozwolone.
- **Koszty:** prowizja 0% (XTB), poślizg/spread 0,15% (GPW) / 0,05% (USA), przewalutowanie: od 13.11.2026 symulacja zakłada rachunek w USD w XTB (dolary wymieniane raz w eWallecie, bez opłaty przy transakcji); przy każdym sygnale z USA wiadomość przypomina, ile kosztowałaby wymiana z rachunku w zł (0,5% w każdą stronę). Poślizg 0,1% dla reszty spółek S&P 500.
- **Podatek:** raport tygodniowy pokazuje też wynik po 19% podatku (ostrożnie – bez rozliczania strat z lat poprzednich).
- **Dane:** usuwane są „sztuczne” sesje w dni wolne GPW (Yahoo), indeks WIG20 (ETF od 2019) jest wcześniej uzupełniany indeksem liczonym ze spółek.
- **Tylko zamknięte sesje:** świeca z bieżącego dnia jest odrzucana, dopóki sesja się nie skończy (Yahoo w trakcie sesji podaje niepełne dane).
- **Kursy zamrożone są pomijane:** spółka, której zmienność spadła do ułamka normalnej (np. trwa wezwanie po stałej cenie – Żabka 2026), nie dostaje sygnałów.
- **Kalendarz GPW:** daty w wiadomościach uwzględniają święta (np. 11.11).
- **Plan wyjścia przy każdym sygnale:** gdzie ustawić SL, kiedy sprzedać (odbicie powyżej średniej / stop kroczący) i najpóźniejszy termin.
- **Kontrola danych przed każdym raportem:** spółki bez świeżych notowań (np. zawieszony obrót) są pomijane i wypisane w raporcie, podejrzane ruchy >25% są oznaczane do sprawdzenia.
- **Zamrożony test na niby:** każda wersja ma swój stan portfela (`state/portfolios/`) i dziennik transakcji (`state/ledger/`), do którego codziennie dopisywane są tylko nowe sesje. Późniejsze zmiany kodu czy korekty danych nie przepisują już wykonanych transakcji, a awans pretendenta opiera się wyłącznie na tych zapisach.
- **Prawie sygnały:** raport pokazuje do 3 spółek najbliższych spełnienia warunków (czego brakuje), szansę na sygnał w 5 sesji i wynik podobnych sygnałów z 12 lat historii (w tym samym rynku i stanie VIX). Każda prognoza trafia do `state/forecasts.csv`, a raport tygodniowy porównuje zapowiadane szanse z tym, co się wydarzyło (kalibracja). Tylko informacyjnie – nie trafiają do portfeli.
- **Przy sygnałach kupna:** ostrzeżenie o zbliżających się wynikach kwartalnych (USA, 10 dni) i najnowsze nagłówki o spółce.

## Większa baza spółek (pretendent B5)
Wersje z `include_mwig40: true` widzą oprócz WIG20 także ok. 37 spółek z mWIG40 (z wyższym poślizgiem 0,3%
na szersze spready). Pomysł z przeglądu podobnych projektów (listopad 2026): więcej spółek = więcej okazji.
Test 8 lat: B1 +25% → B5 +168% (t=2,92), na plus we wszystkich okresach i przy poślizgu 0,5%. Dla strategii A
efekt nie był odporny na koszty, więc A zostaje na WIG20. Uwaga: efekt przetrwania (dzisiejszy skład indeksu)
jest dla średnich spółek silniejszy, więc wynik historyczny jest raczej zawyżony – rozstrzygnie gra na niby.

## Model jakości sygnałów (pretendenci A4 i B4)
Prosty model (regresja logistyczna, 7–8 cech: siła trendu, odległość od średniej 200, stan rynku,
zmienność, VIX, wynik z 20 dni, głębokość spadku / wybicia) ocenia każdy sygnał na podstawie
zakończonych sygnałów z przeszłości. Wersje A4 i B4 biorą tylko sygnały z lepszej połowy.
Model uczy się wyłącznie na przeszłości (walk-forward, 45 dni odstępu) i jest douczany co tydzień.
Przy sygnałach mistrzów raport pokazuje ocenę modelu („🧠 Model jakości”). Test walk-forward
2019–2026: A1 +0,4% → +4,6%, B1 +22,5% → +66,7% – obiecujące, ale do potwierdzenia na niby.

## Samodoskonalenie
- **Co tydzień (sobota, automatycznie):** optymalizator rozstrzyga pretendentów (awans po min. 30
  transakcjach na niby i ≥90% prawdopodobieństwa przewagi, albo emerytura) i generuje nowego
  pretendenta: mistrz z 1–2 zmienionymi parametrami w dozwolonych zakresach, który na historii
  wygrał z mistrzem w min. 3 z 4 ostatnich lat. Szczegóły: `config/optimizer.yaml`, `bot/optimizer.py`.
- **Co tydzień (sesja Claude):** przegląd raportów, poprawki kodu, nowe pomysły – zawsze jako pretendenci.
  Zasady sesji: `CLAUDE.md`. Każda zmiana trafia do `state/changelog.md`.

## Pliki
- `bot/` – kod (dane, wskaźniki, strategie, symulator, optymalizator, raporty),
- `config/` – spółki, ryzyko, koszty, ustawienia optymalizatora,
- `state/variants.json` – wersje strategii (mistrzowie, pretendenci, emerytowani),
- `state/changelog.md` – dziennik zmian,
- `state/portfolios/`, `state/ledger/` – zamrożone portfele i transakcje na niby,
- `reports/` – raport dzienny (`latest.md`), tygodniowe, `summary.json`,
- `data/prices/` – zapisane notowania (Yahoo Finance, zapasowo Stooq).

## Uruchamianie ręczne
Na GitHubie: zakładka **Actions** → „Codzienne sygnały” albo „Samodoskonalenie” → **Run workflow**.

Lokalnie:
```
pip install -r requirements.txt
python -m bot.cli daily --no-send          # sygnały, przebieg próbny
python -m bot.cli weekly --no-send         # optymalizacja
python -m bot.cli backtest --strategy B_breakout --years 8
python -m pytest -q
```
Bot niczego nie wysyła (od 27.12.2026). Powiadomienia o sygnałach i alertach cenowych pokazuje otwarta aplikacja (`app/notify.js`).

## Podstawy z badań
- Blitz, Huij, Lansdorp, Verbeek (2013), *Short-term residual reversal*, Journal of Financial Markets.
- de Groot, Huij, Zhou, *Another look at trading costs and short-term reversal profits*.
- Nagel (2012), *Evaporating Liquidity*, Review of Financial Studies.
- George, Hwang (2004), *The 52-Week High and Momentum Investing*, Journal of Finance.
- Avramov, Kaplanski, Subrahmanyam (2021), *Moving average distance as a predictor of equity returns*, Review of Financial Economics.
- Daniel, Moskowitz (2016), *Momentum Crashes*, Journal of Financial Economics.
- Kaminski, Lo (2014), *When do stop-loss rules stop losses?*, Journal of Financial Markets.
- Park, Irwin (2007), *What do we know about the profitability of technical analysis?*, Journal of Economic Surveys.
- Bailey, Borwein, López de Prado, Zhu, *The Probability of Backtest Overfitting*.

## Ograniczenia
- **Efekt przetrwania (survivorship bias):** historia liczona jest na dzisiejszym składzie spółek, bez tych,
  które wypadły z WIG20/S&P 500 albo zbankrutowały. Wyniki historyczne są przez to raczej zawyżone –
  wiarygodny sprawdzian to transakcje na niby od dnia startu.
- Dywidendy są w cenach skorygowanych liczone w całości (w rzeczywistości pomniejsza je podatek).
- To sygnały z reguł, nie porada inwestycyjna. Nawet dobrze udokumentowane efekty dają przewagę
  rzędu ułamków procenta na transakcję – wnioski dopiero po kilku miesiącach.
- Brak filtra terminów publikacji wyników (darmowe dane dla GPW są niedostępne) – pomysł na później.
- Skład WIG20 w `config/universe.yaml` trzeba co jakiś czas aktualizować.
- Ceny skorygowane o dywidendy (Yahoo); limit w sygnale = ostatnie zamknięcie.
