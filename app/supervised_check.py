"""Supervised model check: how the scores that the running application stored at receipt ranked the edits of each
recent day whose outcomes are final, for every method it scores with, the supervised ones included.

Descriptive monitoring of the running database, not a test: the days are not fixed in advance and are looked at as
they close. The frozen test of the supervised models is on the results page. The ranking follows the evaluation:
a day is a UTC day of `event_ts`, bot edits are left out, k = min(100, ceil(5 % of the scored edits)), equal scores
are ordered by the seeded tie key, and an edit with an unknown or missing outcome keeps its place in the top k."""
import math
import threading

import numpy as np

from analysis import config as acfg
from analysis import ranking

from .queries import BOT

DAYS = 14                                     # closed days shown, the latest first

COUNTS = f"""
SELECT CAST(e.event_ts / {acfg.DAY_S} AS INTEGER) AS day, s.model_version, COUNT(*) AS n,
       COALESCE(SUM(l.state = 'tag_observed'), 0) AS tagged, COALESCE(SUM(l.state = 'tag_not_observed'), 0) AS clean
FROM edits e JOIN edit_scores s ON s.wiki = e.wiki AND s.rev_id = e.rev_id
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
WHERE e.wiki = ? AND e.event_ts >= ? AND e.event_ts < ? AND NOT {BOT}
GROUP BY 1, 2
"""

# RANK keeps every edit tied with the k-th one, so that the tie key can decide among them as in the evaluation
TOP = f"""
WITH r AS (
  SELECT s.rev_id, s.model_version, s.score,
         RANK() OVER (PARTITION BY s.model_version ORDER BY s.score DESC) AS place
  FROM edits e JOIN edit_scores s ON s.wiki = e.wiki AND s.rev_id = e.rev_id
  JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
  WHERE e.wiki = ? AND e.event_ts >= ? AND e.event_ts < ? AND NOT {BOT})
SELECT r.rev_id, r.model_version, r.score, l.state FROM r
LEFT JOIN edit_labels l ON l.wiki = ? AND l.rev_id = r.rev_id
WHERE r.place <= ?
"""


def closed_before(now):
    """First day whose outcomes are not all final: its last edit may still be inside its 48-54 hour window."""
    return int((now - acfg.LABEL_CLOSE_S) // acfg.DAY_S)


def top(rows, wiki, k):
    """The k first of the candidate rows (rev_id, score, state) in the evaluation's order."""
    if not rows:
        return []
    ids = [r[0] for r in rows]
    order = np.lexsort((ranking.tie_key(wiki, ids), -np.array([r[1] for r in rows], dtype=float)))
    return [rows[i] for i in order[:k]]


def day(conn, wiki, d, versions):
    """One closed day: per method k, tagged, unknown and precision over the known outcomes."""
    lo, hi = d * acfg.DAY_S, (d + 1) * acfg.DAY_S
    counts = {r[1]: r for r in conn.execute(COUNTS, (wiki, lo, hi))}
    cand = {}
    for rev_id, version, score, state in conn.execute(TOP, (wiki, lo, hi, wiki, ranking.MAX_BUDGET)):
        cand.setdefault(version, []).append((rev_id, score, state))
    out = {"day": d, "methods": {}}
    base = counts.get(versions["baseline"])
    out["eligible"] = base[2] if base else 0
    out["base_rate"] = base[3] / (base[3] + base[4]) if base and base[3] + base[4] else None
    for method, version in versions.items():
        if version not in counts:
            continue
        k = ranking.budget(counts[version][2])
        chosen = top(cand.get(version, []), wiki, k)
        tagged = sum(s == "tag_observed" for *_, s in chosen)
        known = sum(s in ("tag_observed", "tag_not_observed") for *_, s in chosen)
        out["methods"][method] = {"k": k, "tagged": tagged, "unknown": k - known,
                                  "precision": tagged / known if known else None, "top": chosen}
    rule = {r[0] for r in out["methods"].get("baseline", {}).get("top", [])}
    for own in out["methods"].values():
        own["with_rule"] = sum(r[0] in rule for r in own["top"])
    return out


DETAILS = """
SELECT e.wiki, e.rev_id, e.old_rev_id, p.title, d.category, e.event_ts AS at,
       COALESCE(e.len_new, 0) - COALESCE(e.len_old, 0) AS delta
FROM edits e JOIN pages p ON p.page_key = e.page_key JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
WHERE e.wiki = ? AND e.rev_id IN ({})
"""


def rows(conn, wiki, chosen, rule=()):
    """The edits of one top list in review order, for the page: title, account type, size change, outcome."""
    if not chosen:
        return []
    found = {r[1]: r for r in conn.execute(DETAILS.format(",".join("?" * len(chosen))),
                                           (wiki, *[c[0] for c in chosen]))}
    rule = {r[0] for r in rule}
    out = []
    for rank, (rev_id, score, state) in enumerate(chosen, 1):
        e = found.get(rev_id)
        out.append({"rank": rank, "wiki": wiki, "rev_id": rev_id, "old_rev_id": e[2] if e else None,
                    "title": e[3] if e else None, "category": e[4] if e else "-", "delta": e[6] if e else 0,
                    "score": score, "state": state or "waiting", "in_rule": rev_id in rule})
    return out


class Series:
    """The shown days in the shape `charts.lines` draws: oldest first, one period, a missing method has no value."""

    def __init__(self, wiki, days, methods):
        self.days = [d["day"] for d in reversed(days)]
        self.period = dict.fromkeys(self.days, "recent")
        self.by = {(wiki, d["day"]): {"base_rate": d["base_rate"],
                                      "methods": {m: d["methods"].get(m, {"precision": None}) for m in methods}}
                   for d in days}


def summary(days, methods):
    """Mean over the shown days of the daily precision, and of the difference from the baseline on the days where
    both are defined; no interval: the days were not fixed in advance."""
    out = {}
    for m in methods:
        own = [d["methods"][m]["precision"] for d in days if m in d["methods"]]
        own = [p for p in own if p is not None]
        diff = [d["methods"][m]["precision"] - d["methods"]["baseline"]["precision"] for d in days
                if m in d["methods"] and "baseline" in d["methods"]
                and d["methods"][m]["precision"] is not None and d["methods"]["baseline"]["precision"] is not None]
        out[m] = {"days": len(own), "mean": sum(own) / len(own) if own else None,
                  "minus_baseline": None if m == "baseline" or not diff else sum(diff) / len(diff),
                  "days_compared": len(diff)}
    return out


class Check:
    """Closed days are final, so each is computed once per process and kept."""

    def __init__(self, bundle):
        self.bundle, self.kept, self.lock = bundle, {}, threading.Lock()

    def build(self, conn, wiki, now):
        methods = self.bundle.methods
        versions = {m: self.bundle.version(wiki, m) for m in methods}
        first = conn.execute("SELECT MIN(event_ts), MIN(received_ts) FROM edits WHERE wiki = ?", (wiki,)).fetchone()
        end = closed_before(now)
        if first[0] is None:
            return {"days": [], "summary": summary([], methods), "methods": methods,
                    "waiting_from": max(end, int(now // acfg.DAY_S)), "partial_before": None}
        start = max(int(first[0] // acfg.DAY_S), end - DAYS)
        days = []
        for d in range(end - 1, start - 1, -1):
            key = (wiki, d, tuple(versions.values()))
            with self.lock:
                found = self.kept.get(key)
            if found is None:
                found = day(conn, wiki, d, versions)
                with self.lock:
                    self.kept[key] = found
            days.append(found)
        partial = math.floor(first[1] / acfg.DAY_S) if first[1] % acfg.DAY_S else None
        return {"days": days, "summary": summary(days, methods), "methods": methods, "waiting_from": max(end, start),
                "partial_before": partial}
