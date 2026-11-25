"""Historical days in the application: how the frozen models ranked days they had never seen, with the outcomes.

`python -m app build-history` writes one JSON file from `data/analysis` and the assessed database (read-only). The
rankings are made again with the frozen models and must give the recorded hashes and counts. The file holds the daily
top lists of 9-14 November (additional check) and 15-18 November (test), without editor names, identifiers or comments.
An edit with an unknown outcome mostly belongs to a page that was deleted since; its title is left out.
"""
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import joblib

from analysis import db as analysis_db
from analysis import q2, q2_design, ranking, split, unseen

from . import config
from .signs import signs

PERIODS = (("unseen", "gap", unseen.TABLE, unseen.RANKING, unseen.RESULT),
           ("test", "test", "features_through_test.sqlite", q2.RANKING, q2.RESULT))
FIRST_VIEW = ("enwiki", "baseline")         # fixed in docs/unseen_days_protocol.md: first unseen day, not chosen by result
STATES = ("tag_observed", "tag_not_observed", "unknown")


log = logging.getLogger(__name__)


class HistoryError(Exception):
    pass


def _json(path):
    if not path.is_file():
        raise HistoryError(f"{path} is missing; see analysis/README.md")
    return json.loads(path.read_text(encoding="utf-8"))


def _summary(values):
    keep = ("mean", "ci", "diff", "diff_ci")
    return {"precision": {k: values["precision"][k] for k in keep}, "tie_averaged": values["tie_averaged"]["mean"],
            "pr_auc": values["pr_auc"], "verdict": values["verdict"], "robust": values["robust_to_unknown"]}


def _check(wiki, method, ranked, state, hashes, recorded):
    if q2.top_hash(ranked) != hashes[wiki][method]:
        raise HistoryError(f"{wiki} {method}: the rankings differ from the recorded ones")
    days = ranking.daily(ranked, state)
    for now, then in zip(days.to_dict("records"), recorded["days"], strict=True):
        if any(now[c] != then[c] for c in ("day", "k", "eligible", "tagged", "unknown")):
            raise HistoryError(f"{wiki} {method}: the outcomes differ from the recorded ones")
    return days


def build(conn, analysis_dir, target, now=None):
    out, target = Path(analysis_dir), Path(target)
    record = _json(out / q2.RECORD)
    q2.check_record(out, record)
    models = joblib.load(out / q2.MODELS)
    days, summary, edits = [], {}, {}
    for period, part, table, hash_file, result_file in PERIODS:
        hashes, result = _json(out / hash_file)["top_sha256"], _json(out / result_file)
        summary[period] = {"evaluated_at": result["evaluated_at"], "wikis": {}}
        for wiki in config.WIKIS:
            frame = (unseen.load(out, wiki) if period == "unseen" else q2_design.load(out / table, wiki, part))
            # the outcomes of both periods were evaluated before; they are shown here, not evaluated again
            state = q2.outcomes(conn, wiki, part, final_evaluation=True)[0]
            params = record["wikis"][wiki]["chosen"]["baseline"]["params"]
            values = result["wikis"][wiki][period]
            summary[period]["wikis"][wiki] = {
                "edits": result["wikis"][wiki]["edits"], "methods": {m: _summary(values[m]) for m in config.METHODS},
                "seeds": {m: [[v["precision"]["mean"], v["verdict"]] for n, v in values.items()
                              if n == m or n.startswith(f"{m}_seed_")] for m in ("iforest", "lof")}}
            ranked = {m: ranking.rank(wiki, frame["rev_id"], frame["event_ts"], models[wiki][m].score(frame))
                      for m in config.METHODS}
            daily = {m: _check(wiki, m, r, state, hashes, values[m]) for m, r in ranked.items()}
            rows = frame.set_index("rev_id")
            known = frame["rev_id"].map(state).groupby(ranking.day_of(frame["event_ts"])).value_counts()
            for d in daily["baseline"].to_dict("records"):
                day, methods = int(d["day"]), {}
                for m, r in ranked.items():
                    top = r[(r["day"] == day) & (r["rank"] <= r["k"])]
                    own = daily[m].set_index("day").loc[day]
                    methods[m] = {"tagged": int(own["tagged"]), "unknown": int(own["unknown"]),
                                  "precision": float(own["precision"]),
                                  "top": [[int(a), round(float(s), 4)] for a, s in zip(top["rev_id"], top["score"])]}
                    if m == "baseline" and any(sum(p for _, p in signs(_values(rows.loc[a]), params)) != s
                                               for a, s in zip(top["rev_id"], top["score"])):
                        raise HistoryError("the warning signs do not add up to the baseline score")
                    for rev in top["rev_id"]:
                        edits.setdefault(wiki, {})[int(rev)] = (rows.loc[rev], state[rev], params)
                days.append({"day": day, "wiki": wiki, "period": period, "eligible": int(d["eligible"]), "k": int(d["k"]),
                             "base_rate": float(d["base_rate"]),
                             "outcomes": {s: int(known.get((day, s), 0)) for s in STATES}, "methods": methods})
    payload = {
        "built_at": (now or datetime.now(timezone.utc)).isoformat(), "frozen_at": record["frozen_at"],
        "settings_final_at": record["available_at"], "models_file_sha256": record["models_file_sha256"],
        "dataset_sha256": record["dataset_sha256"], "summary": summary, "days": days,
        "split": {p.name: [p.start, p.end] for p in split.PARTS.values()},
        "edits": {w: {str(r): _edit(conn, w, r, *v) for r, v in sorted(found.items())} for w, found in edits.items()}}
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    part.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=float), encoding="utf-8")
    os.replace(part, target)
    return target


def _values(row):
    """What the warning signs need, with a missing share of tagged edits as None."""
    prior = row["prior_tag_share"]
    return {**{c: row[c] for c in ("editor_category", "edits_7d", "size_rel", "empty_comment")},
            "prior_tag_share": None if prior != prior else prior}


def _edit(conn, wiki, rev, row, state, params):
    e = conn.execute("SELECT e.old_rev_id, p.title, e.edit_type FROM edits e JOIN pages p ON p.page_key = e.page_key "
                     "WHERE e.wiki = ? AND e.rev_id = ?", (wiki, rev)).fetchone()
    return {"old": e["old_rev_id"], "title": None if state == "unknown" else e["title"], "new": int(e["edit_type"] == "new"),
            "category": row["editor_category"], "delta": int(row["size_delta"]), "at": float(row["event_ts"]),
            "signs": "".join(str(int(p)) for _, p in signs(_values(row), params)), "state": STATES.index(state)}


class History:
    """The loaded file with the few questions the pages ask."""

    def __init__(self, raw):
        self.raw = raw
        self.summary = raw["summary"]
        self.by = {(d["wiki"], d["day"]): d for d in raw["days"]}
        self.days = sorted({d["day"] for d in raw["days"]})
        self.period = {d["day"]: d["period"] for d in raw["days"]}
        # everything the pages read, so that a damaged file is noticed when it is loaded and not on a page
        if set(self.by) != {(w, d) for w in config.WIKIS for d in self.days} or set(self.period.values()) != {"unseen", "test"}:
            raise KeyError("days")
        for (wiki, day), d in self.by.items():
            d["k"], d["eligible"], d["base_rate"], [d["outcomes"][s] for s in STATES]
            for m in config.METHODS:
                own, s = d["methods"][m], self.summary[d["period"]]["wikis"][wiki]["methods"][m]
                own["tagged"], own["unknown"], own["precision"], s["precision"]["mean"], s["precision"]["ci"], s["verdict"], s["robust"]
                if len(self.top(wiki, day, m)) != d["k"]:
                    raise KeyError("top")
            [self.summary[d["period"]]["wikis"][wiki]["seeds"][m] for m in ("iforest", "lof")]
        [self.summary[p]["evaluated_at"] for p in ("unseen", "test")], raw["frozen_at"], [raw["split"][p] for p in split.PARTS]

    def top(self, wiki, day, method):
        found = []
        for i, (rev, score) in enumerate(self.by[wiki, day]["methods"][method]["top"], 1):
            e = self.raw["edits"][wiki][str(rev)]
            found.append({"rank": i, "wiki": wiki, "rev_id": rev, "old_rev_id": e["old"], "title": e["title"],
                          "is_new": bool(e["new"]), "category": e["category"], "delta": e["delta"], "at": e["at"],
                          "signs": e["signs"], "state": STATES[e["state"]], "score": score})
        return found


def load(path=None):
    """The history file, or None if it is not there (the pages then say so)."""
    path = Path(path or config.HISTORY)
    if not path.is_file():
        return None
    try:
        return History(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise HistoryError(f"{path} is damaged") from exc


def load_or_none(path=None):
    """For the running application: the model check is optional, a damaged file must not stop the collector."""
    try:
        return load(path)
    except (HistoryError, OSError, RecursionError) as exc:
        log.error("%s; the model check page is switched off", exc)
        return None


def open_assessed(path=None):
    """The assessed database, read-only and verified; used only to build the file."""
    path = analysis_db.resolve_path(path)
    analysis_db.verify(path)
    return analysis_db.open_readonly(path)
