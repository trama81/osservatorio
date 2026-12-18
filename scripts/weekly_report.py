#!/usr/bin/env python3
"""Report settimanale per argomento, scritto da un modello Gemini (piano gratuito).

Per ogni argomento legge le notizie tenute degli ultimi 7 giorni da data/<id>/data.js,
chiede al modello una sintesi in italiano e la aggiunge a data/<id>/reports.js,
che il sito mostra nella scheda "Report settimanale".

Resta gratuito: usa una chiave di Google AI Studio su un progetto SENZA fatturazione.
Senza fatturazione Google non puo' addebitare nulla: a quota finita risponde 429 e
lo script si ferma senza scrivere niente.

Variabili d'ambiente:
  GEMINI_API_KEY   chiave (secret del repo). Se manca, lo script salta e termina senza errori.
  GEMINI_MODELS    modelli da provare in ordine, separati da virgola.
  REPORT_TOPICS    argomenti da fare (default: tutti).
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
DEFAULT_MODELS = "gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite"
MAX_ITEMS = 150      # notizie passate al modello (le piu' rilevanti)
KEEP_REPORTS = 26    # circa sei mesi di archivio
WEEK = 7 * 86400


class QuotaError(Exception):
    pass


def read_js(path, var):
    """Legge il JSON da un file 'window.X["id"] = {...};'."""
    with open(path, encoding="utf-8") as f:
        s = f.read()
    i = s.index(var)
    return json.loads(s[s.index("= ", i) + 2:].strip().rstrip(";"))


def pick_items(data, end_ts):
    """Notizie tenute (non scartate) della settimana, le piu' rilevanti prima."""
    items = [i for i in data["items"] if not i.get("sc") and end_ts - WEEK <= i["d"] <= end_ts]
    items.sort(key=lambda i: (-(i.get("sco") or 0), -i["d"]))
    return items[:MAX_ITEMS], len(items)


def build_prompt(topic, data, items, start, end):
    cats = {c["id"]: c["label"] for c in data["categories"]}
    srcs = {s["id"]: s["name"] for s in data["sources"]}
    lines = []
    for n, it in enumerate(items, 1):
        title = it.get("to") or it["t"]
        extra = " | sintesi: " + it["sum"][:300] if it.get("sum") else ""
        flag = " | DA NON PERDERE" if it.get("hot") else ""
        day = dt.datetime.fromtimestamp(it["d"], dt.timezone.utc).strftime("%d/%m")
        lines.append(f"[{n}] {day} | {srcs.get(it['s'], it['s'])} | {cats.get(it['c'], it['c'])}{flag} | {title}{extra}")
    cat_list = ", ".join(f"{k} ({v})" for k, v in cats.items())
    return f"""Sei il redattore dell'Osservatorio {topic['name']}, un sito di notizie in italiano.
Scrivi il report della settimana dal {start:%d/%m/%Y} al {end:%d/%m/%Y} usando SOLO le notizie elencate sotto.

Regole:
- Italiano chiaro e asciutto, tono giornalistico neutro. Niente opinioni tue, niente consigli di investimento.
- Non inventare fatti, cifre o nomi che non compaiono nelle notizie. Se un titolo e' vago, resta vago.
- Raggruppa per tema, non per fonte. Accorpa le notizie sullo stesso fatto.
- Dai piu' spazio alle notizie segnate DA NON PERDERE e a quelle riprese da piu' fonti.
- Dopo ogni affermazione cita le notizie con il loro numero tra parentesi quadre, es. [3] o [3][12].
- title: un titolo di massimo 14 parole che dica il fatto principale della settimana.
- brief: da 3 a 4 frasi brevi con le cose da sapere.
- sections: da 3 a 6 sezioni; per ciascuna cat (uno di questi id: {cat_list}), h (titolo breve) e p (3-5 frasi con le citazioni).
- watch: da 2 a 4 cose da seguire la settimana prossima, solo se deducibili dalle notizie.

Notizie (numero | giorno | fonte | categoria | titolo):
""" + "\n".join(lines)


SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "brief": {"type": "ARRAY", "items": {"type": "STRING"}},
        "sections": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "cat": {"type": "STRING"}, "h": {"type": "STRING"}, "p": {"type": "STRING"}},
            "required": ["cat", "h", "p"]}},
        "watch": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["title", "brief", "sections", "watch"],
}


def call_gemini(key, model, prompt):
    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json", "responseSchema": SCHEMA},
    }).encode()
    req = urllib.request.Request(API.format(model), data=body, method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=150) as r:
                out = json.load(r)
            text = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
            return json.loads(text)
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            if e.code == 429:
                # quota del piano gratuito esaurita (o troppe richieste): riprova poco, poi rinuncia
                if attempt < 2:
                    time.sleep(30 * (attempt + 1))
                    continue
                raise QuotaError(f"{model}: quota gratuita esaurita (429). {msg}")
            if e.code in (500, 503) and attempt < 2:
                time.sleep(20 * (attempt + 1))
                continue
            raise RuntimeError(f"{model}: HTTP {e.code}. {msg}")
        except (TimeoutError, urllib.error.URLError, OSError) as e:
            # rete lenta o modello sovraccarico: un altro tentativo, poi si passa al modello successivo
            if attempt < 1:
                time.sleep(15)
                continue
            raise RuntimeError(f"{model}: nessuna risposta ({e})")
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            if attempt < 2:
                continue
            raise RuntimeError(f"{model}: risposta non valida ({e})")
    raise RuntimeError(f"{model}: nessuna risposta")


REF = re.compile(r"\[(\d+)\]")


def finalize(raw, items, data):
    """Rinumera le citazioni in ordine di comparsa e costruisce l'elenco delle fonti."""
    srcs = {s["id"]: s["name"] for s in data["sources"]}
    cats = {c["id"] for c in data["categories"]}
    order = {}

    def fix(text):
        def sub(m):
            n = int(m.group(1))
            if not 1 <= n <= len(items):
                return ""
            if n not in order:
                order[n] = len(order) + 1
            return f"[{order[n]}]"
        text = re.sub(r"<[^>]{0,40}>|\*\*", "", str(text))   # niente HTML o markdown dal modello
        return re.sub(r"\s+", " ", REF.sub(sub, text)).strip()

    rep = {
        "title": str(raw.get("title", "")).strip()[:200],
        "brief": [fix(b) for b in raw.get("brief", [])][:5],
        "sections": [], "watch": [],
    }
    for s in raw.get("sections", [])[:8]:
        cat = s.get("cat") if s.get("cat") in cats else "altro"
        rep["sections"].append({"cat": cat, "h": str(s.get("h", "")).strip()[:120], "p": fix(s.get("p", ""))})
    rep["watch"] = [fix(w) for w in raw.get("watch", [])][:5]
    rep["sources"] = [None] * len(order)
    for n, k in order.items():
        it = items[n - 1]
        rep["sources"][k - 1] = {"s": srcs.get(it["s"], it["s"]), "t": it.get("to") or it["t"], "u": it["u"], "id": it["id"]}
    if not rep["title"] or len(rep["sections"]) < 2:
        raise RuntimeError("report troppo povero, non salvato")
    return rep


def save(topic_id, report):
    path = os.path.join(ROOT, "data", topic_id, "reports.js")
    reports = []
    if os.path.exists(path):
        try:
            reports = read_js(path, "OBS_REPORTS_BY[").get("reports", [])
        except (ValueError, json.JSONDecodeError):
            reports = []
    reports = [r for r in reports if r.get("end") != report["end"]]
    reports.insert(0, report)
    reports.sort(key=lambda r: r["end"], reverse=True)
    payload = json.dumps({"topic": topic_id, "reports": reports[:KEEP_REPORTS]}, ensure_ascii=False, separators=(",", ":"))
    with open(path, "w", encoding="utf-8") as f:
        f.write("// Generato da scripts/weekly_report.py - non modificare a mano.\n"
                "window.OBS_REPORTS_BY = window.OBS_REPORTS_BY || {};\n"
                f"window.OBS_REPORTS_BY[{json.dumps(topic_id)}] = {payload};\n")


def main():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        print("::notice::GEMINI_API_KEY non impostata: report settimanale saltato.")
        return 0
    models = [m.strip() for m in (os.environ.get("GEMINI_MODELS") or DEFAULT_MODELS).split(",") if m.strip()]
    topics = read_js(os.path.join(ROOT, "data", "topics.js"), "OBS_TOPICS")["topics"]
    only = {t.strip() for t in os.environ.get("REPORT_TOPICS", "").split(",") if t.strip()}
    now = dt.datetime.now(dt.timezone.utc)
    end_ts = int(now.timestamp())
    start = now - dt.timedelta(days=7)
    failed = 0
    for topic in topics:
        if only and topic["id"] not in only:
            continue
        data = read_js(os.path.join(ROOT, "data", topic["id"], "data.js"), "OBS_DATA_BY[")
        items, total = pick_items(data, end_ts)
        if len(items) < 5:
            print(f"{topic['id']}: solo {len(items)} notizie, salto")
            continue
        prompt = build_prompt(topic, data, items, start, now)
        report, errors = None, []
        for model in models:
            try:
                raw = call_gemini(key, model, prompt)
                report = finalize(raw, items, data)
                break
            except (QuotaError, RuntimeError) as e:
                errors.append(str(e))
                print(f"::warning::{topic['id']}: {e}")
        if not report:
            failed += 1
            print(f"::error::{topic['id']}: report non generato ({'; '.join(errors)[:500]})")
            continue
        report.update({"start": start.strftime("%Y-%m-%d"), "end": now.strftime("%Y-%m-%d"),
                       "generatedAt": now.isoformat(timespec="seconds"), "model": model, "n": total})
        save(topic["id"], report)
        print(f"{topic['id']}: report salvato ({model}, {total} notizie, {len(report['sources'])} fonti citate)")
        time.sleep(15)  # Flash gratuito: massimo 5 richieste al minuto
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
