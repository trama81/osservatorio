#!/usr/bin/env python3
"""Controlla config/topics.json e, per ogni argomento, config/topics/<id>/sources.json e rules.json.
Se c'e' un errore lo spiega in italiano e il workflow si ferma (il sito resta com'era)."""
import json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
errs = []


def load(rel):
    path = os.path.join(ROOT, rel)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        errs.append(f"{rel}: file mancante")
    except json.JSONDecodeError as e:
        errs.append(f"{rel} riga {e.lineno}: {e.msg} (spesso e' una virgola mancante o di troppo)")
    return None


def regex(where, p):
    try:
        re.compile(p)
    except (re.error, TypeError) as e:
        errs.append(f"{where}: espressione non valida ({e})")


cfg = load("config/topics.json")
topics = (cfg or {}).get("topics", [])
if cfg is not None and not topics:
    errs.append("config/topics.json: nessun argomento")
tids = set()
summary = []
for t in topics:
    tid = t.get("id", "?")
    if not re.fullmatch(r"[a-z0-9_-]+", tid):
        errs.append(f"config/topics.json: id '{tid}' non valido (solo minuscole, numeri, - e _)")
    if tid in tids:
        errs.append(f"config/topics.json: argomento '{tid}' duplicato")
    tids.add(tid)
    if not t.get("name"):
        errs.append(f"config/topics.json: argomento '{tid}' senza name")
    base = f"config/topics/{tid}"
    rules = load(f"{base}/rules.json")
    srcf = load(f"{base}/sources.json")
    genres = set()
    cats = set()
    if rules:
        try:
            genres = {g["id"] for g in rules["genres"]}
            for c in rules["categories"]:
                cats.add(c["id"])
                regex(f"{base}/rules.json categoria {c['id']}", c["rx"])
            for k in ("topic_rx", "broad_rx", "offtopic_rx"):
                if rules.get(k):
                    regex(f"{base}/rules.json {k}", rules[k])
            for d in rules.get("discard", []):
                regex(f"{base}/rules.json discard", d["rx"])
            for h in rules["hot"]["terms"]:
                regex(f"{base}/rules.json hot", h["rx"])
            for p in rules.get("presets", []):
                for c in p.get("f", {}).get("c", []):
                    if c not in cats:
                        errs.append(f"{base}/rules.json: la vista '{p.get('label')}' usa la categoria inesistente '{c}'")
        except (KeyError, TypeError) as e:
            errs.append(f"{base}/rules.json: manca la chiave {e}")
    if srcf and rules:
        sids = {s.get("id") for s in srcf.get("sources", [])}
        for d in rules.get("discard", []):
            for x in d.get("src", []):
                if x not in sids:
                    errs.append(f"{base}/rules.json: uno scarto usa la fonte inesistente '{x}'")
    if srcf:
        seen = set()
        src = srcf.get("sources", [])
        for i, s in enumerate(src, 1):
            where = f"{base}/sources.json fonte n.{i} ({s.get('id', '?')})"
            for k in ("id", "name", "badge", "site", "url", "genre", "lang"):
                if not s.get(k):
                    errs.append(f"{where}: manca il campo '{k}'")
            if s.get("id") in seen:
                errs.append(f"{where}: id duplicato")
            seen.add(s.get("id"))
            if s.get("id") and not re.fullmatch(r"[a-z0-9_]+", s["id"]):
                errs.append(f"{where}: l'id deve avere solo lettere minuscole, numeri e _")
            if genres and s.get("genre") and s["genre"] not in genres:
                errs.append(f"{where}: genre deve essere uno tra {', '.join(sorted(genres))}")
            if s.get("category") and cats and s["category"] not in cats:
                errs.append(f"{where}: category deve essere uno tra {', '.join(sorted(cats))}")
            if s.get("lang") not in ("en", "it"):
                errs.append(f"{where}: lang deve essere en o it")
            if s.get("url") and not s["url"].startswith("http"):
                errs.append(f"{where}: url non valido")
        summary.append(f"{tid} {len(src)} fonti")
if errs:
    print("\n".join("ERRORE: " + e for e in errs))
    sys.exit(1)
print("Configurazione ok: " + ", ".join(summary))
