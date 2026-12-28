# Sygnały CFD przy XTB: instalacja

Działa w Chrome i Edge na komputerze.

1. Rozpakuj paczkę do stałego folderu, np. `Dokumenty\dodatek-xtb`. Nie kasuj go później.
2. Wejdź na `chrome://extensions` (w Edge: `edge://extensions`) i włącz „Tryb dewelopera”.
3. Kliknij „Załaduj rozpakowane” i wskaż ten folder.
4. Odśwież kartę aplikacji i kartę XTB (`https://xstation5.xtb.com`).

## Próba
W aplikacji otwórz Asystenta i kliknij „Tryb próbny”. Na stronie XTB w panelu pojawi się stara sesja z napisem „tryb próbny”.

## Na co dzień
- Aplikacja musi być otwarta w drugiej karcie tej samej przeglądarki, z włączonym Asystentem albo na „Na żywo”.
- Panel pokazuje strategie zaznaczone w ustawieniach Asystenta.
- Kliknięcie ceny ją kopiuje. Zlecenie wpisujesz i zatwierdzasz samodzielnie.
- Panel można przeciągnąć za nagłówek i zwinąć.

## Czego dodatek nie robi
Nie czyta strony XTB, haseł ani konta, nic nie wysyła do internetu i nie składa zleceń.
Pilnuje tego test `tests/dodatek.mjs`. Dane bierze tylko z karty aplikacji.
