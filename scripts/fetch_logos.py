#!/usr/bin/env python3
"""Scarica il logo (favicon) di ogni fonte in assets/logos/<dominio>.png.

Gira nel workflow prima di build_data.py e scarica solo i loghi che mancano,
dal servizio favicon pubblico di Google. Se un logo non si trova, lo segna in
assets/logos/missing.json e riprova dopo 7 giorni: nel frattempo il sito mostra
la sigla grigia della fonte. Per forzare un dominio diverso basta il campo
facoltativo "logo" (es. "bitcoin.org") nella riga della fonte in sources.json.
"""
import glob
import json
import os
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGOS = os.path.join(ROOT, "assets", "logos")
MISSING = os.path.join(LOGOS, "missing.json")
RETRY = 7 * 86400


def logo_domain(s):
    return (s.get("logo") or s.get("site") or "").split("/")[0].lower()


def logo_path(s):
    d = logo_domain(s)
    return os.path.join(LOGOS, d + ".png") if d else None


def main():
    os.makedirs(LOGOS, exist_ok=True)
    try:
        with open(MISSING, encoding="utf-8") as f:
            missing = json.load(f)
    except (OSError, ValueError):
        missing = {}
    domains = set()
    for p in glob.glob(os.path.join(ROOT, "config", "topics", "*", "sources.json")):
        with open(p, encoding="utf-8") as f:
            for s in json.load(f).get("sources", []):
                if logo_domain(s):
                    domains.add(logo_domain(s))
    now = int(time.time())
    for d in sorted(domains):
        path = os.path.join(LOGOS, d + ".png")
        if os.path.exists(path) or now - missing.get(d, 0) < RETRY:
            continue
        url = "https://www.google.com/s2/favicons?sz=64&domain=" + urllib.parse.quote(d)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (osservatorio)"})
            with urllib.request.urlopen(req, timeout=10) as r:
                body = r.read(200_000)
            # Google risponde 404 (con un globo generico) se il logo non esiste
            if not body.startswith(b"\x89PNG"):
                raise ValueError("non e' un PNG")
            with open(path, "wb") as f:
                f.write(body)
            missing.pop(d, None)
            print("logo scaricato:", d)
        except Exception as e:  # noqa: BLE001
            missing[d] = now
            print("logo non trovato:", d, "-", e)
    with open(MISSING, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(missing.items())), f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main()
