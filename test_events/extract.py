"""PROVA (ramo a parte, non tocca il sito): stessa chiamata della classificazione Gemini
(blocchi da 40, Flash-Lite) con in piu' la richiesta "evento con data futura?".
Legge le notizie degli ultimi 30 giorni da data/<id>/items.json e scrive test_events/result.json."""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

API = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
MODELS = ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]
BLOCK = 40
KINDS = ["rilascio", "aggiornamento", "lancio", "conferenza", "scadenza", "legge", "udienza", "voto", "altro"]

SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "n": {"type": "INTEGER"},
    "c": {"type": "STRING"},
    "ev": {"type": "OBJECT", "nullable": True, "properties": {
        "data": {"type": "STRING", "description": "AAAA-MM-GG, oppure AAAA-MM se il giorno non e' noto"},
        "titolo": {"type": "STRING", "description": "in italiano, max 80 caratteri"},
        "tipo": {"type": "STRING", "enum": KINDS}},
        "required": ["data", "titolo", "tipo"]}},
    "required": ["n", "c"]}}


def call(key, model, prompt):
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                       "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                            "responseSchema": SCHEMA}}).encode()
    req = urllib.request.Request(API.format(model), data=body, method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.load(r)
    usage = out.get("usageMetadata", {})
    txt = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
    return json.loads(txt), usage


def prompt_for(tid, name, cats, srcs, block):
    p = [f"Argomento: {name}.",
         "Per ogni notizia: 1) classificala in UNA categoria (id); 2) se la notizia annuncia o cita un EVENTO",
         "con una data successiva alla data della notizia (rilascio software, aggiornamento di rete, lancio di",
         "un prodotto, conferenza, scadenza, entrata in vigore di una legge, udienza, voto, decisione attesa),",
         "compila 'ev' con la data assoluta (calcolala dalla data della notizia; AAAA-MM se manca il giorno)",
         "e un titolo breve in italiano. Se non c'e' un evento futuro con data, ometti 'ev'. Non inventare date.",
         "", "Categorie:"]
    p += [f"- {c['id']}: {c.get('ai') or c['label']}" for c in cats] + ["- altro: nessuna delle precedenti", ""]
    p.append("Notizie (numero | data | fonte | titolo | sintesi):")
    for n, it in enumerate(block, 1):
        d = dt.datetime.fromtimestamp(it["d"], dt.timezone.utc).strftime("%Y-%m-%d")
        line = f"[{n}] {d} | {srcs.get(it['s'], it['s'])} | {it.get('to') or it.get('t', '')}"
        if it.get("so"):
            line += " | " + it["so"][:240]
        p.append(line)
    return "\n".join(p)


def main():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        sys.exit("manca GEMINI_API_KEY")
    now = time.time()
    out = {"run": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "topics": {}}
    calls = 0
    for tid in ["bitcoin", "ai"]:
        rules = json.load(open(f"config/topics/{tid}/rules.json", encoding="utf-8"))
        srcj = json.load(open(f"config/topics/{tid}/sources.json", encoding="utf-8"))
        srcs = {s["id"]: s.get("name", s["id"]) for s in srcj.get("sources", []) if isinstance(s, dict)}
        meta = {t["id"]: t for t in json.load(open("config/topics.json", encoding="utf-8")).get("topics", [])}
        name = meta.get(tid, {}).get("name", tid)
        items = [i for i in json.load(open(f"data/{tid}/items.json", encoding="utf-8")).values() if i["d"] > now - 30 * 86400]
        items.sort(key=lambda i: -i["d"])
        evs, stats = [], {"notizie": len(items), "blocchi": 0, "falliti": 0, "token_in": 0, "token_out": 0, "secondi": 0}
        for b in range(0, len(items), BLOCK):
            block = items[b:b + BLOCK]
            pr = prompt_for(tid, name, rules["categories"], srcs, block)
            res = None
            for model in MODELS:
                for attempt in range(2):
                    calls += 1
                    t0 = time.time()
                    try:
                        res, usage = call(key, model, pr)
                        stats["secondi"] += round(time.time() - t0, 1)
                        stats["token_in"] += usage.get("promptTokenCount", 0)
                        stats["token_out"] += usage.get("candidatesTokenCount", 0)
                        stats.setdefault("modelli", {}).setdefault(model, 0)
                        stats["modelli"][model] += 1
                        break
                    except urllib.error.HTTPError as e:
                        print(f"{tid} blocco {b // BLOCK}: {model} HTTP {e.code}", file=sys.stderr)
                        if e.code == 429:
                            time.sleep(30)
                        elif e.code in (400, 401, 403):
                            sys.exit(f"errore {e.code}: {e.read()[:300]}")
                        else:
                            time.sleep(5)
                    except Exception as e:  # noqa: BLE001
                        print(f"{tid} blocco {b // BLOCK}: {model} {type(e).__name__} {e}", file=sys.stderr)
                        time.sleep(5)
                if res is not None:
                    break
            stats["blocchi"] += 1
            if not isinstance(res, list):
                stats["falliti"] += 1
                continue
            for r in res:
                ev = r.get("ev") if isinstance(r, dict) else None
                try:
                    n = int(r.get("n"))
                except (TypeError, ValueError, AttributeError):
                    continue
                if ev and 1 <= n <= len(block) and ev.get("data"):
                    it = block[n - 1]
                    evs.append({"d": ev["data"], "t": ev.get("titolo", ""), "k": ev.get("tipo", "altro"),
                                "news": it.get("to") or it.get("t", ""), "u": it["u"], "nd": it["d"], "s": srcs.get(it["s"], it["s"])})
            print(f"{tid}: blocco {b // BLOCK + 1} ok, eventi finora {len(evs)}", file=sys.stderr)
            time.sleep(4.5)   # < 15 richieste/minuto
        out["topics"][tid] = {"stats": stats, "events": evs}
    out["calls"] = calls
    os.makedirs("test_events", exist_ok=True)
    with open("test_events/result.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
