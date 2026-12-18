#!/usr/bin/env python3
"""Crea le versioni scaricabili (Markdown e PDF) dei report settimanali.

Per ogni argomento legge data/<id>/reports.js e scrive in data/<id>/reports/
  osservatorio-<id>-<fine>.md  e  osservatorio-<id>-<fine>.pdf
per ogni report dell'archivio, togliendo i file dei report non piu' in archivio.
Il PDF usa reportlab (pip install reportlab); se manca, crea solo il Markdown.
"""
import datetime as dt
import json
import os
import re
import sys
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
        "agosto", "settembre", "ottobre", "novembre", "dicembre"]
REF = re.compile(r"\[(\d+)\]")
GROUP = re.compile(r"\s*(?:\[\d+\])+")


def read_js(path, var):
    with open(path, encoding="utf-8") as f:
        s = f.read()
    i = s.index(var)
    return json.loads(s[s.index("= ", i) + 2:].strip().rstrip(";"))


def giorno(s, anno=False):
    d = dt.date.fromisoformat(s)
    return f"{d.day} {MESI[d.month - 1]}" + (f" {d.year}" if anno else "")


def base_name(tid, r):
    return f"osservatorio-{tid}-{r['end']}"


def meta_line(r):
    g = giorno(r["start"])
    dal = "dall'" if g.startswith(("8 ", "11 ")) else "dal "
    out = f"Settimana {dal}{g} al {giorno(r['end'], True)}"
    return out + (f" · basato su {r['n']} notizie" if r.get("n") else "")


def foot_line(r):
    return (f"Sintesi scritta automaticamente da un modello AI ({r.get('model', 'Gemini')}) "
            "a partire da titoli e sintesi delle notizie raccolte. Può contenere imprecisioni: "
            "verifica sempre sulla fonte originale.")


# ------------------------------------------------------------------ Markdown
def md_text(text):
    return REF.sub(lambda m: f"[^{m.group(1)}]", text)


def to_markdown(topic, r, labels):
    L = [f"# {r['title']}", "", f"*Osservatorio {topic['name']} · report settimanale*  ",
         f"*{meta_line(r)}*", "", "## In breve", ""]
    L += [f"- {md_text(b)}" for b in r.get("brief", [])]
    for s in r.get("sections", []):
        L += ["", f"## {s['h']}", "", f"*{labels.get(s['cat'], s['cat'])}*", "", md_text(s["p"])]
    if r.get("watch"):
        L += ["", "## Da seguire la prossima settimana", ""] + [f"- {md_text(w)}" for w in r["watch"]]
    if r.get("sources"):
        L += ["", "## Fonti", ""]
        for i, s in enumerate(r["sources"], 1):
            t = s["t"].replace("[", "(").replace("]", ")")
            L.append(f"[^{i}]: {s['s']}: [{t}]({s['u']})")
    L += ["", "---", "", f"*{foot_line(r)}*", ""]
    return "\n".join(L)


# ------------------------------------------------------------------ PDF
def pdf_fonts():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for reg, bold in [("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]:
        if os.path.exists(reg) and os.path.exists(bold):
            pdfmetrics.registerFont(TTFont("Body", reg))
            pdfmetrics.registerFont(TTFont("Body-Bold", bold))
            from reportlab.lib.fonts import addMapping
            addMapping("Body", 0, 0, "Body")
            addMapping("Body", 1, 0, "Body-Bold")
            return "Body", "Body-Bold"
    return "Helvetica", "Helvetica-Bold"


def to_pdf(path, topic, r, labels, fonts):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer

    body, bold = fonts
    accent = colors.HexColor(topic.get("accent_ink") or "#333333")
    muted = colors.HexColor("#6b6257")
    st = {
        "kicker": ParagraphStyle("k", fontName=bold, fontSize=10, textColor=accent, spaceAfter=4),
        "title": ParagraphStyle("t", fontName=bold, fontSize=22, leading=26, spaceAfter=6),
        "meta": ParagraphStyle("m", fontName=body, fontSize=9.5, textColor=muted, spaceAfter=12),
        "h2": ParagraphStyle("h", fontName=bold, fontSize=13.5, leading=17, spaceBefore=12, spaceAfter=3),
        "cat": ParagraphStyle("c", fontName=body, fontSize=9, textColor=accent, spaceAfter=3),
        "p": ParagraphStyle("p", fontName=body, fontSize=10.5, leading=15, spaceAfter=4),
        "src": ParagraphStyle("s", fontName=body, fontSize=8.5, leading=11, textColor=muted),
        "foot": ParagraphStyle("f", fontName=body, fontSize=8.5, leading=11, textColor=muted, spaceBefore=14),
    }

    def rich(text):
        # testo del modello sempre come testo: si escapa, poi [n] diventa un apice
        def sup(m):
            nums = ",".join(REF.findall(m.group(0)))
            return f'<super><font size="7" color="{accent.hexval()}">{nums}</font></super>'
        return GROUP.sub(sup, escape(text))

    def bullets(items):
        return ListFlowable([ListItem(Paragraph(rich(x), st["p"]), leftIndent=12) for x in items],
                            bulletType="bullet", start="•", leftIndent=12, bulletFontName=body)

    story = [Paragraph(escape(f"Osservatorio {topic['name']} · report settimanale"), st["kicker"]),
             Paragraph(escape(r["title"]), st["title"]),
             Paragraph(escape(meta_line(r)), st["meta"]),
             Paragraph("In breve", st["h2"]), bullets(r.get("brief", []))]
    for s in r.get("sections", []):
        story += [Paragraph(escape(s["h"]), st["h2"]),
                  Paragraph(escape(labels.get(s["cat"], s["cat"])), st["cat"]),
                  Paragraph(rich(s["p"]), st["p"])]
    if r.get("watch"):
        story += [Paragraph("Da seguire la prossima settimana", st["h2"]), bullets(r["watch"])]
    if r.get("sources"):
        story.append(Paragraph("Fonti", st["h2"]))
        for i, s in enumerate(r["sources"], 1):
            u = s["u"] if re.match(r"^https?://", s.get("u", "")) else ""
            link = f'<link href="{escape(u, {chr(34): "&quot;"})}">{escape(s["t"])}</link>' if u else escape(s["t"])
            story.append(Paragraph(f"{i}. {escape(s['s'])}: {link}", st["src"]))
    story += [Spacer(1, 4), Paragraph(escape(foot_line(r)), st["foot"])]

    def page(c, d):
        c.saveState()
        c.setFont(body, 8)
        c.setFillColor(muted)
        c.drawString(18 * mm, 10 * mm, f"Osservatorio {topic['name']} · {meta_line(r).split(' · ')[0]}")
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, str(d.page))
        c.restoreState()

    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=18 * mm,
                            title=r["title"], author=f"Osservatorio {topic['name']}")
    doc.build(story, onFirstPage=page, onLaterPages=page)


# ------------------------------------------------------------------ main
def main():
    try:
        import reportlab  # noqa: F401
        fonts = pdf_fonts()
    except ImportError:
        print("::warning::reportlab non installato: creo solo i Markdown")
        fonts = None
    topics = read_js(os.path.join(ROOT, "data", "topics.js"), "OBS_TOPICS")["topics"]
    for topic in topics:
        tid = topic["id"]
        path = os.path.join(ROOT, "data", tid, "reports.js")
        if not os.path.exists(path):
            continue
        reps = read_js(path, "OBS_REPORTS_BY[").get("reports", [])
        data = read_js(os.path.join(ROOT, "data", tid, "data.js"), "OBS_DATA_BY[")
        labels = {c["id"]: c["label"] for c in data.get("categories", [])}
        out = os.path.join(ROOT, "data", tid, "reports")
        os.makedirs(out, exist_ok=True)
        keep = set()
        for r in reps:
            name = base_name(tid, r)
            keep |= {name + ".md", name + ".pdf"}
            md = to_markdown(topic, r, labels)
            mdp = os.path.join(out, name + ".md")
            old = open(mdp, encoding="utf-8").read() if os.path.exists(mdp) else None
            if old != md:
                with open(mdp, "w", encoding="utf-8") as f:
                    f.write(md)
            pdfp = os.path.join(out, name + ".pdf")
            # il PDF si rifa' solo se il Markdown e' cambiato (evita commit inutili)
            if fonts and (old != md or not os.path.exists(pdfp)):
                to_pdf(pdfp, topic, r, labels, fonts)
        for f in os.listdir(out):
            if f not in keep:
                os.remove(os.path.join(out, f))
        print(f"{tid}: {len(reps)} report scaricabili")
    return 0


if __name__ == "__main__":
    sys.exit(main())
