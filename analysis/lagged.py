"""The editor's cluster of the latest completed day, as known at t_r (approved scope, section 3).

Reference day: the UTC day of min(event_ts, t_r). The lagged day is the latest day before it on which
the editor has an edit (no bot flag) received before t_r; its summary uses only such edits, and 22 Oct
is never used because collection began during that day. Editors without such a day get `no_history`.

Which model names the cluster:

* training days: K-means refitted for each day on the editor-days before it, from edits received and
  bot groups recorded before that day began;
* later days: the frozen Q1 K-means model, from the moment its last input was known (`ready`). Some
  training edits arrive seconds after 2 Nov 00:00; until then the refit for 2 Nov is used.

Refits number their clusters arbitrarily. Each is matched to the refit before it (largest overlap on
its own inputs), and the frozen model to the last refit, so a stored number never depends on later rows.
The numbers therefore differ from the Q1 numbers; `lagged.json` maps them. No label is read here.
Refits are assumed to be available at 00:00:00 of their day (fitting takes seconds and is not modelled).
"""
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment
from sklearn.metrics import adjusted_rand_score

from . import clustering as cl
from . import config, db, editor_days, q1, split

NO_HISTORY = "no_history"
X = q1.X
FIRST_DAY = int(split.TRAIN.start // config.DAY_S)          # first complete collection day
FROZEN_FROM = int(split.VALIDATION.start // config.DAY_S)
MODELS_FILE, RECORD_FILE = "lagged_models.joblib", "lagged.json"


def reference_day(event_ts, t_r):
    return int(min(event_ts, t_r) // config.DAY_S)


@dataclass
class Named:
    """A fitted model with its cluster numbers translated."""
    model: object
    names: np.ndarray

    def assign(self, x):
        return self.names[self.model.assign(x)]


@dataclass
class Models:
    daily: dict       # {wiki: {day: model}}
    frozen: dict      # {wiki: model}
    ready: dict       # {wiki: time at which the last input of the frozen model was known}

    def pick(self, wiki, ref_day, t_r):
        """The model available at t_r, or None before there is one."""
        if ref_day >= FROZEN_FROM and t_r > self.ready[wiki]:
            return self.frozen[wiki]
        return self.daily[wiki].get(min(ref_day, FROZEN_FROM))


matrix = q1.matrix


def training_rows(conn, wiki):
    """Training edits without bot flag, with what is needed to decide when each became known."""
    frame = pd.DataFrame(
        map(tuple, conn.execute(
            "SELECT e.rev_id, e.editor_id, e.page_key, e.event_ts, e.received_ts, e.edit_type = 'new', "
            "e.minor, e.comment_empty, e.len_new - COALESCE(e.len_old, 0), COALESCE(d.groups_bot, 0), "
            "d.resolved_at FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id "
            "WHERE e.wiki = ? AND e.event_ts >= ? AND e.event_ts < ? AND e.bot_flag = 0 ORDER BY e.rev_id",
            (wiki, FIRST_DAY * config.DAY_S, FROZEN_FROM * config.DAY_S))),
        columns=["rev_id", "editor_id", "page_key", "event_ts", "received_ts", "new", "minor", "empty",
                 "delta", "groups_bot", "resolved_at"])
    frame["resolved_at"] = frame["resolved_at"].astype(float)
    frame["day"] = (frame["event_ts"] // config.DAY_S).astype("int64")
    frame["category"] = ""              # required by editor_days, not a clustering feature
    return frame


def inputs(rows, day):
    """Editor-days before `day`, as known when `day` began."""
    begins = day * config.DAY_S
    known_bot = (rows["groups_bot"] == 1) & (rows["resolved_at"] < begins)
    return editor_days.editor_days(
        rows[(rows["day"] < day) & (rows["received_ts"] < begins) & ~known_bot])


def frozen_ready(rows):
    """When the last input of the frozen Q1 model was known: a receipt, or a bot group that removed edits."""
    bots = rows["groups_bot"] == 1
    return float(max(rows.loc[~bots, "received_ts"].max(), rows.loc[bots, "resolved_at"].max()
                     if bots.any() else float("-inf")))


def match(new, old, k):
    """names with names[new number] = old number, by largest overlap; and the overlap share."""
    table = np.zeros((k, k))
    np.add.at(table, (new, old), 1)
    r, c = linear_sum_assignment(-table)
    names = np.empty(k, dtype=int)
    names[r] = c
    return names, float(table[r, c].sum() / len(new))


def fit_daily(rows, k, days):
    """{day: Named} in chain numbering, and the inputs of each day. Nothing after a day's start is read."""
    out, used, previous = {}, {}, None
    for day in days:
        x = matrix(inputs(rows, day))
        model = cl.fit_many(x, [("kmeans", k, None)], cl.SEED)["kmeans", k, None]
        names = np.arange(k) if previous is None else match(model.assign(x), previous.assign(x), k)[0]
        out[day] = previous = Named(model, names)
        used[day] = x
    return out, used


def name_frozen(last, frozen, x, k):
    """The frozen model in chain numbers: matched to the last refit on its own training inputs."""
    return Named(frozen, match(frozen.assign(x), last.assign(x), k)[0])


def q1_numbers(named):
    """Q1 number of each stored cluster number."""
    return [int(i) for i in np.argsort(named.names)]


def diagnostics(daily, used, frozen, k):
    out, previous = [], None
    for day, m in daily.items():
        x = used[day]
        mine, final = m.assign(x), frozen.assign(x)
        out.append({
            "day": str(datetime.fromtimestamp(day * config.DAY_S, timezone.utc).date()),
            "editor_days": len(x),
            "same_as_previous": None if previous is None else float((mine == previous.assign(x)).mean()),
            "same_as_frozen": float((mine == final).mean()),
            "ari_with_frozen": float(adjusted_rand_score(mine, final)),
            # would matching straight to the frozen model have given other names?
            "direct_match_agrees": bool((match(mine, final, k)[0] == np.arange(k)).all()),
            "smallest_share": float(np.bincount(mine, minlength=k).min() / len(x))})
        previous = m
    return out


def frozen_q1(out):
    """K-means model and cluster count per wiki from the frozen Q1 record."""
    if not (out / "q1.json").exists():
        raise SystemExit("q1.json is missing: freeze Q1 first")
    record = json.loads((out / "q1.json").read_text(encoding="utf-8"))
    if db.sha256(out / "q1_models.joblib") != record["models_file_sha256"]:
        raise SystemExit("q1_models.joblib is not the frozen file")
    if record["features"] != X:
        raise SystemExit("the frozen Q1 models use other editor-day features")
    models = joblib.load(out / "q1_models.joblib")
    return ({w: models[w]["kmeans"] for w in config.WIKIS},
            {w: record["wikis"][w]["chosen"]["kmeans"]["k"] for w in config.WIKIS}, record)


def fit(conn, out, report=print):
    """Refit the training days, save the models and their record."""
    for name in ("q2.json", "q1_test.json"):
        if (out / name).exists():
            raise SystemExit(f"{name} exists: the lagged-cluster models are frozen")
    frozen, ks, q1_record = frozen_q1(out)
    models, wikis = Models({}, {}, {}), {}
    for wiki in config.WIKIS:
        rows, k = training_rows(conn, wiki), ks[wiki]
        daily, used = fit_daily(rows, k, range(FIRST_DAY + 1, FROZEN_FROM + 1))
        x = matrix(editor_days.editor_days(editor_days.load_edits(conn, wiki, "train")))
        models.daily[wiki] = daily
        models.frozen[wiki] = name_frozen(daily[FROZEN_FROM], frozen[wiki], x, k)
        models.ready[wiki] = frozen_ready(rows)
        val = matrix(editor_days.editor_days(editor_days.load_edits(conn, wiki, "validation")))
        wikis[wiki] = {
            "k": k, "ready": models.ready[wiki],
            "q1_number_of_cluster": q1_numbers(models.frozen[wiki]),
            "ready_after_midnight_s": models.ready[wiki] - split.VALIDATION.start,
            "last_refit_same_as_frozen_on_validation": float(
                (models.daily[wiki][FROZEN_FROM].assign(val) == models.frozen[wiki].assign(val)).mean()),
            "refits": diagnostics(daily, used, models.frozen[wiki], k)}
        report(f"{wiki}: {len(daily)} refits")
    joblib.dump(models, out / MODELS_FILE)
    record = {"fitted_at": datetime.now(timezone.utc).isoformat(), "dataset_sha256": q1_record["dataset_sha256"],
              "source_files_sha256": q1.file_hashes(), "versions": q1.versions(),
              "availability": "refit of a day: from 00:00:00 UTC of it; frozen model: after `ready`",
              "method": "kmeans", "seed": cl.SEED, "q1_models_file_sha256": q1_record["models_file_sha256"],
              "models_file_sha256": db.sha256(out / MODELS_FILE), "wikis": wikis}
    (out / RECORD_FILE).write_text(json.dumps(record, indent=1), encoding="utf-8")
    return record


def load(out):
    """(models, file hash) after checking them against their record and the frozen Q1 models."""
    out = Path(out)
    if not (out / RECORD_FILE).exists() or not (out / MODELS_FILE).exists():
        raise SystemExit(f"{out / MODELS_FILE} is missing: run `python -m analysis lagged` first")
    record = json.loads((out / RECORD_FILE).read_text(encoding="utf-8"))
    digest = db.sha256(out / MODELS_FILE)
    if digest != record["models_file_sha256"]:
        raise SystemExit(f"{out / MODELS_FILE} does not match {RECORD_FILE}")
    if record["q1_models_file_sha256"] != frozen_q1(out)[2]["models_file_sha256"]:
        raise SystemExit("Q1 was refrozen: run `python -m analysis lagged` again")
    return joblib.load(out / MODELS_FILE), digest


class DaySummary:
    """Running summary of one editor-day (streaming counterpart of `editor_days.editor_days`)."""
    __slots__ = ("n", "pages", "sizes", "removals", "new", "minor", "empty", "cache")

    def __init__(self):
        self.n = self.removals = self.new = self.minor = self.empty = 0
        self.pages, self.sizes, self.cache = set(), [], None

    def add(self, row):
        delta = row["len_new"] - (row["len_old"] or 0)
        self.n += 1
        self.pages.add(row["page_key"])
        self.sizes.append(abs(delta))
        self.removals += delta < 0
        self.new += row["edit_type"] == "new"
        self.minor += row["minor"]
        self.empty += row["comment_empty"]

    def vector(self):
        n = self.n
        return np.array([[np.log(n), len(self.pages) / n, np.log1p(np.median(self.sizes)),
                          self.removals / n, self.new / n, self.minor / n, self.empty / n]])

    def cluster(self, model):
        if self.cache is None or self.cache[0] is not model or self.cache[1] != self.n:
            self.cache = (model, self.n, str(int(model.assign(self.vector())[0])))
        return self.cache[2]


def lagged_cluster(days, models, wiki, event_ts, t_r):
    """Streaming lookup: `days` maps a day to the editor's DaySummary of edits received before t_r."""
    ref = reference_day(event_ts, t_r)
    day = max((d for d in days if d < ref), default=None)
    if day is None:
        return NO_HISTORY, None
    return days[day].cluster(models.pick(wiki, ref, t_r)), ref - day


def lagged_cluster_sql(conn, models, wiki, editor_id, event_ts, t_r):
    """Reference lookup: plain SQL for one edit and the Q1 definition of an editor-day."""
    ref = reference_day(event_ts, t_r)
    where = ("FROM edits WHERE wiki = ? AND editor_id = ? AND received_ts < ? AND bot_flag = 0 "
             "AND event_ts >= ? AND event_ts < ?")
    who = (wiki, editor_id, t_r)
    last = conn.execute(f"SELECT MAX(event_ts) {where}",
                        (*who, FIRST_DAY * config.DAY_S, ref * config.DAY_S)).fetchone()[0]
    if last is None:
        return NO_HISTORY, None
    day = int(last // config.DAY_S)
    frame = pd.DataFrame(
        map(tuple, conn.execute(
            f"SELECT rev_id, editor_id, page_key, edit_type = 'new', minor, comment_empty, "
            f"len_new - COALESCE(len_old, 0) {where}",
            (*who, day * config.DAY_S, (day + 1) * config.DAY_S))),
        columns=["rev_id", "editor_id", "page_key", "new", "minor", "empty", "delta"])
    days = editor_days.editor_days(frame.assign(day=day, category=""))
    return str(int(models.pick(wiki, ref, t_r).assign(matrix(days))[0])), ref - day
