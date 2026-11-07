# Dziennik zmian bota

Każda zmiana strategii (automatyczna albo z cotygodniowej sesji Claude) jest tu zapisana
z datą i uzasadnieniem. Powiadomienie o niej trafia na Telegram.

- **2026-11-07** – Start projektu. Mistrzowie: A1 (odbicie względne, GPW, bez filtra rynku), B1 (wybicie 52 tyg., GPW+USA, z filtrem rynku). Pretendent: A2 (A1 + filtr rynku). Wirtualny kapitał 500 zł na portfel, ryzyko 2% na transakcję, max 3 pozycje.
- **2026-11-07** – Naprawa: indeks WIG20 pobrał się z Yahoo tylko z 1 dnia, więc bot używał indeksu zastępczego. Teraz przy zbyt krótkiej historii bot pobiera całość od nowa i wybiera źródło z najdłuższą historią (Yahoo → ETF WIG20TR → Stooq). Aktualizacja akcji GitHuba do wersji na Node 24. Dla informacji – wyniki na 8 latach historii (z kosztami): A1 +4,5% (236 transakcji, śr. R +0,01), B1 −12,3% (221 transakcji, śr. R −0,01); przewaga na razie bliska zera, decydować będą transakcje na niby.
