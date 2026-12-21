"""PROVA (solo ramo): confronta la traduzione attuale con quella di Gemini su notizie tenute recenti."""
import datetime as dt, json, os, sys
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, R + "/scripts")
import build_data as B, ai_translate as tr
now = dt.datetime.now(dt.timezone.utc)
B.NOW = now
items, terms = [], []
for T in B.load_topics():
    terms += T.rules.get("keep_terms", [])
    r = B.process(T, B.load_json(T.archive_path), {})
    en = sorted((i for i in r["items"] if i["lang"] == "en" and not i["sc"]), key=lambda i: -i["d"])
    items += en[:{"ai": 40, "bitcoin": 40}.get(T.id, 20)]
res = tr.translate_new(items, terms, "/tmp/s.json", "/tmp/u.json", now)
old = B.load_json(R + "/data/translations.json")
import translate
g = lambda x: old.get(translate._key(x)) if x else ""
json.dump({"usage": B.load_json("/tmp/u.json"), "rows": [
    {"s": i["s"], "to": i["to"], "t_old": g(i["to"]), "t_new": res.get(i["to"]),
     "so": i["so"], "s_old": g(i["so"]), "s_new": res.get(i["so"])} for i in items]},
    open(R + "/test_tr/result.json", "w"), ensure_ascii=False, indent=1)
