#!/usr/bin/env python3
"""Controlla config/sources.json e config/rules.json prima della generazione.
Se c'e' un errore lo spiega in italiano e il workflow si ferma (il sito resta com'era)."""
import json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
errs = []
GENRES = {"media", "sviluppo", "analisi", "istituzioni", "annunci", "community"}
try:
    src = json.load(open(os.path.join(ROOT, "config", "sources.json"), encoding="utf-8"))["sources"]
except json.JSONDecodeError as e:
    sys.exit(f"ERRORE in config/sources.json riga {e.lineno}: {e.msg} (spesso e' una virgola mancante o di troppo)")
seen = set()
for i, s in enumerate(src, 1):
    where = f"fonte n.{i} ({s.get('id', '?')})"
    for k in ("id", "name", "badge", "site", "url", "genre", "lang"):
        if not s.get(k):
            errs.append(f"{where}: manca il campo '{k}'")
    if s.get("id") in seen:
        errs.append(f"{where}: id duplicato")
    seen.add(s.get("id"))
    if s.get("id") and not re.fullmatch(r"[a-z0-9_]+", s["id"]):
        errs.append(f"{where}: l'id deve avere solo lettere minuscole, numeri e _")
    if s.get("genre") and s["genre"] not in GENRES:
        errs.append(f"{where}: genre deve essere uno tra {', '.join(sorted(GENRES))}")
    if s.get("lang") not in ("en", "it"):
        errs.append(f"{where}: lang deve essere en o it")
    if s.get("url") and not s["url"].startswith("http"):
        errs.append(f"{where}: url non valido")
try:
    rules = json.load(open(os.path.join(ROOT, "config", "rules.json"), encoding="utf-8"))
    for c in rules["categories"]:
        re.compile(c["rx"])
except (json.JSONDecodeError, re.error, KeyError) as e:
    errs.append(f"config/rules.json: {e}")
if errs:
    print("\n".join("ERRORE: " + e for e in errs))
    sys.exit(1)
print(f"Configurazione ok: {len(src)} fonti")
