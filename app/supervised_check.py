"""Supervised model check: how the scores that the running application stored at receipt ranked the edits of each
recent day whose outcomes are final, for every method it scores with, the supervised ones included.

Descriptive monitoring of the running database, not a test: the days are not fixed in advance and are looked at as
they close. The frozen test of the supervised models is on the results page. The ranking follows the evaluation:
a day is a UTC day of `event_ts`, bot edits are left out, k = min(100, ceil(5 % of the scored edits)), equal scores
are ordered by the seeded tie key, and an edit with an unknown or missing outcome keeps its place in the top k."""
import json
import logging
import math
import os
import threading
from pathlib import Path

import numpy as np

from analysis import config as acfg
from analysis import ranking

from . import config
from .queries import BOT

DAYS = 14                                     # closed days shown, the latest first
FORMAT = 2                                    # of the file of kept days; another value: computed again
LATE_S = 3600                                 # a score stored later than this after receipt is marked as added later

log = logging.getLogger(__name__)

# One pass over the day's scored human edits: the counts per method, then every edit tied with or above the k-th
# (RANK), so that the tie key can decide among equal scores as in the evaluation.
DAY_ROWS = f"""
WITH x AS (
  SELECT s.rev_id, s.model_version, s.score, l.state, s.scored_at - e.received_ts > {LATE_S} AS late
  FROM edits e JOIN edit_scores s ON s.wiki = e.wiki AND s.rev_id = e.rev_id
  JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
  LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
  WHERE e.wiki = ? AND e.event_ts >= ? AND e.event_ts < ? AND NOT {BOT}),
r AS (SELECT rev_id, model_version, score, state,
             RANK() OVER (PARTITION BY model_version ORDER BY score DESC) AS place FROM x)
SELECT 'n', model_version, COUNT(*), COALESCE(SUM(state = 'tag_observed'), 0),
       COALESCE(SUM(state = 'tag_not_observed'), 0), SUM(state IS NULL), SUM(late) FROM x GROUP BY model_version
UNION ALL
SELECT 't', model_version, rev_id, score, state, NULL, NULL FROM r WHERE place <= ?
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
    """One closed day: per method k, tagged, unknown and precision over the known outcomes. `complete` is false
    while an edit of the day has no outcome row yet (a slow label queue): such a day is not kept."""
    lo, hi = d * acfg.DAY_S, (d + 1) * acfg.DAY_S
    counts, cand = {}, {}
    for kind, version, a, b, c, waiting, late in conn.execute(DAY_ROWS, (wiki, lo, hi, ranking.MAX_BUDGET)):
        if kind == "n":
            counts[version] = (None, version, a, b, c, waiting, late)
        else:
            cand.setdefault(version, []).append((a, b, c))
    out = {"day": d, "methods": {}, "complete": not any(r[5] for r in counts.values())}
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
                                  "precision": tagged / known if known else None, "top": chosen,
                                  "late": counts[version][6]}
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
    """Closed, complete days are final: each is computed once and kept, in memory and, with `path`, in a JSON file
    next to the database, so that a restart does not compute them again. (Computing days in parallel threads was
    measured slower than one after another, so it is not done.)"""

    def __init__(self, bundle, path=None):
        self.bundle, self.lock = bundle, threading.Lock()
        self.db = Path(path) if path else None
        self.file = self.db.with_name(self.db.name + ".check.json") if self.db else None
        self.kept = self._read()

    def _read(self):
        try:
            raw = json.loads(self.file.read_text(encoding="utf-8")) if self.file and self.file.is_file() else {}
            return {k: _from_json(v) for k, v in raw.get("days", {}).items()} if raw.get("format") == FORMAT else {}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("the kept days of the supervised check cannot be read (%s); computing them again", exc)
            return {}

    def _write(self):
        if not self.file:
            return
        try:
            tmp = self.file.with_name(self.file.name + ".tmp")
            with self.lock:
                body = json.dumps({"format": FORMAT, "days": self.kept})
            tmp.write_text(body, encoding="utf-8")
            os.replace(tmp, self.file)
        except OSError as exc:
            log.warning("the kept days of the supervised check cannot be written (%s)", exc)

    def build(self, conn, wiki, now):
        methods = self.bundle.methods
        versions = {m: self.bundle.version(wiki, m) for m in methods}
        first = conn.execute("SELECT MIN(event_ts), MIN(received_ts) FROM edits WHERE wiki = ?", (wiki,)).fetchone()
        end = closed_before(now)
        if first[0] is None:
            return {"days": [], "summary": summary([], methods), "methods": methods,
                    "waiting_from": max(end, int(now // acfg.DAY_S)), "partial_before": None}
        start = max(int(first[0] // acfg.DAY_S), end - DAYS)
        wanted = list(range(end - 1, start - 1, -1))
        key = {d: f"{wiki}|{d}|{','.join(versions.values())}" for d in wanted}
        with self.lock:
            found = {d: self.kept[key[d]] for d in wanted if key[d] in self.kept}
        todo = [d for d in wanted if d not in found]
        if todo:
            fresh = {d: day(conn, wiki, d, versions) for d in todo}
            found.update(fresh)
            keep = {key[d]: v for d, v in fresh.items() if v["complete"]}
            if keep:
                with self.lock:
                    self.kept.update(keep)
                self._write()
        days = [found[d] for d in wanted]
        partial = math.floor(first[1] / acfg.DAY_S) if first[1] % acfg.DAY_S else None
        return {"days": days, "summary": summary(days, methods), "methods": methods, "waiting_from": max(end, start),
                "partial_before": partial}


def _from_json(day_):
    """JSON turns the (rev_id, score, state) tuples of a top list into lists; the page and tests expect tuples."""
    for own in day_["methods"].values():
        own["top"] = [tuple(r) for r in own["top"]]
    return day_


def warm(check, open_conn, clock, stop=None):
    """Compute the missing days of both wikis in the background when the application starts, so that the first
    visitor of the page does not wait for them. A failure is logged; the page then computes the days itself."""
    try:
        conn = open_conn()
        try:
            for wiki in config.WIKIS:
                if stop is not None and stop.is_set():
                    return
                check.build(conn, wiki, clock())
        finally:
            conn.close()
    except Exception:                                      # noqa: BLE001 - only a head start, never fatal
        log.exception("the supervised check could not be prepared in advance")
