"""Teksty Gemini: pilnowanie liczb i źródeł, kalendarz, kiedy co się uruchamia. Bez sieci."""
import json
from datetime import date, datetime, timezone

import pytest

from bot import ai


def test_numbers_must_come_from_facts():
    facts = json.dumps({"srednio_r": -0.24, "zagran": 184, "poziom": 25731.5}) + " inflacja 2,7%"
    assert ai.numbers_ok("Średnio −0,24 R w 184 zagraniach, inflacja 2,7%.", facts)
    assert ai.numbers_ok("Średnio −0,2 R, poziom 25 732.", facts)            # zaokrąglenie
    assert not ai.numbers_ok("Średnio 0,34 R.", facts)
    assert not ai.numbers_ok("Trafione 61%.", facts)
    assert ai.numbers_ok("Bez liczb, tylko US100 i 2 rynki.", facts)


def test_brief_drops_points_without_source_or_with_made_up_numbers():
    news = [{"id": "N1"}]
    ans = {"najwazniejsze": "Dane o inflacji.", "punkty": [
        {"rynki": ["US100"], "tekst": "Inflacja o 14:30.", "zrodla": ["K", "N9"]},
        {"rynki": ["US30"], "tekst": "Zmyślone.", "zrodla": ["N7"]},
        {"rynki": ["US30"], "tekst": "Spadek o 4,4%.", "zrodla": ["N1"]}]}
    out = ai.clean_brief(ans, "14:30", news, True, False)
    assert [p["src"] for p in out["points"]] == [["K"]] and out["dropped"] == 2


def test_calendar_uses_polish_time_and_filters():
    raw = [{"title": "Core CPI m/m", "country": "USD", "date": "2026-12-23T08:30:00-05:00", "impact": "High", "forecast": "0.3%", "previous": ""},
           {"title": "X", "country": "USD", "date": "2026-12-23T08:30:00-05:00", "impact": "Low"},
           {"title": "Y", "country": "JPY", "date": "2026-12-23T08:30:00-05:00", "impact": "High"},
           {"title": "Zły wpis", "country": "USD", "impact": "High"},
           {"title": "Jutro", "country": "USD", "date": "2026-12-23T20:00:00-05:00", "impact": "High"}]
    out = ai.calendar_today(raw, date(2026, 12, 23))
    assert [(e["time"], e["name"], e["previous"]) for e in out] == [("14:30", "Inflacja bazowa CPI", None)]


def test_weekly_numbers_checked_against_the_same_strategy():
    facts = [{"id": "orb5", "typ": "CFD", "nazwa": "ORB 5", "zagran": 60, "srednio_r": 0.4},
             {"id": "gap", "typ": "CFD", "nazwa": "Luka", "zagran": 9, "srednio_r": -0.7}]
    ans = {"podsumowanie": "Spokojny tydzień.", "na_co_patrzec": "Wynik 9,9 R.", "obserwacje": [
        {"strategia": "orb5", "tytul": "Plus", "tekst": "Średnio 0,4 R."},
        {"strategia": "orb5", "tytul": "Pomyłka", "tekst": "Średnio −0,7 R."},
        {"strategia": "nie_ma", "tytul": "x", "tekst": "x"},
        {"strategia": "gap", "tytul": "Mało danych", "tekst": "Tylko 9 zagrań."}]}
    out = ai.clean_weekly(ans, facts)
    assert [(i["id"], i["enough"]) for i in out["items"]] == [("orb5", True), ("gap", False)]
    assert out["watch"] == "" and out["dropped"] == 2


def test_journal_facts_and_review_inputs_build_from_repo_data():
    facts = ai.journal_facts(datetime(2026, 12, 22, 12, tzinfo=timezone.utc))
    assert {"orb5", "noise"} <= {f["id"] for f in facts}
    assert "{" not in facts[0]["zasada"]
    subj = ai.review_subjects()
    assert {"orb5", "A_reversal"} <= {s["id"] for s in subj}
    json.dumps(ai._review_input(subj[-1]), default=str)
    assert all(" do " in w["okres"] for w in ai._review_input(subj[0])["wyniki"].values())


def test_run_does_only_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "OUT", tmp_path)
    calls = []
    ai._save("brief.json", {"generated_utc": "2026-12-23T00:05:00Z"})         # zrobiony w nocy: rano powstaje nowy
    monkeypatch.setattr(ai, "make_brief", lambda now: calls.append("brief") or {"generated_utc": ai._stamp(now)})
    monkeypatch.setattr(ai, "make_weekly", lambda now: calls.append("weekly") or {"week": ai.week_key(now), "items": []})
    monkeypatch.setattr(ai, "review_subjects", lambda: [{"id": f"s{i}", "hash": "h"} for i in range(4)])
    monkeypatch.setattr(ai, "make_review", lambda s, now: calls.append(s["id"]) or {"hash": s["hash"]})
    wed = datetime(2026, 12, 23, 6, 30, tzinfo=timezone.utc)
    ai.run(wed)
    assert calls == ["brief", "weekly", "s0", "s1", "s2"]
    calls.clear(); ai.run(wed)
    assert calls == ["s3"]
    calls.clear(); ai.run(wed)
    assert calls == []
    ai.run(datetime(2026, 12, 26, 8, tzinfo=timezone.utc))                    # sobota: nowy tydzień, bez skrótu
    assert calls == ["weekly"]


def test_one_failure_does_not_block_the_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "OUT", tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ai, "make_brief", lambda now: {"date": f"{now.astimezone(ai.PL).date()}"})
    res = ai.run(datetime(2026, 12, 23, 6, 30, tzinfo=timezone.utc))
    assert "brief" in res["done"] and "brak GEMINI_API_KEY" in res["errors"]["weekly"]
    with pytest.raises(ai.GeminiError):
        ai.gemini("a", "b")


def test_event_names():
    assert ai.event_name("Final GDP q/q") == "PKB" and ai.event_name("Final GDP Price Index q/q").startswith("Deflator")
    assert ai.event_name("Coś nowego") == "Coś nowego"


def test_busy_model_is_tried_last_next_time(monkeypatch):
    import requests
    asked = []

    class Resp:
        def __init__(self, code):
            self.status_code, self.text = code, "{}"

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

    def post(url, **kw):
        assert "klucz" not in url
        asked.append(url.split("/")[-1].split(":")[0])
        return Resp(429 if asked[-1] == ai.MODELS[0] else 200)
    monkeypatch.setenv("GEMINI_API_KEY", "klucz")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    monkeypatch.setattr(ai, "_BUSY", set())
    assert ai.gemini("s", "u") == "ok" and ai.gemini("s", "u") == "ok"
    assert asked == [ai.MODELS[0]] * 2 + [ai.MODELS[1]] * 2


def test_no_excursion_facts_when_stop_is_smaller_than_one_bar():
    import pandas as pd
    base = {"date": "2026-12-18", "r": -1.0, "reason": "stop", "mfe": 1.5}
    tight, wide = pd.DataFrame([{**base, "mae": 5.0}] * 3), pd.DataFrame([{**base, "mae": 1.1}] * 3)
    assert "srednio_najdalej_na_plus_r" not in ai._facts_for(tight, "2026-12-15")
    assert ai._facts_for(wide, "2026-12-15")["w_tym_wczesniej_co_najmniej_1R_na_plusie"] == 3


def test_quota_info_names_the_limit():
    body = json.dumps({"error": {"details": [{"violations": [{"quotaId": "RequestsPerDay-FreeTier", "quotaValue": "20"}]}, {"retryDelay": "9s"}]}})
    assert ai.quota_info(body) == "RequestsPerDay-FreeTier=20 ponów za 9s"
    assert ai.quota_info("{}") == "" and ai.quota_info("błąd") == ""
