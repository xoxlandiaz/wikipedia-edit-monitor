"""Results of the supervised models (issue #25) for the results page and the report figure.

`python -m app build-supervised-results` copies the daily numbers and summaries of the two supervised tests from
`data/analysis` into one small JSON file: 15-18 November (second use of these days) and, once it has run, the live days
3-6 December (main test). The file holds counts and shares only, no edit. The tests themselves are not run again.
"""
import json
import logging
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from . import config

log = logging.getLogger(__name__)
FILE = config.HISTORY.parent / "supervised.json"
METHODS = ("baseline", "logistic", "boosting")          # compared; the protocol reports IF and LOF too, not shown here
PERIODS = ("past", "live")                              # 15-18 November (second use), 3-6 December (main test)
DAY_KEYS = ("day", "k", "eligible", "tagged", "unknown", "precision", "base_rate")


class ResultsError(Exception):
    pass


def _number(value):
    """A share, or None where it is not defined (a day whose top k holds no known outcome gives NaN)."""
    return None if value is None or (isinstance(value, float) and math.isnan(value)) else value


def _summary(values):
    p = values["precision"]
    return {"mean": _number(p["mean"]), "ci": [_number(v) for v in p["ci"]], "diff": _number(p["diff"]),
            "diff_ci": [_number(v) for v in p["diff_ci"]], "pr_auc": _number(values["pr_auc"]),
            "verdict": values["verdict"], "robust": values["robust_to_unknown"],
            # all unknown outcomes counted as not tagged (low) and as tagged (high), the same way for every method
            "low": _number(values.get("low", {}).get("mean")), "high": _number(values.get("high", {}).get("mean"))}


def _day(day, methods):
    return {k: _number(day[k]) for k in DAY_KEYS} | {"methods": {
        m: {"precision": _number(d["precision"]), "tagged": d["tagged"], "unknown": d["unknown"]}
        for m, d in methods.items()}}


def build(analysis_dir, target=FILE, now=None):
    from analysis import supervised                     # on the Mac only; the server has no analysis tests
    files = {"past": supervised.PAST["result"], "live": supervised.LIVE["result"]}
    out, target = Path(analysis_dir), Path(target)
    if not (out / supervised.PAST["result"]).is_file():
        raise ResultsError(f"{out / supervised.PAST['result']} is missing: run the supervised secondary test first")
    record = json.loads((out / supervised.RECORD).read_text(encoding="utf-8"))
    payload = {"built_at": (now or datetime.now(timezone.utc)).isoformat(), "frozen_at": record["frozen_at"],
               "models_file_sha256": record["models_file_sha256"], "periods": {}}
    for period in PERIODS:
        name = files[period]
        if not (out / name).is_file():
            continue                                    # the live test runs after 9 December
        result = json.loads((out / name).read_text(encoding="utf-8"))
        if result["models_file_sha256"] != record["models_file_sha256"]:
            raise ResultsError(f"{name} was made with other models than the freeze record names")
        payload["periods"][period] = {
            "evaluated_at": result["evaluated_at"],
            "wikis": {w: {"edits": r["edits"],
                          "days": [_day(d, {m: r["test"][m]["days"][i] for m in METHODS})
                                   for i, d in enumerate(r["test"]["baseline"]["days"])],
                          "summary": {m: _summary(r["test"][m]) for m in METHODS}}
                      for w, r in result["wikis"].items()}}
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    part.write_text(json.dumps(payload, indent=1, default=float, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(part, target)
    return target


class Results:
    """The loaded file, shaped like the history file where the line chart needs it (days, period, by)."""

    def __init__(self, raw):
        self.raw = raw
        self.periods = [p for p in PERIODS if p in raw["periods"]]
        if "past" not in self.periods:
            raise KeyError("past")
        self.by, self.period = {}, {}
        for p in self.periods:
            for wiki in config.WIKIS:
                r = raw["periods"][p]["wikis"][wiki]
                for d in r["days"]:
                    d["k"], d["eligible"], [d["methods"][m]["precision"] for m in METHODS]
                    self.by[wiki, d["day"]], self.period[d["day"]] = d, p
                for m in METHODS:
                    s = r["summary"][m]
                    s["mean"], s["ci"][1], s["verdict"], s["robust"]
        self.days = sorted(self.period)
        if set(self.by) != {(w, d) for w in config.WIKIS for d in self.days}:
            raise KeyError("days")

    def summary(self, period, wiki):
        return self.raw["periods"][period]["wikis"][wiki]["summary"]


def load(path=None):
    """The file, or None if it is not there; a damaged file is logged and switched off, never stops the application."""
    path = Path(path or FILE)
    if not path.is_file():
        return None
    try:
        return Results(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
        log.error("%s is damaged (%s); the supervised part of the results page is switched off", path, exc)
        return None
