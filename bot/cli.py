"""Punkt wejścia.

  python -m bot.cli daily      # pobierz dane, przelicz portfele na niby, wyślij sygnały
  python -m bot.cli weekly     # samodoskonalenie + raport tygodniowy
  python -m bot.cli backtest --strategy A_reversal --years 8
  python -m bot.cli notify "tekst"   # wyślij dowolną wiadomość na Telegram

Opcje: --no-fetch (użyj zapisanych danych), --no-send (nie wysyłaj na Telegram).
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date

import pandas as pd

from . import data, optimizer, portfolio, report, telegram
from . import variants as V
from .engine import Simulator
from .metrics import summary
from .strategies import STRATEGIES


def _prepare(fetch: bool):
    if fetch:
        data.update_all()
    md = data.load_market_data(now=pd.Timestamp.now(tz="UTC"))
    if not md.prices:
        sys.exit("Brak danych – uruchom bez --no-fetch na maszynie z internetem.")
    reg = V.load()
    changed = False
    for v in reg["variants"]:
        if v.get("paper_start") == "auto":
            v["paper_start"] = md.last_date.strftime("%Y-%m-%d")
            changed = True
    if changed:
        V.save(reg)
    return md, reg


def cmd_daily(args):
    md, reg = _prepare(not args.no_fetch)
    now = pd.Timestamp.now(tz="UTC")
    risk, costs = data.load_config("risk.yaml"), data.load_config("costs.yaml")
    before = {v["id"]: (portfolio.load_state(v["id"]) or {}).get("last_date") for v in V.active(reg)}
    results = {v["id"]: portfolio.advance(md, v, risk, costs) for v in V.active(reg)}
    nothing_new = all(before[i] is not None and str(results[i].last_date.date()) == before[i] for i in before)
    already_sent = (report.REPORTS / "daily" / f"{md.last_date:%Y-%m-%d}.md").exists()
    from . import news

    from . import scenarios

    champs = [c for c in V.signal_champions(reg) if c["strategy"] in ("A_reversal", "B_breakout")]
    busy = {s.symbol for c in champs for s in results[c["id"]].pending_entries} | \
           {p.symbol for c in champs for p in results[c["id"]].positions}
    try:
        scen = scenarios.near_misses(md, champs, costs, exclude=busy,
                                     max_price_gpw=risk["start_capital_pln"] * risk["max_position_pct"])
        scenarios.log_forecasts(scen, md.last_date)
        extra = scenarios.format_lines(scen)
    except Exception as e:  # noqa: BLE001 – dodatek informacyjny nie może zablokować raportu
        logging.exception("Prawie sygnały: %s", e)
        extra = []
    online = not args.no_fetch
    from . import meta

    def quality(strategy, symbol):
        champ = V.champion(reg, strategy)
        try:
            return meta.score_signal(md, strategy, V.full_params(champ), costs, symbol)
        except Exception:  # noqa: BLE001
            return None

    msg = report.daily_message(md, reg, results, risk, extra_lines=extra, quality_fn=quality,
                               news_fn=news.headlines if online else None,
                               earnings_fn=news.earnings_warning if online else None,
                               data_issues=data.health(md), now=now if online else None)
    report.write_daily(md, reg, results, risk, msg)
    notes = V.pop_notifications()
    if notes:
        msg += "\n\n🔧 Zmiany w bocie:\n" + "\n".join(f"• {n}" for n in notes)
    print(msg)
    if nothing_new and (already_sent or md.lagging) and not args.force_send:
        # Przy brakującej sesji któregoś rynku (np. GPW publikowana przez Yahoo z opóźnieniem)
        # raport bez żadnej nowej sesji w portfelach tylko powtórzyłby wczorajsze sygnały.
        print("Brak nowych sesji w portfelach od ostatniego raportu – nie wysyłam.")
        return
    if not args.no_send:
        telegram.send(msg)
        from . import fillcheck

        fillcheck.log_report(md, now)  # godzina raportu – do sprawdzania, czy wejścia na niby były osiągalne


def cmd_weekly(args):
    md, reg = _prepare(not args.no_fetch)
    risk, costs = data.load_config("risk.yaml"), data.load_config("costs.yaml")
    from . import meta

    model_lines = []
    for strategy in ("A_reversal", "B_breakout"):  # douczenie modeli jakości sygnałów
        champ = V.champion(reg, strategy)
        if champ is None:
            continue
        try:
            m = meta.retrain(md, strategy, V.full_params(champ), costs)
            if m:
                model_lines.append(f"Model jakości {strategy[0]}: douczony na {m['n_train']} sygnałach "
                                   f"(zyskownych {m['win_rate_train']:.0%}).")
        except Exception as e:  # noqa: BLE001
            logging.exception("Douczanie modelu %s: %s", strategy, e)
    for v in V.active(reg):
        portfolio.advance(md, v, risk, costs)  # najpierw dopisz ostatnie sesje do dzienników
    reg, changes = optimizer.weekly(md, reg, today=date.today().isoformat())
    V.save(reg)
    for v in V.active(reg):
        if v.get("paper_start") == "auto":
            v["paper_start"] = md.last_date.strftime("%Y-%m-%d")
    V.save(reg)
    paper = {v["id"]: portfolio.advance(md, v, risk, costs) for v in V.active(reg)}
    hist = {}
    for v in V.active(reg):
        _, s, _ = optimizer.evaluate_history(md, v["strategy"], V.full_params(v), 5, risk, costs)
        hist[v["id"]] = s
    from . import scenarios

    champs = [c for c in V.signal_champions(reg) if c["strategy"] in ("A_reversal", "B_breakout")]
    try:
        calib = scenarios.calibration(md, champs, costs)
    except Exception as e:  # noqa: BLE001
        logging.exception("Kalibracja: %s", e)
        calib = []
    fill_lines = []
    if not args.no_fetch:
        from . import fillcheck

        try:
            fill_lines = fillcheck.check(md, reg, costs)
        except Exception as e:  # noqa: BLE001 – pomiar informacyjny nie może zablokować raportu
            logging.exception("Sprawdzenie osiągalności wejść: %s", e)
    text = report.weekly_report(md, reg, paper, hist, changes, risk,
                                extra_lines=model_lines + calib + ([""] + fill_lines if fill_lines else []))
    V.pop_notifications()  # zmiany są już w raporcie tygodniowym
    print(text)
    if not args.no_send:
        telegram.send(text)


def cmd_backtest(args):
    md = data.load_market_data() if args.no_fetch else data.load_market_data(data.update_all())
    risk, costs = data.load_config("risk.yaml"), data.load_config("costs.yaml")
    s = STRATEGIES[args.strategy]
    params = s.params(json.loads(args.params) if args.params else None)
    start = md.last_date - pd.DateOffset(years=args.years)
    res = Simulator(md, s, params, risk, costs).run(start=start)
    print(json.dumps(params, ensure_ascii=False))
    print(json.dumps(summary(res.trades, res.equity, risk["start_capital_pln"]), indent=2))


def cmd_notify(args):
    telegram.send(args.text)


def cmd_export(args):
    from . import export
    print(json.dumps(export.export(args.out, live=args.live)))


def cmd_indices(args):
    from . import indices
    print(json.dumps({k: len(v) for k, v in indices.update().items()}))


def cmd_earnings(args):
    from . import earnings
    if args.proba:       # sam podgląd odpowiedzi Yahoo (np. dla GPW), bez zapisu
        for s in args.proba.split(","):
            try:
                print(s, earnings.fetch_one(s, date.today()))
            except Exception as e:  # noqa: BLE001
                print(s, type(e).__name__)
        return
    print(json.dumps(earnings.update()))


def cmd_fundamentals(args):
    from . import fundamentals
    if args.proba:       # sam podgląd, bez zapisu
        for s in args.proba.split(","):
            try:
                print(s, fundamentals.fetch_one(s))
            except Exception as e:  # noqa: BLE001
                print(s, type(e).__name__)
        return
    print(json.dumps(fundamentals.update()))


def cmd_cfd_archive(args):
    from . import cfd
    print(json.dumps(cfd.archive_all()))


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(prog="bot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("daily", "weekly"):
        p = sub.add_parser(name)
        p.add_argument("--no-fetch", action="store_true")
        p.add_argument("--no-send", action="store_true")
        p.add_argument("--force-send", action="store_true", help="wyślij nawet bez nowych sesji")
    p = sub.add_parser("backtest")
    p.add_argument("--strategy", default="A_reversal", choices=list(STRATEGIES))
    p.add_argument("--years", type=int, default=8)
    p.add_argument("--params", help='JSON, np. \'{"z_entry": 2.0}\'')
    p.add_argument("--no-fetch", action="store_true")
    p = sub.add_parser("notify")
    p.add_argument("text")
    p = sub.add_parser("export", help="pliki JSON dla aplikacji (app/)")
    p.add_argument("--out", default="_site/data")
    p.add_argument("--live", action="store_true", help="dociągnij świece 5-min z trwającej sesji (Yahoo)")
    sub.add_parser("indices", help="notowania indeksów do wykresów (data/indices)")
    p = sub.add_parser("earnings", help="terminy raportów kwartalnych spółek (state/earnings.json)")
    p.add_argument("--proba", help="tylko pokaż terminy dla podanych symboli, np. PKN.WA,AAPL")
    p = sub.add_parser("fundamentals", help="C/Z, dywidenda i wartość spółek (state/fundamentals.json)")
    p.add_argument("--proba", help="tylko pokaż dane dla podanych symboli, np. PKN.WA,AAPL")
    sub.add_parser("cfd-archive", help="laboratorium CFD: dopisz świece 5-min i zakończone sesje do dziennika na niby")
    args = ap.parse_args(argv)
    {"daily": cmd_daily, "weekly": cmd_weekly, "backtest": cmd_backtest, "notify": cmd_notify, "export": cmd_export,
     "cfd-archive": cmd_cfd_archive, "indices": cmd_indices, "earnings": cmd_earnings,
     "fundamentals": cmd_fundamentals}[args.cmd](args)


if __name__ == "__main__":
    main()
