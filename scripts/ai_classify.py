"""Classificazione delle notizie con Gemini Flash-Lite (piano gratuito), sopra le parole chiave.

Le parole chiave restano il motore di base: questo modulo propone solo una categoria migliore,
salvata nell'archivio come "ac" e usata da build_data.classify() se valida.
Qualunque problema (chiave assente, errore, lentezza, quota) => nessuna modifica, restano le parole chiave.

Regole di consumo (piano gratuito Flash-Lite: ~15 richieste/minuto, ~500/giorno per progetto,
azzerate a mezzanotte di Los Angeles):
  - blocchi da 40 notizie, al massimo MAX_BLOCKS per giro e AI_BUDGET secondi in tutto;
  - contatore giornaliero in data/gemini_usage.json: oltre SLOW_AT chiamate si lavora una volta
    all'ora, oltre STOP_AT ci si ferma fino al giorno dopo; un 429 ferma tutto fino al giorno dopo.
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

API = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
BLOCK = 40
MAX_BLOCKS = 6        # per giro: 240 notizie; l'arretrato si smaltisce nei giri seguenti
AI_BUDGET = 120       # secondi massimi spesi su Gemini in un giro
TIMEOUT = 25          # secondi per chiamata
SLOW_AT = 350         # chiamate/giorno oltre cui si classifica una volta all'ora
STOP_AT = 450         # chiamate/giorno oltre cui ci si ferma fino a mezzanotte (Los Angeles)


def log(msg):
    print(f"  gemini: {msg}", file=sys.stderr)


def pacific_day(now):
    # mezzanotte di Los Angeles: UTC-8 (d'estate UTC-7; un'ora di scarto non cambia nulla qui)
    return (now - dt.timedelta(hours=8)).strftime("%Y-%m-%d")


class Usage:
    def __init__(self, path, now):
        self.path, self.now = path, now
        try:
            with open(path, encoding="utf-8") as f:
                u = json.load(f)
        except (OSError, ValueError):
            u = {}
        day = pacific_day(now)
        if u.get("day") != day:
            u = {"day": day, "calls": 0, "ok": 0, "fail": 0, "paused": ""}
        self.u = u

    def state(self):
        """'attiva', 'oraria', 'in pausa (...)'"""
        if self.u.get("paused"):
            return "in pausa (" + self.u["paused"] + ")"
        if self.u["calls"] >= STOP_AT:
            return "in pausa (quota giornaliera quasi esaurita)"
        if self.u["calls"] >= SLOW_AT:
            return "oraria"
        return "attiva"

    def save(self, last_state):
        self.u["state"] = last_state
        self.u["updated"] = self.now.isoformat(timespec="seconds")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.u, f, ensure_ascii=False, indent=1, sort_keys=True)


# eventi citati nelle notizie (tab Agenda): chiesti nella stessa chiamata, nessun costo in piu'
EV_KINDS = ["rilascio", "aggiornamento", "lancio", "conferenza", "scadenza", "legge", "udienza", "voto"]
EV_DATE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?$")


def generate(key, model, prompt, schema, timeout=TIMEOUT):
    """Una chiamata a Gemini con risposta JSON vincolata allo schema (usata anche da ai_translate.py)."""
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                       "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                            "responseSchema": schema}}).encode()
    req = urllib.request.Request(API.format(model), data=body, method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.load(r)
    txt = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
    return json.loads(txt)


def call(key, model, prompt, enum):
    ev = {"type": "OBJECT", "nullable": True, "properties": {
        "data": {"type": "STRING", "description": "AAAA-MM-GG, oppure AAAA-MM se il giorno non e' noto"},
        "titolo": {"type": "STRING", "description": "in italiano, massimo 80 caratteri"},
        "tipo": {"type": "STRING", "enum": EV_KINDS + ["nessuno"]}},
        "required": ["data", "titolo", "tipo"]}
    schema = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "n": {"type": "INTEGER"}, "c": {"type": "STRING", "enum": enum}, "ev": ev}, "required": ["n", "c"]}}
    return generate(key, model, prompt, schema)


def build_prompt(block, topics):
    present = []
    for tid, _ in block:
        if tid not in present:
            present.append(tid)
    parts = ["Classifica ogni notizia in UNA categoria del suo argomento. Rispondi con l'id della categoria.",
             "Inoltre, SOLO se la notizia annuncia un evento preciso non ancora avvenuto alla data della notizia",
             "(rilascio di software, aggiornamento di rete, lancio di un prodotto, conferenza, scadenza, entrata in",
             "vigore di una legge, udienza, voto o decisione attesa), compila 'ev': data assoluta calcolata dalla data",
             "della notizia (AAAA-MM se manca il giorno) e titolo breve in italiano. Ometti 'ev' per previsioni,",
             "obiettivi di prezzo, tendenze, eventi gia' avvenuti o date solo con l'anno. Non inventare date.", ""]
    for tid in present:
        T = topics[tid]
        parts.append(f"Categorie per l'argomento {tid} ({T.meta.get('name', tid)}):")
        for c in T.rules["categories"]:
            parts.append(f"- {c['id']}: {c.get('ai') or c['label']}")
        parts.append("- altro: nessuna delle precedenti")
        parts.append("")
    parts.append("Notizie (numero | argomento | data | fonte | titolo | sintesi):")
    for n, (tid, it) in enumerate(block, 1):
        T = topics[tid]
        src = T.src.get(it["s"], {}).get("name", it["s"])
        day = dt.datetime.fromtimestamp(it["d"], dt.timezone.utc).strftime("%Y-%m-%d")
        line = f"[{n}] {tid} | {day} | {src} | {it['to']}"
        if it.get("so"):
            line += " | " + it["so"][:240]
        parts.append(line)
    return "\n".join(parts)


def valid_event(ev, it):
    """Evento proposto da Gemini, se ben formato e successivo alla notizia; altrimenti None."""
    if not isinstance(ev, dict):
        return None
    d, t, k = str(ev.get("data", "")).strip(), str(ev.get("titolo", "")).strip(), ev.get("tipo")
    if not EV_DATE.match(d) or not t or k not in EV_KINDS:
        return None
    news_day = dt.datetime.fromtimestamp(it["d"], dt.timezone.utc).strftime("%Y-%m-%d")
    if d < news_day[:len(d)]:
        return None  # data precedente alla notizia: evento gia' avvenuto
    return {"d": d, "t": t[:100], "k": k}


def classify_new(topics, candidates, usage_path, now):
    """topics: {id: Topic}; candidates: [(topic_id, archive_item)] senza "ac".
    Scrive it["ac"] sulle notizie classificate. Ritorna lo stato del servizio."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return "disattivata"
    U = Usage(usage_path, now)
    state = U.state()
    if not candidates or state.startswith("in pausa") or (state == "oraria" and now.minute >= 15):
        U.save(state)
        if candidates:
            log(f"{state}: {len(candidates)} notizie restano alle parole chiave per ora")
        return state

    # le piu' recenti per prime: l'arretrato vecchio si smaltisce quando c'e' spazio
    candidates = sorted(candidates, key=lambda x: -x[1]["d"])
    blocks = [candidates[i:i + BLOCK] for i in range(0, len(candidates), BLOCK)][:MAX_BLOCKS]
    t0 = time.time()
    done = 0
    down = set()   # modelli che in questo giro hanno gia' dato errore: non si riprovano
    for block in blocks:
        if time.time() - t0 > AI_BUDGET or U.u["calls"] >= STOP_AT:
            break
        prompt = build_prompt(block, topics)
        valid = {tid: {c["id"] for c in topics[tid].rules["categories"]} | {"altro"} for tid, _ in block}
        enum = sorted(set().union(*valid.values()))
        res = None
        models = [m for m in MODELS if m not in down]
        if not models:
            break  # nessun modello risponde: il resto del giro va alle parole chiave
        for model in models:
            U.u["calls"] += 1
            try:
                res = call(key, model, prompt, enum)
                U.u["ok"] += 1
                break
            except urllib.error.HTTPError as e:
                U.u["fail"] += 1
                down.add(model)
                log(f"{model}: HTTP {e.code}")
                if e.code == 429:
                    U.u["paused"] = "quota esaurita fino a domani"
                    break
                if e.code in (400, 401, 403):
                    U.u["paused"] = f"errore {e.code}, controllare la chiave"
                    break
            except Exception as e:  # noqa: BLE001 - qualunque errore => parole chiave
                U.u["fail"] += 1
                down.add(model)
                log(f"{model}: {type(e).__name__}: {str(e)[:120]}")
        if U.u.get("paused"):
            break
        if not isinstance(res, list):
            continue
        # controllo una per una: numero esistente, categoria valida per quell'argomento
        for r in res:
            try:
                n, c = int(r.get("n")), str(r.get("c"))
            except (TypeError, ValueError, AttributeError):
                continue
            if 1 <= n <= len(block):
                tid, it = block[n - 1]
                if c in valid[tid] and "ac" not in it:
                    it["ac"] = c
                    done += 1
                    e = valid_event(r.get("ev"), it)
                    if e:
                        it["ev"] = e
        # chi non ha avuto una risposta valida resta alle parole chiave, senza ritentare all'infinito
        for tid, it in block:
            it.setdefault("ac", "")
    state = U.state()
    U.save(state)
    log(f"{done} notizie classificate in {time.time() - t0:.0f}s, chiamate oggi {U.u['calls']} ({state})")
    return state
