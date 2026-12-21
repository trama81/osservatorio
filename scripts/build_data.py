#!/usr/bin/env python3
"""Genera i dati dell'Osservatorio, un file per ogni argomento.

Argomenti: config/topics.json; per ognuno config/topics/<id>/sources.json e rules.json.
Passi: scarica i feed di tutti gli argomenti -> per argomento: normalizza -> filtra rumore e fuori
tema -> classifica categoria/genere -> raggruppa le vicende -> punteggio, "da non perdere" e
breaking -> quote per fonte -> traduce in italiano i testi inglesi (una sola passata per tutti) ->
scrive data/<id>/data.js (ultimi 7 giorni), data/<id>/data-old.js (giorni precedenti), l'archivio data/<id>/items.json e il riepilogo data/topics.js.

Solo libreria standard; la traduzione usa ctranslate2/sentencepiece se presenti.
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import email.utils
import hashlib
import html
import json
import math
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 osservatorio"
NOW = dt.datetime.now(dt.timezone.utc)
CONFIG = os.path.join(ROOT, "config")
DATA = os.path.join(ROOT, "data")
RECENT_DAYS = 7  # notizie in data.js (apertura del sito); le altre in data-old.js


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


RX = lambda p: re.compile(p, re.I)  # noqa: E731
NEVER = re.compile(r"(?!x)x")


class Topic:
    """Configurazione di un argomento (fonti + regole), indipendente dagli altri."""

    def __init__(self, meta):
        self.meta = meta
        self.id = meta["id"]
        base = os.path.join(CONFIG, "topics", self.id)
        self.sources = load_json(os.path.join(base, "sources.json"))["sources"]
        self.src = {s["id"]: s for s in self.sources}
        R = self.rules = load_json(os.path.join(base, "rules.json"))
        opt = lambda k: RX(R[k]) if R.get(k) else NEVER  # noqa: E731
        self.topic_rx = opt("topic_rx")
        self.broad_rx = opt("broad_rx")
        self.offtopic_rx = opt("offtopic_rx")
        self.offtopic_label = R.get("offtopic_label", "Fuori tema")
        self.discard = [(RX(d["rx"]), d["why"], set(d.get("src", []))) for d in R.get("discard", [])]
        self.cats = [(c["id"], RX(c["rx"])) for c in R["categories"]]
        self.cat_prio = {c: i for i, c in enumerate(R.get("category_priority", []))}
        self.genre_cat = R.get("genre_default_category", {})
        self.genre_ovr = [(g["from"], RX(g["rx"]), g["to"]) for g in R.get("genre_overrides", [])]
        self.hot = R["hot"]
        self.hot_terms = [(RX(h["rx"]), h["w"]) for h in self.hot["terms"]]
        self.stop = set(R.get("stopwords", "").split())
        self.dir = os.path.join(DATA, self.id)
        self.archive_path = os.path.join(self.dir, "items.json")
        self.status_path = os.path.join(self.dir, "status.json")


def load_topics(only=None):
    cfg = load_json(os.path.join(CONFIG, "topics.json"))
    out = []
    for m in cfg["topics"]:
        if m.get("off") or (only and m["id"] not in only):
            continue
        out.append(Topic(m))
    return out


# --------------------------------------------------------------------------- fetch
def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


GNEWS_LOCK = threading.Lock()


def fetch_source(src):
    errors = []
    for url in [src["url"]] + ([src["fallback"]] if src.get("fallback") else []):
        try:
            if "news.google.com" in url:
                # Google News limita le richieste ravvicinate: una alla volta, con una pausa breve;
                # se risponde 429 (troppe richieste) riprova una volta dopo un'attesa piu' lunga
                with GNEWS_LOCK:
                    try:
                        data = fetch(url)
                    except urllib.error.HTTPError as e:
                        if e.code != 429:
                            raise
                        time.sleep(6)
                        data = fetch(url)
                    time.sleep(1)
            else:
                data = fetch(url, src.get("timeout", 25))
            items = parse_feed(src, data, gnews="news.google.com" in url)
            if items or url == (src.get("fallback") or src["url"]):
                return items, None if items else "feed vuoto"
            errors.append("feed vuoto")
        except Exception as e:  # noqa
            errors.append(f"{e.__class__.__name__}: {str(e)[:120]}")
    return [], "; ".join(errors)


# --------------------------------------------------------------------------- parse
def local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def child(el, *names):
    for c in el:
        if local(c.tag) in names:
            return c
    return None


def text_of(el):
    if el is None:
        return ""
    return "".join(el.itertext()).strip()


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = email.utils.parsedate_to_datetime(s)
        if d:
            return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except Exception:
        pass
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except Exception:
        pass
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)  # es. INPS: "18/12/2026"
    if m:
        try:
            return dt.datetime(int(m[3]), int(m[2]), int(m[1]), 12, tzinfo=dt.timezone.utc)
        except ValueError:
            pass
    return None


TAG_RX = re.compile(r"<[^>]+>")
DASHES = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u00a0": " "})


def clean_text(s, limit=340):
    if not s:
        return ""
    s = html.unescape(s)
    s = re.sub(r"(?is)<(script|style|pre|code)[^>]*>.*?</\1>", " ", s)
    s = TAG_RX.sub(" ", s)
    s = html.unescape(s)
    s = re.sub(r"submitted by\s+/u/\S+.*$", "", s, flags=re.I | re.S)
    s = re.sub(r"\[(link|comments)\]", "", s)
    s = re.sub(r"The post .{0,200} appeared first on .*$", "", s, flags=re.I | re.S)
    s = re.sub(r"Read more\.?$|Continue reading.*$|Leggi (di più|tutto).*$", "", s, flags=re.I)
    s = re.sub(r"#{1,6}\s*", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    m = re.search(r"^(.{120,}[.!?])\s", cut)
    return (m.group(1) if m else cut.rsplit(" ", 1)[0] + "…")


def parse_feed(src, data, gnews=False):
    data = data.lstrip()
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        # feed troncato o con caratteri sporchi: prova a chiuderlo e ripulirlo
        txt = data.decode("utf-8", "replace")
        txt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", txt)
        last = max(txt.rfind("</item>"), txt.rfind("</entry>"))
        if last < 0:
            raise
        close = "</item>" if txt.rfind("</item>") == last else "</entry>"
        txt = txt[: last + len(close)] + ("</channel></rss>" if close == "</item>" else "</feed>")
        root = ET.fromstring(txt.encode("utf-8"))
    out = []
    nodes = [e for e in root.iter() if local(e.tag) in ("item", "entry")]
    for e in nodes:
        title = text_of(child(e, "title"))
        link_el = child(e, "link")
        link = ""
        if link_el is not None:
            link = link_el.get("href") or text_of(link_el)
            for c in e:
                if local(c.tag) == "link" and c.get("rel", "alternate") == "alternate" and c.get("href"):
                    link = c.get("href")
                    break
        if not link:
            link = text_of(child(e, "guid", "id"))
        date = parse_date(text_of(child(e, "pubdate", "published", "updated", "date", "issued")))
        desc_el = child(e, "description", "summary", "content", "encoded")
        desc = desc_el.text if desc_el is not None and desc_el.text else text_of(desc_el)
        if not desc:
            for c in e:
                if local(c.tag) in ("content", "encoded") and (c.text or len(c)):
                    desc = c.text or text_of(c)
                    break
        title = html.unescape(TAG_RX.sub("", title)).strip()
        title = title.translate(DASHES)
        # mailing list: "Re: [bitcoindev] Titolo" -> "Titolo" (le risposte diventano duplicati del thread)
        title = re.sub(r"^(\s*(re|r|fwd?|aw|sv)\s*:\s*)+", "", title, flags=re.I)
        title = re.sub(r"\[(bitcoindev|bitcoin-dev|lightning-dev)\]\s*", "", title, flags=re.I).strip()
        title = re.sub(r"^(\s*(re|r|fwd?|aw|sv)\s*:\s*)+", "", title, flags=re.I)
        if gnews or src.get("gnews"):
            title = re.sub(r"\s+[-–|]\s+[^-–|]{2,60}$", "", title)
            desc = ""  # il sommario di Google News e' solo il titolo
            if re.match(r"^\s*[-–|]", title):
                continue  # titolo vuoto: resta solo il nome del sito
        if src.get("release"):
            title = f"{src['name'].replace(' (release)', '')}: {title}" if not title.lower().startswith(src["name"].split()[0].lower()) else title
        if not title or not link.startswith("http"):
            continue
        out.append({"title": title, "url": link.strip(), "date": date, "desc": clean_text(desc)})
    return out


# --------------------------------------------------------------------------- classify
def classify(T, it):
    src = T.src[it["s"]]
    if src.get("category"):
        return src["category"]
    ac = it.get("ac")
    if ac and (ac == "altro" or any(cid == ac for cid, _ in T.cats)):
        return ac  # categoria proposta da Gemini (scripts/ai_classify.py), se ancora valida
    title, desc = it["to"], it.get("so", "")
    w = T.rules["title_weight"]
    best, best_score = "altro", 0
    for cid, rx in T.cats:
        sc = w * len(set(m.group(0).lower() for m in rx.finditer(title))) + \
            len(set(m.group(0).lower() for m in rx.finditer(desc)))
        if sc > best_score or (sc == best_score and sc > 0 and T.cat_prio.get(cid, 99) < T.cat_prio.get(best, 99)):
            best, best_score = cid, sc
    if best == "altro" and src["genre"] in T.genre_cat:
        return T.genre_cat[src["genre"]]
    return best


def genre_for(T, it):
    g = T.src[it["s"]]["genre"]
    for frm, rx, to in T.genre_ovr:
        if g == frm and rx.search(it["to"]):
            return to
    return g


def discard_reason(T, it):
    src = T.src[it["s"]]
    text = it["to"] + " " + it.get("so", "")
    if src.get("relevance") in ("broad", "crypto"):
        if not T.broad_rx.search(text):
            return "drop"
    elif src.get("filter") and not T.topic_rx.search(text):
        if not (T.offtopic_rx.search(text) or T.broad_rx.search(text)):
            return "drop"
        return "Fuori tema" if T.offtopic_rx is NEVER else T.offtopic_label + " o fuori tema"
    if T.offtopic_rx.search(it["to"]) and not T.topic_rx.search(it["to"]):
        return T.offtopic_label
    for rx, why, only in T.discard:
        if (not only or it["s"] in only) and rx.search(it["to"]):
            return why
    return None


# --------------------------------------------------------------------------- stories
# parole che non dicono di quale fatto si parla: mesi, giorni, verbi e formule da titolo
GENERIC = set("""january february march april may june july august september october november december jan feb mar apr
jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday sunday
gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre
introducing introduces introduce announcing announces announced launches launch launched releases release released
available using use uses used here's here your you our we they their his her get gets make makes made all one two three
time years year months month proposal draft bip update updates updated roundup newsletter show does did do has have had
only still again next big best while when where which both every most much other others some any state open control
novità ultime ultima nuova nuovo nuove nuovi quanto quando dal dalla dai dalle solo anno anni mese giorni accordo
firmato""".split())


def title_words(T, title, lang):
    """Parole significative del titolo, nell'ordine; "" dove c'era una parola da ignorare (interrompe le coppie).
    "Mistral 5" produce anche "mistral~5": la versione distingue un prodotto dall'altro."""
    out = []
    for w in re.findall(r"[\w$][\w$.,'’-]*", title.lower().replace(",000", "k")):
        w = re.sub(r"['’]s$", "", w.strip(".,-'’"))
        if re.fullmatch(r"v?\$?\d[\d.,]*[kmb]?", w):
            if out and out[-1] and "~" not in out[-1] and re.fullmatch(r"v?\d{1,2}(\.\d+)*", w):
                out.append(out[-1] + "~" + w)
            else:
                out.append("" if re.fullmatch(r"\d{1,2}|(19|20)\d\d", w) else w)
            continue
        if len(w) < 3 or w in T.stop or w in GENERIC:
            out.append("")
            continue
        # singolare/plurale e desinenze: basta una radice approssimativa
        if lang == "it":
            w = w.rstrip("aeioàèéìòù") if len(w) > 4 else w
        elif len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w[:8])
    return out


def title_vectors(T, items):
    """{id: {parola: peso}}: piu' una parola e' rara nell'archivio, piu' pesa. Due parole che compaiono quasi
    sempre insieme ("Hugging Face", "Wall Street") sono un solo nome e non contano come due indizi."""
    seqs = {it["id"]: title_words(T, it["to"], it["lang"]) for it in items}
    df, pairs = {}, {}
    for s in seqs.values():
        for w in set(s) - {""}:
            df[w] = df.get(w, 0) + 1
        for p in {(a, b) for a, b in zip(s, s[1:]) if a and b and "~" not in b}:
            pairs[p] = pairs.get(p, 0) + 1
    weight = lambda n: math.log((len(seqs) + 1) / n)  # noqa: E731
    out = {}
    for iid, s in seqs.items():
        v, k = {}, 0
        while k < len(s):
            p = tuple(s[k:k + 2])
            if s[k] and pairs.get(p, 0) >= 3 and pairs[p] >= 0.5 * min(df[p[0]], df[p[1]]):
                v[" ".join(p)] = 1.5 * weight(pairs[p])
                k += 2
                continue
            if s[k]:
                v[s[k]] = weight(df[s[k]])
            k += 1
        out[iid] = v
    return out


def build_stories(T, items):
    cfg = T.rules["stories"]
    pool = sorted((it for it in items if not it["sc"]), key=lambda x: x["d"])
    vec = title_vectors(T, items)
    norm = {i: math.sqrt(sum(x * x for x in v.values())) for i, v in vec.items()}
    min_shared = cfg["min_shared"] * math.log(len(items) + 1)
    gap = cfg["max_gap_hours"] * 3600

    # somiglianza (0-1) tra le coppie vicine nel tempo che hanno in comune abbastanza parole rare
    sim = {}
    for i, a in enumerate(pool):
        for b in pool[i + 1:]:
            if b["d"] - a["d"] > gap:
                break
            va, vb = vec[a["id"]], vec[b["id"]]
            shared = va.keys() & vb.keys()
            if shared and sum(va[w] for w in shared) >= min_shared:
                sim[(a["id"], b["id"])] = sum(va[w] * vb[w] for w in shared) / (norm[a["id"]] * norm[b["id"]])

    # unisce ogni volta i due gruppi piu' simili in media, finche' la media resta sopra la soglia:
    # cosi' una notizia "ponte" non incolla due fatti diversi
    clusters = {it["id"]: [it] for it in pool}
    link = dict(sim)  # (gruppo, gruppo) -> somma delle somiglianze
    while link:
        (a, b), best = max(((k, v / (len(clusters[k[0]]) * len(clusters[k[1]]))) for k, v in link.items()),
                           key=lambda x: x[1])
        if best < cfg["similarity"]:
            break
        clusters[a] += clusters.pop(b)
        merged = {}
        for (x, y), v in link.items():
            x, y = (a if x == b else x), (a if y == b else y)
            if x != y:
                k = (x, y) if (y, x) not in merged else (y, x)
                merged[k] = merged.get(k, 0) + v
        link = merged
    groups = clusters
    stories = []
    for members in groups.values():
        srcs = {m["s"] for m in members}
        if len(members) < cfg["min_items"] or len(srcs) < cfg["min_sources"]:
            continue
        members.sort(key=lambda m: (-m["score_base"], 0 if T.src[m["s"]].get("primary") else 1, m["d"]))
        members = members[: cfg["max_items"]]
        sid = "v" + hashlib.sha1(members[0]["id"].encode()).hexdigest()[:8]
        for k, m in enumerate(members):
            m["st"] = sid
            m["sp"] = k == 0
            m["cov"] = len({x["s"] for x in members})
        stories.append({"id": sid, "main": members[0]["id"], "items": [m["id"] for m in sorted(members, key=lambda m: -m["d"])],
                        "sources": len(srcs), "d": max(m["d"] for m in members)})
    return stories


# --------------------------------------------------------------------------- score
def base_score(T, it):
    s = 0
    title = it["to"]
    for rx, w in T.hot_terms:
        if rx.search(title):
            s += w
    if T.src[it["s"]].get("primary"):
        s += T.hot["primary_source_bonus"]
    s += T.src[it["s"]].get("boost", 0)
    s += T.hot["category_bonus"].get(it["c"], 0)
    return s


def final_score(T, it):
    cov = it.get("cov", 1) if it.get("sp") else 1  # la copertura premia solo la principale della vicenda
    return it["score_base"] + min(T.hot["max_coverage_bonus"], T.hot["per_extra_source"] * max(0, cov - 1))


# --------------------------------------------------------------------------- build
def fetch_all(topics):
    """Scarica in parallelo le fonti di tutti gli argomenti. Ritorna {(topic, fonte): (items, err)}."""
    out = {}
    with cf.ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(fetch_source, s): (T, s) for T in topics for s in T.sources}
        for fu in cf.as_completed(futs):
            T, s = futs[fu]
            items, err = fu.result()
            out[(T.id, s["id"])] = (items, err)
            print(f"  {T.id:<8} {s['id']:<18} {'OK ' if err is None else 'ERR'} {len(items):>4}  {err or ''}", file=sys.stderr)
    return out


def merge(T, fetched):
    """Unisce le notizie scaricate all'archivio dell'argomento."""
    archive = load_json(T.archive_path, {}) or {}
    window = T.rules["window_days"] * 86400
    now_ts = int(NOW.timestamp())

    status, fresh = {}, []
    prev = load_json(T.status_path, {}) or {}
    for s in T.sources:
        items, err = fetched[(T.id, s["id"])]
        # "down": da quando (epoch) la fonte non risponde senza interruzioni; None se ha risposto
        down = None if err is None else ((prev.get(s["id"]) or {}).get("down") or now_ts)
        status[s["id"]] = {"ok": err is None, "n": len(items), "err": err, "down": down}
        for x in items:
            x["s"] = s["id"]
            fresh.append(x)

    # merge nell'archivio
    seen_titles = {(a["s"], a["to"].lower()): a["id"] for a in archive.values()}
    for x in fresh:
        if not x["date"]:
            x["date"] = NOW
        ts = int(min(x["date"], NOW).timestamp())
        if now_ts - ts > window:
            continue
        iid = hashlib.sha1(x["url"].encode()).hexdigest()[:12]
        if iid in archive or (x["s"], x["title"].lower()) in seen_titles:
            continue
        archive[iid] = {"id": iid, "s": x["s"], "u": x["url"], "d": ts, "to": x["title"], "so": x["desc"],
                        "lang": T.src[x["s"]]["lang"], "seen": now_ts}
        seen_titles[(x["s"], x["title"].lower())] = iid
    # pulizia titoli/sommari (anche per voci gia' in archivio)
    norm = lambda x: re.sub(r"\W+", "", x.lower())  # noqa: E731
    for a in archive.values():
        name = re.escape(T.src[a["s"]]["name"].split(" (")[0]) if a["s"] in T.src else None
        if name:
            a["to"] = re.sub(r"\s+[-–|]\s+" + name + r"\s*$", "", a["to"], flags=re.I)
        a["to"] = re.sub(r"^(\s*(re|fwd?)\s*:\s*)+", "", a["to"], flags=re.I)
        a["to"] = a["to"].translate(DASHES)
        so = a.get("so", "")
        # residui tecnici: allegati della mailing list, hash delle release di Bitcoin Core
        so = re.sub(r"\[-- ?Attachment[^\]]*--\]\s*", "", so, flags=re.I)
        so = re.sub(r"Tree-SHA512:\s*[0-9a-f]{16,}\s*", "", so, flags=re.I).strip()
        a["so"] = so
        if len(so) < 25 or norm(so).startswith(norm(a["to"])[:40]):
            a["so"] = ""
    # rimuove fuori finestra o sorgenti eliminate
    archive = {k: v for k, v in archive.items() if now_ts - v["d"] <= window and v["s"] in T.src
               and not re.match(r"^\s*[-–|]", v["to"])}
    return archive, status


def seed_events(T, archive):
    """Una tantum: eventi letti da Gemini nella prova del 19 dic 2026 sulle notizie gia' classificate
    (data/<id>/events_seed.json, per URL). Il file si puo' cancellare dopo il 20 gennaio 2027."""
    seed = load_json(os.path.join(T.dir, "events_seed.json"), {})
    if not seed:
        return
    import ai_classify
    for it in archive.values():
        if "ev" not in it and it["u"] in seed:
            e = ai_classify.valid_event(seed[it["u"]], it)
            if e:
                it["ev"] = e


def ai_candidates(T, archive):
    """Notizie da proporre a Gemini: mai viste da Gemini, non scartate, fonte senza categoria fissa."""
    out = []
    for it in archive.values():
        if "ac" in it or T.src[it["s"]].get("category"):
            continue
        if discard_reason(T, it):
            continue
        out.append((T.id, it))
    return out


def process(T, archive, status):
    """Classificazione + vicende + punteggi di un argomento (senza traduzione)."""
    now_ts = int(NOW.timestamp())
    items = []
    for it in archive.values():
        why = discard_reason(T, it)
        if why == "drop":
            continue
        it["sc"] = bool(why)
        it["why"] = why or ""
        it["c"] = classify(T, it)
        it["g"] = genre_for(T, it)
        it["score_base"] = base_score(T, it)
        it.pop("st", None); it.pop("sp", None); it.pop("cov", None)
        items.append(it)

    # quote giornaliere per fonte (le eccedenze diventano scartate)
    by_day = {}
    for it in items:
        if it["sc"]:
            continue
        day = dt.datetime.fromtimestamp(it["d"], dt.timezone.utc).strftime("%Y-%m-%d")
        by_day.setdefault((it["s"], day), []).append(it)
    for (sid, _), lst in by_day.items():
        cap = T.src[sid].get("cap", 4)
        lst.sort(key=lambda x: (-x["score_base"], -x["d"]))
        for it in lst[cap:]:
            it["sc"] = True
            it["why"] = "Oltre la quota giornaliera della fonte"

    stories = build_stories(T, items)
    H = T.hot
    for it in items:
        it["score"] = 0 if it["sc"] else final_score(T, it)
        it["hot"] = it["score"] >= H["hot_threshold"]
        it["br"] = False
    # breaking: i piu' forti delle ultime ore (una sola voce per vicenda)
    recent = [it for it in items if it["score"] >= H["breaking_threshold"] and now_ts - it["d"] <= H["breaking_hours"] * 3600]
    recent.sort(key=lambda x: (-x["score"], -x["d"]))
    used_st = set()
    for it in recent:
        if len(used_st) >= H["breaking_max"]:
            break
        key = it.get("st") or it["id"]
        if key in used_st:
            continue
        used_st.add(key)
        it["br"] = True
    return {"archive": archive, "status": status, "items": items, "stories": stories}


def agenda(items):
    """Tab Agenda: eventi futuri citati nelle notizie (letti da Gemini durante la classificazione).
    Esclusi quelli di notizie scartate come fuori tema; restano quelli scartati solo per la quota della fonte."""
    today = NOW.strftime("%Y-%m-%d")
    out, seen = [], set()
    for it in sorted(items, key=lambda x: -x["d"]):
        ev = it.get("ev")
        if not ev or (it["sc"] and it["why"] != "Oltre la quota giornaliera della fonte"):
            continue
        if ev["d"] < today[:len(ev["d"])]:
            continue  # passato (un evento con solo il mese resta fino a fine mese)
        key = (ev["d"], ev["t"].lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({"d": ev["d"], "t": ev["t"], "k": ev["k"], "id": it["id"], "u": it["u"], "s": it["s"],
                    "n": it.get("t") or it["to"], "no": it["to"]})
    return sorted(out, key=lambda e: e["d"])


def write_topic(T, res, tr_state):
    items, stories = res["items"], res["stories"]
    by_id = {it["id"]: it for it in items}
    for s in stories:
        m = by_id[s["main"]]
        s["label"] = m.get("t") or m["to"]
        s["hot"] = any(by_id[i]["hot"] for i in s["items"])

    out_items = []
    for it in sorted(items, key=lambda x: -x["d"]):
        o = {"id": it["id"], "s": it["s"], "u": it["u"], "d": it["d"], "c": it["c"], "g": it["g"],
             "t": it.get("t") or it["to"], "sum": it.get("sum") if it["lang"] == "en" else it.get("so", "")}
        if it["lang"] == "en":
            o["to"] = it["to"]
            if it.get("so") and it.get("sum") and it["so"] != it["sum"]:
                o["so"] = it["so"]  # sintesi originale, per l'interruttore "Traduci in italiano"
            if not it.get("t"):
                o["nt"] = 1  # non tradotta
        if it["sc"]:
            o["sc"] = 1
            o["why"] = it["why"]
        if it.get("hot"):
            o["hot"] = 1
        if it.get("br"):
            o["br"] = 1
        if it.get("st"):
            o["st"] = it["st"]
            if it.get("sp"):
                o["sp"] = 1
        if it["score"]:
            o["sco"] = it["score"]
        out_items.append(o)

    now_ts = NOW.timestamp()
    counts = {}
    for it in out_items:
        counts[it["s"]] = counts.get(it["s"], 0) + 1
    status = res["status"]
    cats = [{k: c[k] for k in ("id", "label", "icon", "color") if k in c} for c in T.rules["categories"]]
    payload = {
        "topic": T.id,
        "generatedAt": NOW.isoformat(),
        "translation": tr_state,
        "ai": ai_stats(T, items, res.get("ai_state", "disattivata")),
        "categories": cats + [{"id": "altro", "label": "Altro", "icon": "i-dot"}],
        "genres": T.rules["genres"],
        "presets": T.rules.get("presets", []),
        "sources": [{"id": s["id"], "name": s["name"], "badge": s["badge"], "site": s["site"], "genre": s["genre"],
                     "lang": s["lang"], "ok": status.get(s["id"], {}).get("ok", False), "down": status.get(s["id"], {}).get("down"),
                     "n": counts.get(s["id"], 0)} for s in T.sources],
        "stories": sorted(stories, key=lambda s: -s["d"]),
        "items": [it for it in out_items if now_ts - it["d"] <= RECENT_DAYS * 86400],
        "events": agenda(items),
    }
    # i giorni precedenti in un file a parte, scaricato dal sito solo quando servono
    # (periodo "30 giorni", preferiti, vicende); un giorno di sovrapposizione copre lo scarto tra i due file
    old = {"generatedAt": NOW.isoformat(),
           "items": [it for it in out_items if now_ts - it["d"] > (RECENT_DAYS - 1) * 86400]}
    os.makedirs(T.dir, exist_ok=True)
    head = "// Generato da scripts/build_data.py - non modificare a mano.\n"
    js = (head + "window.OBS_DATA_BY = window.OBS_DATA_BY || {};\n"
          f"window.OBS_DATA_BY[{json.dumps(T.id)}] = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n")
    with open(os.path.join(T.dir, "data.js"), "w", encoding="utf-8") as f:
        f.write(js)
    js = (head + "window.OBS_OLD_BY = window.OBS_OLD_BY || {};\n"
          f"window.OBS_OLD_BY[{json.dumps(T.id)}] = " + json.dumps(old, ensure_ascii=False, separators=(",", ":")) + ";\n")
    with open(os.path.join(T.dir, "data-old.js"), "w", encoding="utf-8") as f:
        f.write(js)

    keep = ("id", "s", "u", "d", "to", "so", "lang", "seen", "ac", "ev")
    with open(T.archive_path, "w", encoding="utf-8") as f:
        json.dump({k: {f2: v[f2] for f2 in keep if f2 in v} for k, v in sorted(res["archive"].items())}, f, ensure_ascii=False, indent=0)
    with open(T.status_path, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1, sort_keys=True)

    sel = [i for i in out_items if not i.get("sc")]
    day = [i for i in sel if now_ts - i["d"] <= 86400]
    print(f"  [{T.id}] {len(out_items)} notizie, {len(sel)} selezionate, {sum(1 for i in sel if i.get('hot'))} da non perdere, "
          f"{len(stories)} vicende, {sum(1 for i in out_items if i.get('br'))} breaking", file=sys.stderr)
    return {"day": len(day), "hot": sum(1 for i in day if i.get("hot")), "br": sum(1 for i in sel if i.get("br")),
            "ok": sum(1 for s in status.values() if s["ok"]), "n_sources": len(T.sources)}


def ai_stats(T, items, state):
    """Quante notizie selezionate delle ultime 24 ore hanno la categoria di Gemini e quante delle parole chiave."""
    now_ts = NOW.timestamp()
    day = [it for it in items if not it["sc"] and now_ts - it["d"] <= 86400 and not T.src[it["s"]].get("category")]
    gem = sum(1 for it in day if it.get("ac") and it["c"] == it["ac"])
    return {"state": state, "gemini": gem, "kw": len(day) - gem}


def write_index(topics, summaries):
    """data/topics.js: elenco argomenti per i riquadri in alto (il sito lo carica per primo)."""
    out = []
    for T in topics:
        m = {k: v for k, v in T.meta.items() if not k.startswith("_")}
        m.update(summaries.get(T.id, {}))
        out.append(m)
    js = ("// Generato da scripts/build_data.py - non modificare a mano.\nwindow.OBS_TOPICS = " +
          json.dumps({"generatedAt": NOW.isoformat(), "topics": out}, ensure_ascii=False, separators=(",", ":")) + ";\n")
    with open(os.path.join(DATA, "topics.js"), "w", encoding="utf-8") as f:
        f.write(js)


def build(args):
    topics = load_topics(set(args.topic) if args.topic else None)
    all_topics = load_topics()
    t0 = time.time()
    fetched = fetch_all(topics)
    print(f"  download: {time.time() - t0:.0f}s", file=sys.stderr)
    merged = {T.id: merge(T, fetched) for T in topics}
    for T in topics:
        seed_events(T, merged[T.id][0])
    # categoria con Gemini dove possibile; senza chiave, con errori o a quota finita restano le parole chiave
    import ai_classify
    cands = [c for T in topics for c in ai_candidates(T, merged[T.id][0])]
    t2 = time.time()
    ai_state = ai_classify.classify_new({T.id: T for T in topics}, cands, os.path.join(DATA, "gemini_usage.json"), NOW)
    print(f"  gemini: {ai_state}, {len(cands)} da classificare ({time.time() - t2:.0f}s)", file=sys.stderr)
    results = {T.id: process(T, *merged[T.id]) for T in topics}
    for r in results.values():
        r["ai_state"] = ai_state

    # traduzione: una sola passata (e una sola cache) per tutti gli argomenti
    tr_state = "disattivata"
    if not args.no_translate:
        import translate
        terms = []
        for T in all_topics:
            terms += T.rules.get("keep_terms", [])
        translate.set_keep_terms(terms)
        Tr = translate.Translator()
        en = [it for r in results.values() for it in r["items"] if it["lang"] == "en"]
        t1 = time.time()
        # prima Gemini (solo notizie tenute); il traduttore offline copre scartate, errori e quota finita
        import ai_translate
        res = ai_translate.translate_new(en, terms, os.path.join(DATA, "translations_ai.json"),
                                         os.path.join(DATA, "gemini_usage.json"), NOW, prune=not args.topic)
        todo = [x for it in en for x in (it["to"], it.get("so")) if x and x not in res]
        res.update(Tr.translate_many(todo))
        for it in en:
            it["t"] = res.get(it["to"])
            it["sum"] = res.get(it["so"]) if it.get("so") else ""
        if args.topic:
            # rigenerando solo alcuni argomenti, la cache degli altri non va persa
            Tr.used.update(Tr.store.keys())
        Tr.save()
        tr_state = "attiva" if Tr.ok else f"non disponibile ({Tr.reason})"
        print(f"  traduzione: {tr_state} ({time.time() - t1:.0f}s)", file=sys.stderr)

    summaries = {}
    for T in all_topics:
        if T.id in results:
            summaries[T.id] = write_topic(T, results[T.id], tr_state)
    if args.topic:
        # riepiloghi degli argomenti non rigenerati: si rileggono dal loro data.js
        for T in all_topics:
            if T.id not in summaries:
                summaries[T.id] = summary_from_file(T)
    write_index(all_topics, summaries)
    print(f"  totale: {time.time() - t0:.0f}s", file=sys.stderr)


def summary_from_file(T):
    try:
        with open(os.path.join(T.dir, "data.js"), encoding="utf-8") as f:
            last = f.read().strip().splitlines()[-1]
        d = json.loads(last[last.index("= ") + 2:].rstrip(";"))
    except Exception:
        return {}
    now_ts = NOW.timestamp()
    sel = [i for i in d["items"] if not i.get("sc")]
    day = [i for i in sel if now_ts - i["d"] <= 86400]
    return {"day": len(day), "hot": sum(1 for i in day if i.get("hot")), "br": sum(1 for i in sel if i.get("br")),
            "ok": sum(1 for s in d["sources"] if s["ok"]), "n_sources": len(d["sources"])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", action="append", help="rigenera solo questo argomento (ripetibile)")
    ap.add_argument("--no-translate", action="store_true")
    build(ap.parse_args())


if __name__ == "__main__":
    main()
