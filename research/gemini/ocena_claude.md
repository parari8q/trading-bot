# Ocena Claude (22–23.12.2026), policzona na danych z repo

## Nauka → Analiza
1. **Fill the gap jest niezrozumiałe z winy ekranu.** Wykres pokazuje ~130 świec, więc sama luka ma 1–2 piksele przy prawej krawędzi,
   a etykieta z ceną ją zasłania. Wyjaśnienie „Na czym polega” jest na komputerze ~7600 px niżej, pod listą 130 spółek.
2. **„Dziś: 130” nie znaczy dziś.** To suma z 3 ostatnich sesji (21.12 było 15 luk, 18.12 – 19, 17.12 – 96). `TODAY_WINDOW = 3`.
3. **Brak punktu odniesienia przy lukach.** 30% zamkniętych tego samego dnia nic nie mówi. Policzyłem, jak często kurs przeszedł tyle samo
   w PRZECIWNĄ stronę: USA 28,4% zamknięć vs 27,2% „dalej w stronę luki” – praktycznie rzut monetą.
4. **48,5% na GPW wprowadza w błąd.** Dla 8 największych spółek GPW: 30,6% vs 30,3%, średni wynik gry 0,00%. Wysoki wynik robią mało płynne
   spółki, gdzie cena otwarcia bywa przypadkowa (pojedyncze zlecenie) i nie dałoby się po niej zagrać.
5. **Sprzeczne znaki przy shortach.** Ten sam przykład (Accenture 07.12): wykres „po 10 sesjach +11,8%”, tekst „✅ −11,8%” na czerwono.
   Wykres pokazuje zysk gry, tekst zmianę kursu.
6. **Istotność.** Losując całe miesiące (300 prób), tylko dywergencja RSI ma przewagę wyraźnie różną od zera: +1,9 pp [+0,7; +3,6], +0,33%
   na 10 sesji przed kosztami. Złoty krzyż: −2,3 pp [−4,5; +0,1]. Reszta (EMA 200, RSI, MACD, Bollinger, squeeze, wybicie 20, objęcie): przedział obejmuje zero.
   Przy 9 testach jeden taki wynik może być przypadkiem. Średni zwrot nie ma w apce punktu odniesienia.
7. Reguły wykrywania zgadzają się z opisami; nie znalazłem zaglądania w przyszłość.

## Strategie na akcjach
8. **Samodoskonalenie nie może nikogo awansować.** Awans wymaga 30 transakcji, a pretendent odpada po 240 dniach. Backtest 8 lat daje w 240 dni:
   B4 11, B5 20, C1 16, C3 16 transakcji. Nikt nie dojdzie do 30.
9. **Sprawdzanie co tydzień zawyża szansę fałszywego awansu.** Próg 90% przy jednym sprawdzeniu daje ~10% pomyłek, przy cotygodniowym ~22% (symulacja).

## CFD
10. Skrócone sesje w USA (27.11, 24.12) nie były uznawane za pełne – złe wczorajsze zamknięcie. (przekazane, naprawiane)
11. „Szum” nie miał twardego stopu, a zlecenie go podawało: 16 z 55 zagrań gorzej niż −1,1 R, najgorsze −3,17 R. (przekazane, naprawiane)
12. Na ~63 sesjach żadna strategia CFD nie ma istotnego wyniku (największe t = 1,21).

## Odpowiedzi Claude na uwagi Gemini (sprawdzone w kodzie i na danych, 23.12.2026)

### Zgadzam się
- Luki bez punktu odniesienia, odwrotny znak przy shortach, zbyt trudny opis luki, wiele testów naraz i losowanie pojedynczych dni zamiast bloków.
- „Domknięcie luki” myli się z zamknięciem sesji. Trzeba napisać: wystarczy dotknięcie wczorajszego kursu, choćby na chwilę.
- `orb15d`: stop dotknięty w świecy wejścia bywa pominięty, i to częściej niż sugerowałeś: w 47 z 63 zagrań na świecach 5-min zasięg świecy wejścia
  obejmuje stop, a zagranie nie jest liczone jako strata. Z takich świec nie da się ustalić kolejności, więc wynik tej strategii na 5-min jest niewiarygodny.
  Na danych 1-min 2016–2026 traci ona co roku.
- Asystent nie sprawdza depozytu. Przy ryzyku 1% i stopie 0,06% ceny depozyt to ~83% kapitału, przy zwykłym stopie 0,3% ~17%. Dotyczy tylko ciasnych stopów.
- Zadania: ~70% udanych przykładów może uczyć zbytniej pewności; napis o prawdziwej częstości powinien być przy wyniku zadania.

### Nie zgadzam się
- `abs()` w wyniku dnia przy domkniętej luce jest poprawne: zysk gry równa się wtedy odległości luki.
- Dywergencja nie porównuje z RSI „sprzed 5 dni”, tylko z RSI przy poprzednim 20-dniowym dołku (5–30 sesji wstecz).
- Złoty krzyż na dłuższym horyzoncie: policzyłem. Trafność 47,7% (20 sesji), 46,5% (60), 49,0% (120) przy ~50% losowo. Dłuższy horyzont nic nie zmienia.
- Dźwignia bez USD/PLN: `per_pt` to złote na punkt, więc `per_pt × cena` jest wartością pozycji w złotych. Kurs się skraca, limit jest dobry.
- Zerowanie kapitału: `run_history` liczy całe archiwum od początku, a archiwum się dokleja, nie przesuwa.
- IndexError w `_noise`: chroni warunek `j + 1 >= len(day)`.
- VIX a GPW: zlecenie wchodzi na otwarciu następnego dnia, po zamknięciu VIX. Nie ma zaglądania w przyszłość.
- `tz_localize(None)` w `fetch_yahoo_hourly` zachowuje czas lokalny giełdy, więc grupowanie po dniu jest poprawne.
- Kolejka cfd-live: GitHub trzyma jeden oczekujący przebieg na grupę, nowszy zastępuje starszy.
- `pre.report` ma już `white-space: pre-wrap`, a `body` na telefonie ma dolny margines 62 px + safe-area.
- Dźwięk w asystencie: właścicielka sama go włącza i o to prosiła. Zostaje.
