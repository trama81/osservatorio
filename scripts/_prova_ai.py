# Prova temporanea (da togliere prima della PR): gira build_data con Gemini e mostra cosa cambia.
import json, sys, time, os
sys.path.insert(0, "scripts")
import build_data as B
t0 = time.time()
class A: topic = None; no_translate = True
B.build(A())
print(f"\nDURATA {time.time()-t0:.0f}s")
print(open("data/gemini_usage.json").read())
for T in B.load_topics():
    arch = json.load(open(f"data/{T.id}/items.json"))
    s = open(f"data/{T.id}/data.js").read(); d = json.loads(s[s.index("= {", s.index("OBS_DATA_BY[")) + 2:].rstrip().rstrip(";"))
    ch = []
    for it in arch.values():
        if it.get("ac"):
            kw = B.classify(T, {**it, "ac": None})
            if kw != it["ac"]:
                ch.append((kw, it["ac"], it["to"][:90]))
    print(f"\n== {T.id}: ai={d['ai']}  con Gemini {sum(1 for v in arch.values() if v.get('ac'))}, cambiate {len(ch)}")
    for kw, ac, t in ch[:25]:
        print(f"  {kw:>11} -> {ac:<11} {t}")
