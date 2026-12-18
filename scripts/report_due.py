#!/usr/bin/env python3
"""Dice se il report settimanale e' da fare: stampa l'ora di riferimento (lunedi' 06:00 UTC)
se almeno un argomento non ha ancora il report di questa settimana, altrimenti niente.
Serve da ripiego al cron di GitHub, che non e' affidabile."""
import datetime as dt
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_js(path, var):
    with open(path, encoding="utf-8") as f:
        s = f.read()
    i = s.index(var)
    return json.loads(s[s.index("= ", i) + 2:].strip().rstrip(";"))


now = dt.datetime.now(dt.timezone.utc)
monday = (now - dt.timedelta(days=now.weekday())).replace(hour=6, minute=0, second=0, microsecond=0)
if monday > now:
    monday -= dt.timedelta(days=7)

due = False
for t in read_js(os.path.join(ROOT, "data", "topics.js"), "OBS_TOPICS")["topics"]:
    path = os.path.join(ROOT, "data", t["id"], "reports.js")
    try:
        reps = read_js(path, "OBS_REPORTS_BY[").get("reports", [])
    except (OSError, ValueError):
        reps = []
    newest = max((r.get("end", "") for r in reps), default="")
    if newest < monday.strftime("%Y-%m-%d"):
        due = True
if due:
    print(monday.strftime("%Y-%m-%dT%H:%M:%SZ"))
