#!/usr/bin/env python3
"""Genera data.js per l'Osservatorio Bitcoin.

Passi: scarica i feed (config/sources.json) -> normalizza -> filtra rumore e altcoin
-> classifica categoria/genere (config/rules.json) -> raggruppa le vicende
-> calcola punteggio, "da non perdere" e breaking -> applica le quote per fonte
-> traduce in italiano i testi inglesi -> scrive data.js e l'archivio data/items.json.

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
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 osservatorio-bitcoin"
NOW = dt.datetime.now(dt.timezone.utc)
ARCHIVE = os.path.join(ROOT, "data", "items.json")
STATUS = os.path.join(ROOT, "data", "status.json")


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


SOURCES = load_json(os.path.join(ROOT, "config", "sources.json"))["sources"]
SRC = {s["id"]: s for s in SOURCES}
RULES = load_json(os.path.join(ROOT, "config", "rules.json"))
RX = lambda p: re.compile(p, re.I)  # noqa: E731
BITCOIN_RX = RX(RULES["bitcoin_rx"])
CRYPTO_RX = RX(RULES["crypto_rx"])
ALTCOIN_RX = RX(RULES["altcoin_rx"])
DISCARD = [(RX(d["rx"]), d["why"]) for d in RULES["discard"]]
CATS = [(c["id"], RX(c["rx"])) for c in RULES["categories"]]
CAT_PRIO = {c: i for i, c in enumerate(RULES["category_priority"])}
GENRE_OVR = [(g["from"], RX(g["rx"]), g["to"]) for g in RULES["genre_overrides"]]
HOT = RULES["hot"]
HOT_TERMS = [(RX(h["rx"]), h["w"]) for h in HOT["terms"]]
STOP = set(RULES["stopwords"].split())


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
                # Google News limita le richieste ravvicinate: una alla volta, con pausa
                with GNEWS_LOCK:
                    data = fetch(url)
                    time.sleep(2)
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
        return None


TAG_RX = re.compile(r"<[^>]+>")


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
        # mailing list: "Re: [bitcoindev] Titolo" -> "Titolo" (le risposte diventano duplicati del thread)
        title = re.sub(r"^(\s*(re|r|fwd?|aw|sv)\s*:\s*)+", "", title, flags=re.I)
        title = re.sub(r"\[(bitcoindev|bitcoin-dev|lightning-dev)\]\s*", "", title, flags=re.I).strip()
        title = re.sub(r"^(\s*(re|r|fwd?|aw|sv)\s*:\s*)+", "", title, flags=re.I)
        if gnews or src.get("gnews"):
            title = re.sub(r"\s+[-–|]\s+[^-–|]{2,60}$", "", title)
            desc = ""  # il sommario di Google News e' solo il titolo
        if src.get("release"):
            title = f"{src['name'].replace(' (release)', '')}: {title}" if not title.lower().startswith(src["name"].split()[0].lower()) else title
        if not title or not link.startswith("http"):
            continue
        out.append({"title": title, "url": link.strip(), "date": date, "desc": clean_text(desc)})
    return out


# --------------------------------------------------------------------------- classify
def classify(it):
    src = SRC[it["s"]]
    if src.get("release"):
        return "lightning" if it["s"] in ("lnd_rel", "cln_rel", "ldk_rel") else "protocollo"
    title, desc = it["to"], it.get("so", "")
    w = RULES["title_weight"]
    best, best_score = "altro", 0
    for cid, rx in CATS:
        sc = w * len(set(m.group(0).lower() for m in rx.finditer(title))) + \
            len(set(m.group(0).lower() for m in rx.finditer(desc)))
        if sc > best_score or (sc == best_score and sc > 0 and CAT_PRIO.get(cid, 99) < CAT_PRIO.get(best, 99)):
            best, best_score = cid, sc
    if best == "altro" and src["genre"] == "sviluppo":
        return "protocollo"
    return best


def genre_for(it):
    g = SRC[it["s"]]["genre"]
    for frm, rx, to in GENRE_OVR:
        if g == frm and rx.search(it["to"]):
            return to
    return g


def discard_reason(it):
    src = SRC[it["s"]]
    text = it["to"] + " " + it.get("so", "")
    if src.get("relevance") == "crypto":
        if not CRYPTO_RX.search(text):
            return "drop"
    elif src.get("filter") and not BITCOIN_RX.search(text):
        return "Altcoin o fuori tema" if ALTCOIN_RX.search(text) or CRYPTO_RX.search(text) else "drop"
    if ALTCOIN_RX.search(it["to"]) and not BITCOIN_RX.search(it["to"]):
        return "Altcoin"
    for rx, why in DISCARD:
        if rx.search(it["to"]):
            return why
    return None


# --------------------------------------------------------------------------- stories
def tokens(title):
    t = re.sub(r"[^\w\s$.-]", " ", title.lower())
    out = set()
    for w in t.split():
        w = w.strip(".-")
        if len(w) < 3 and not re.match(r"\d", w):
            continue
        if w in STOP or re.fullmatch(r"\d{1,2}", w):
            continue
        out.add(w)
    return out


def proper_tokens(title):
    """Parole con maiuscola non in prima posizione: nomi propri, sigle, progetti."""
    words = re.findall(r"[\w$.-]+", title)
    return {w.lower().strip(".-") for i, w in enumerate(words) if i > 0 and (w[:1].isupper() or w.isupper()) and len(w) >= 3}


def build_stories(items):
    cfg = RULES["stories"]
    pool = [it for it in items if not it["sc"]]
    toks = {it["id"]: tokens(it["to"]) for it in pool}
    props = {it["id"]: proper_tokens(it["to"]) for it in pool}
    df = {}
    for ts in toks.values():
        for w in ts:
            df[w] = df.get(w, 0) + 1
    rare_cut = max(cfg["rare_df"], cfg["rare_frac"] * len(pool))

    def similar(a, b):
        ta, tb = toks[a["id"]], toks[b["id"]]
        inter = ta & tb
        if not inter:
            return False
        jac = len(inter) / len(ta | tb)
        if jac >= cfg["jaccard"]:
            return True
        rare = [w for w in inter if df.get(w, 0) <= rare_cut]
        if len(rare) >= cfg["min_shared_rare"]:
            return True
        named = [w for w in rare if w in props[a["id"]] and w in props[b["id"]] and len(w) >= 4]
        return bool(named) and jac >= cfg["jaccard_named"]

    # clustering greedy senza catene: una notizia entra in una vicenda solo se
    # somiglia alla maggioranza dei suoi membri
    pool.sort(key=lambda x: x["d"])
    gap = cfg["max_gap_hours"] * 3600
    clusters = []
    for it in pool:
        if not toks[it["id"]]:
            continue
        best, best_hits = None, 0
        for cl in clusters:
            if it["d"] - cl[-1]["d"] > gap:
                continue
            hits = sum(1 for m in cl if similar(it, m))
            if hits * 2 >= len(cl) and hits > best_hits:
                best, best_hits = cl, hits
        if best is not None:
            best.append(it)
        else:
            clusters.append([it])
    # seconda passata: unisce vicende sorelle (meta' delle coppie simili)
    merged = True
    while merged:
        merged = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                A, B = clusters[i], clusters[j]
                if len(A) + len(B) < 3:
                    continue
                pairs = sum(1 for a in A for b in B if similar(a, b))
                if pairs * 2 >= len(A) * len(B):
                    clusters[i] = A + B
                    del clusters[j]
                    merged = True
                    break
            if merged:
                break
    groups = {i: cl for i, cl in enumerate(clusters)}
    stories = []
    for members in groups.values():
        srcs = {m["s"] for m in members}
        if len(members) < cfg["min_items"] or len(srcs) < cfg["min_sources"]:
            continue
        members.sort(key=lambda m: (-m["score_base"], 0 if SRC[m["s"]].get("primary") else 1, m["d"]))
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
def base_score(it):
    s = 0
    title = it["to"]
    for rx, w in HOT_TERMS:
        if rx.search(title):
            s += w
    if SRC[it["s"]].get("primary"):
        s += HOT["primary_source_bonus"]
    s += SRC[it["s"]].get("boost", 0)
    s += HOT["category_bonus"].get(it["c"], 0)
    return s


def final_score(it):
    cov = it.get("cov", 1) if it.get("sp") else 1  # la copertura premia solo la principale della vicenda
    return it["score_base"] + min(HOT["max_coverage_bonus"], HOT["per_extra_source"] * max(0, cov - 1))


# --------------------------------------------------------------------------- network
def network_snapshot():
    base = "https://mempool.space/api"
    snap = {}
    try:
        snap["height"] = int(fetch(f"{base}/blocks/tip/height", 15))
        p = json.loads(fetch(f"{base}/v1/prices", 15))
        snap["usd"], snap["eur"] = p.get("USD"), p.get("EUR")
        f = json.loads(fetch(f"{base}/v1/fees/recommended", 15))
        snap["fee"] = {"fast": f.get("fastestFee"), "hour": f.get("hourFee"), "eco": f.get("economyFee")}
        d = json.loads(fetch(f"{base}/v1/difficulty-adjustment", 15))
        snap["diff"] = {"change": d.get("difficultyChange"), "remaining": d.get("remainingBlocks"), "eta": d.get("estimatedRetargetDate")}
        h = json.loads(fetch(f"{base}/v1/mining/hashrate/3d", 15))
        snap["hashrate"] = h.get("currentHashrate")
        snap["at"] = int(NOW.timestamp())
    except Exception as e:  # noqa
        snap["error"] = str(e)[:120]
    return snap


# --------------------------------------------------------------------------- build
def build(args):
    archive = load_json(ARCHIVE, {}) or {}
    window = RULES["window_days"] * 86400
    now_ts = int(NOW.timestamp())

    status = {}
    fresh = []
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(fetch_source, s): s for s in SOURCES}
        for fu in cf.as_completed(futs):
            s = futs[fu]
            items, err = fu.result()
            status[s["id"]] = {"ok": err is None, "n": len(items), "err": err}
            for x in items:
                x["s"] = s["id"]
                fresh.append(x)
            print(f"  {s['id']:<14} {'OK ' if err is None else 'ERR'} {len(items):>4}  {err or ''}", file=sys.stderr)

    # merge nell'archivio
    seen_titles = {}
    for a in archive.values():
        seen_titles[(a["s"], a["to"].lower())] = a["id"]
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
                        "lang": SRC[x["s"]]["lang"], "seen": now_ts}
        seen_titles[(x["s"], x["title"].lower())] = iid
    # pulizia titoli/sommari (anche per voci gia' in archivio)
    for a in archive.values():
        name = re.escape(SRC[a["s"]]["name"].split(" (")[0]) if a["s"] in SRC else None
        if name:
            a["to"] = re.sub(r"\s+[-–|]\s+" + name + r"\s*$", "", a["to"], flags=re.I)
        a["to"] = re.sub(r"^(\s*(re|fwd?)\s*:\s*)+", "", a["to"], flags=re.I)
        so = a.get("so", "")
        norm = lambda x: re.sub(r"\W+", "", x.lower())
        if len(so) < 25 or norm(so).startswith(norm(a["to"])[:40]):
            a["so"] = ""
    # rimuove fuori finestra o sorgenti eliminate
    archive = {k: v for k, v in archive.items() if now_ts - v["d"] <= window and v["s"] in SRC}

    # classificazione
    items = []
    for it in archive.values():
        why = discard_reason(it)
        if why == "drop":
            continue
        it["sc"] = bool(why)
        it["why"] = why or ""
        it["c"] = classify(it)
        it["g"] = genre_for(it)
        it["score_base"] = base_score(it)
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
        cap = SRC[sid].get("cap", 4)
        lst.sort(key=lambda x: (-x["score_base"], -x["d"]))
        for it in lst[cap:]:
            it["sc"] = True
            it["why"] = "Oltre la quota giornaliera della fonte"

    stories = build_stories(items)
    story_items = {s["id"]: s for s in stories}

    for it in items:
        it["score"] = 0 if it["sc"] else final_score(it)
        it["hot"] = it["score"] >= HOT["hot_threshold"]
        it["br"] = False
    # breaking: i piu' forti delle ultime ore (una sola voce per vicenda)
    recent = [it for it in items if it["score"] >= HOT["breaking_threshold"] and now_ts - it["d"] <= HOT["breaking_hours"] * 3600]
    recent.sort(key=lambda x: (-x["score"], -x["d"]))
    used_st = set()
    for it in recent:
        if len(used_st) >= HOT["breaking_max"]:
            break
        key = it.get("st") or it["id"]
        if key in used_st:
            continue
        used_st.add(key)
        it["br"] = True

    # traduzione
    tr_state = "disattivata"
    if not args.no_translate:
        from translate import Translator
        T = Translator()
        en = [it for it in items if it["lang"] == "en"]
        texts = [it["to"] for it in en] + [it["so"] for it in en if it.get("so")]
        res = T.translate_many(texts)
        for it in items:
            if it["lang"] == "en":
                it["t"] = res.get(it["to"])
                it["sum"] = res.get(it["so"]) if it.get("so") else ""
        T.save()
        tr_state = "attiva" if T.ok else f"non disponibile ({T.reason})"
        print(f"  traduzione: {tr_state}", file=sys.stderr)

    # storie: etichetta = titolo italiano della principale
    by_id = {it["id"]: it for it in items}
    for s in stories:
        m = by_id[s["main"]]
        s["label"] = m.get("t") or m["to"]
        s["hot"] = any(by_id[i]["hot"] for i in s["items"])

    # output compatto per il frontend
    out_items = []
    for it in sorted(items, key=lambda x: -x["d"]):
        o = {"id": it["id"], "s": it["s"], "u": it["u"], "d": it["d"], "c": it["c"], "g": it["g"],
             "t": it.get("t") or it["to"], "sum": it.get("sum") if it["lang"] == "en" else it.get("so", "")}
        if it["lang"] == "en":
            o["to"] = it["to"]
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

    counts = {}
    for it in out_items:
        counts[it["s"]] = counts.get(it["s"], 0) + 1
    payload = {
        "generatedAt": NOW.isoformat(),
        "translation": tr_state,
        "categories": [{k: c[k] for k in ("id", "label", "icon")} for c in RULES["categories"]] + [{"id": "altro", "label": "Altro", "icon": "i-dot"}],
        "genres": RULES["genres"],
        "sources": [{"id": s["id"], "name": s["name"], "badge": s["badge"], "site": s["site"], "genre": s["genre"],
                     "lang": s["lang"], "ok": status.get(s["id"], {}).get("ok", False), "n": counts.get(s["id"], 0)} for s in SOURCES],
        "stories": sorted(stories, key=lambda s: -s["d"]),
        "network": network_snapshot() if not args.offline_network else {},
        "items": out_items,
    }
    js = "// Generato da scripts/build_data.py - non modificare a mano.\nwindow.OBS_DATA = " + \
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n"
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(js)

    # archivio (senza campi calcolati) e stato sorgenti
    keep = ("id", "s", "u", "d", "to", "so", "lang", "seen")
    with open(ARCHIVE, "w", encoding="utf-8") as f:
        json.dump({k: {f2: v[f2] for f2 in keep if f2 in v} for k, v in sorted(archive.items())}, f, ensure_ascii=False, indent=0)
    with open(STATUS, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1, sort_keys=True)

    sel = sum(1 for i in out_items if not i.get("sc"))
    print(f"  {len(out_items)} notizie, {sel} selezionate, {sum(1 for i in out_items if i.get('hot'))} da non perdere, "
          f"{len(stories)} vicende, {sum(1 for i in out_items if i.get('br'))} breaking", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "data.js"))
    ap.add_argument("--no-translate", action="store_true")
    ap.add_argument("--offline-network", action="store_true", help="non interroga mempool.space")
    build(ap.parse_args())


if __name__ == "__main__":
    main()
