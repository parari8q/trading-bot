# Sygnały CFD przy XTB: instalacja

Działa w Chrome i Edge na komputerze.

1. Rozpakuj paczkę do stałego folderu, np. `Dokumenty\dodatek-xtb`. Nie kasuj go później.
2. Wejdź na `chrome://extensions` (w Edge: `edge://extensions`), usuń starą wersję i włącz „Tryb dewelopera”.
3. Kliknij „Załaduj rozpakowane” i wskaż folder, w którym leży `manifest.json`.
4. Kliknij ikonę układanki obok paska adresu i przypnij „Sygnały CFD przy XTB”.
5. Odśwież kartę aplikacji.

## Na co dzień
- Kliknij ikonę dodatku. Z boku okna otworzy się panel, który zostaje przy przełączaniu kart, także na XTB.
- Aplikacja musi być otwarta w tej samej przeglądarce, z włączonym Asystentem albo na „Na żywo”.
- Panel pokazuje strategie zaznaczone w ustawieniach Asystenta.
- Kliknięcie ceny ją kopiuje. Zlecenie wpisujesz i zatwierdzasz samodzielnie.

## Czego dodatek nie robi
Nie ma dostępu do strony XTB, haseł ani konta, nic nie wysyła do internetu i nie składa zleceń.
Pilnuje tego test `tests/dodatek.mjs`. Dane bierze tylko z karty aplikacji.
