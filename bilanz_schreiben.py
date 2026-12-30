"""Öffnet einmal am Tag die Trefferbilanz von ReadTheCycle und hängt den Eintrag des Tages an bilanz.csv an.

Läuft bei GitHub (.github/workflows/bilanz.yml). Vorhandene Zeilen werden nie geändert.
"""
import csv
import datetime
import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGE = os.environ.get("SEITE", "https://readthecycle.streamlit.app/bilanz?embed=true")
FILE = Path(os.environ.get("DATEI", "bilanz.csv"))
WAIT = int(os.environ.get("WARTEN", "540"))  # Sekunden, bis die Seite neue Tagesdaten geladen haben darf
SPANS = (91, 182, 365, 730)
FIELDS = ["stand", "kurs", "risk", "fear_greed", "social", "liquidity", "hoch", "hoch_tag", "tief", "tief_tag"] + [f"{k}_{d}" for d in SPANS for k in ("p", "von", "bis")]
DAYS = {"stand", "hoch_tag", "tief_tag"}


def clean(text):
    """Nur bekannte Felder, nur Zahlen und Tage. Alles andere bleibt leer."""
    raw, out = json.loads(text), {}
    for name in FIELDS:
        v = raw.get(name)
        if name in DAYS:
            out[name] = datetime.date.fromisoformat(v).isoformat() if isinstance(v, str) else ""
        else:
            out[name] = v if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e9 else ""
    if not out["stand"] or not out["kurs"] or out["risk"] == "" or out["risk"] > 100:
        raise ValueError(f"Eintrag unvollständig: {text[:200]}")
    return out


def fetch(done, yesterday):
    """Der neueste Eintrag der Seite. Ist er von gestern, sofort, sonst nach der Wartezeit der beste, den es gab."""
    best, until = None, time.time() + WAIT
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get("BROWSER", "chrome"))
        page = browser.new_page(locale="de-DE")
        page.goto(PAGE, wait_until="domcontentloaded", timeout=90_000)
        fresh = time.time()
        while time.time() < until:
            for frame in page.frames:
                try:
                    wake = frame.get_by_role("button", name="get this app back up")  # nach langer Pause schläft die App
                    if wake.count():
                        wake.first.click(timeout=5000)
                        print("App geweckt")
                    box = frame.locator(".hv-eintrag")
                    if box.count():
                        best = clean(box.first.text_content(timeout=5000))
                except Exception as x:
                    print("Noch nicht lesbar:", str(x).splitlines()[0])
            if best and best["stand"] >= yesterday:
                break
            if best and best["stand"] <= done and time.time() - fresh > 150:  # Seite neu laden, falls sie von selbst nicht nachzieht
                page.reload(wait_until="domcontentloaded", timeout=90_000)
                fresh = time.time()
            page.wait_for_timeout(5000)
        browser.close()
    return best


def main():
    now = datetime.datetime.now(datetime.timezone.utc)
    yesterday = (now.date() - datetime.timedelta(days=1)).isoformat()
    rows = list(csv.DictReader(FILE.open(encoding="utf-8"))) if FILE.exists() else []
    done = max((r["stand"] for r in rows), default="")
    if done >= yesterday:
        return print("Heute schon aufgezeichnet.")
    new = fetch(done, yesterday)
    if not new:
        sys.exit("Kein Eintrag gefunden, die Seite war nicht erreichbar.")
    if new["stand"] <= done:
        return print(f"Nichts Neues, Stand {new['stand']}.")
    if not (now.date() - datetime.timedelta(days=5)).isoformat() <= new["stand"] <= now.date().isoformat():
        sys.exit(f"Stand {new['stand']} passt nicht zu heute.")
    start = not FILE.exists()
    with FILE.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["geschrieben", *FIELDS], lineterminator="\n")
        if start:
            w.writeheader()
        w.writerow({"geschrieben": now.strftime("%Y-%m-%dT%H:%M:%SZ"), **new})
    print("Aufgezeichnet:", new["stand"], "Risk-Score", new["risk"])


if __name__ == "__main__":
    main()
