#!/usr/bin/env python3
"""Zgłoszenia błędów ze strony (przycisk 🐞), zapisane w Firestore: apps/trading/reports.

  python3 scripts/reports.py                 otwarte zgłoszenia (nowe i w-trakcie), najstarsze najpierw
  python3 scripts/reports.py all             wszystkie zgłoszenia
  python3 scripts/reports.py set ID STATUS "odpowiedź"
                                             STATUS: nowe, w-trakcie, naprawione, nie-blad;
                                             odpowiedź widać na stronie przy zgłoszeniu

Instrukcja obsługi: ZGLOSZENIA.md. Konfiguracja jest publiczna (ta sama co w report.js).
"""
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

PROJECT = "wyszukiwarka-mieszkan"
KEY = "AIzaSyCWPm4HBU9b2oIuamit9ocsZz8tlOM3mSs"
APP = "trading"
BASE = f"https://firestore.googleapis.com/v1/projects/{PROJECT}/databases/(default)/documents/apps/{APP}/reports"
STATUSES = ("nowe", "w-trakcie", "naprawione", "nie-blad")


def ctx():
    cert = os.environ.get("SSL_CERT_FILE") or os.path.expanduser("~/.ccr/ca-bundle.crt")
    return ssl.create_default_context(cafile=cert) if os.path.exists(cert) else ssl.create_default_context()


def call(method, url, body=None):
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(url + sep + "key=" + KEY, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, context=ctx(), timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code}: {e.read().decode()[:300]}")


def val(f):
    if "stringValue" in f:
        return f["stringValue"]
    if "integerValue" in f:
        return int(f["integerValue"])
    if "timestampValue" in f:
        return f["timestampValue"]
    if "arrayValue" in f:
        return [val(x) for x in f["arrayValue"].get("values", [])]
    return None


def all_reports():
    out, token = [], ""
    while True:
        res = call("GET", BASE + "?pageSize=300" + (f"&pageToken={token}" if token else ""))
        for d in res.get("documents", []):
            o = {k: val(v) for k, v in d.get("fields", {}).items()}
            o["id"] = d["name"].rsplit("/", 1)[1]
            out.append(o)
        token = res.get("nextPageToken")
        if not token:
            break
    return sorted(out, key=lambda r: str(r.get("createdAt", "")))


def cmd_list(which=None):
    items = all_reports()
    if which != "all":
        items = [r for r in items if r.get("status", "nowe") in ("nowe", "w-trakcie")]
    print(json.dumps(items, ensure_ascii=False, indent=1))


def cmd_set(rid, status, answer=""):
    if status not in STATUSES:
        sys.exit("STATUS musi być jednym z: " + ", ".join(STATUSES))
    data = {"status": status, "odpowiedz": answer, "sprawdzono": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    mask = "&".join("updateMask.fieldPaths=" + k for k in data)
    call("PATCH", BASE + "/" + urllib.parse.quote(rid) + "?" + mask + "&currentDocument.exists=true",
         {"fields": {k: {"stringValue": v} for k, v in data.items()}})
    print("ok", rid, status)


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] == "all":
        cmd_list(a[0] if a else None)
    elif a[0] == "set" and len(a) in (3, 4):
        cmd_set(*a[1:])
    else:
        sys.exit(__doc__)
