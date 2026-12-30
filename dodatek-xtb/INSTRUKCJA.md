# Sygnały CFD przy XTB: instalacja

Działa w Chrome i Edge na komputerze.

1. Rozpakuj paczkę do stałego folderu, np. `Dokumenty\dodatek-xtb`. Nie kasuj go później.
2. Wejdź na `chrome://extensions` (w Edge: `edge://extensions`), usuń starą wersję i włącz „Tryb dewelopera”.
3. Kliknij „Załaduj rozpakowane” i wskaż folder, w którym leży `manifest.json`.
4. Kliknij ikonę układanki obok paska adresu i przypnij „Sygnały CFD przy XTB”.
5. Odśwież kartę aplikacji.

## Aktualizacja bez utraty zapisanej pozycji
Podmień pliki w tym samym folderze i kliknij ⟳ przy dodatku na `chrome://extensions`. Usunięcie dodatku kasuje pozycję zapisaną w panelu (wpis w dzienniku zostaje).

## Na co dzień
- Kliknij ikonę dodatku. Z boku okna otworzy się panel, który zostaje przy przełączaniu kart, także na XTB.
- Panel dzwoni przy nowym sygnale i przy zamknięciu pozycji, także gdy na wierzchu jest XTB. Pasek u góry włącza i wyłącza dźwięk. Jeśli jest pomarańczowy, kliknij go raz.
- Aplikacja musi być otwarta w tej samej przeglądarce, z włączonym Asystentem albo na „Na żywo”.
- Panel pokazuje strategie zaznaczone w ustawieniach Asystenta.
- „Może być za chwilę” mówi, ilu punktów brakuje do sygnału i o której zapadnie decyzja.
- „Za późno, odpuść” znaczy, że cena uciekła o ponad ćwierć ryzyka albo minęło 15 minut.
- „✕ Usuń” chowa sygnał z listy, na przykład gdy jest już za późno, i wycisza go. „Przywróć” pod listą cofa usunięcie. Zlecenia w XTB to nie zmienia.
- Po złożeniu zlecenia w XTB kliknij „Wszedłem” i popraw ceny. Wpis trafi do dziennika w aplikacji.
- Karta pozycji pokazuje, ile trwa, ile strategia zwykle trzyma i do której najpóźniej. Gdy strategia wyjdzie, zobaczysz „ZAMKNIJ TERAZ”, a panel będzie dzwonił co minutę (do 10 razy), aż klikniesz „Wyszedłem”.
- Panel nie widzi konta w XTB: nie wie, czy pozycja jest naprawdę otwarta ani czy zadziałał stop.
- Kliknięcie ceny ją kopiuje. Zlecenie wpisujesz i zatwierdzasz samodzielnie.

## Czego dodatek nie robi
Nie ma dostępu do strony XTB, haseł ani konta, nic nie wysyła do internetu i nie składa zleceń.
Pilnuje tego test `tests/dodatek.mjs`. Dane bierze tylko z karty aplikacji.
