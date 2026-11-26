"""Exploration of the collected data, and the inputs of the figures that need the database. python -m analysis.explore

Descriptive only. Written on 2026-11-26, after Q1-Q3 were run, so it informed none of them; the exploration before
modelling was the audit of 24 Nov (`data/analysis/audit.md`). Nothing is fitted, tuned or chosen here: the Q1
profiles and shares use the frozen Q1 models, the anomaly timeline the stored test scores of Q2. Reading the test
outcomes again is presentation only, and the code checks that the numbers equal the stored test results.
Every number is per wiki; the wikis are never pooled. The SQL is in `analysis/queries/`, one file per question.
"""
import argparse
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy import sparse, stats

from . import config, db, editor_days, labels, q1, q2, q3, split

QUERIES = Path(__file__).parent / "queries"
START, END = split.TRAIN.start, split.TEST.end          # the 27 complete days, as in Q3
SEED, DRAWS = 20261129, 1000
BURST_ALPHA = 0.05                                      # per wiki, divided by the number of hours
TIMELINE_METHOD = "iforest"
CURVE_POINTS = 201
ACTIVITY = ((1, 1), (2, 9), (10, 99), (100, None))      # edits of an editor in the period
CORRELATED = ("log_added", "log_removed", "minor", "empty", "new", "temporary", "tagged")
WEEKDAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")


def query(conn, name, **params):
    """Run analysis/queries/<name>.sql with named parameters; unused parameters are ignored."""
    cursor = conn.execute((QUERIES / f"{name}.sql").read_text(encoding="utf-8"), params)
    return pd.DataFrame([tuple(r) for r in cursor.fetchall()], columns=[c[0] for c in cursor.description])


def collection(conn):
    """Edits and label states per day, gaps, and the collector's uptime on each complete day."""
    daily = query(conn, "daily_collection", late_s=config.LATE_RECEIPT_S)
    gaps = query(conn, "collection_gaps")
    down = gaps[gaps["kind"] == "collector_downtime"]
    uptime = {}
    for start in np.arange(START, END, config.DAY_S):
        lost = (np.minimum(down["gap_end_ts"], start + config.DAY_S) - np.maximum(down["gap_start_ts"], start)).clip(lower=0)
        uptime[pd.Timestamp(start, unit="s").strftime("%Y-%m-%d")] = 1 - float(lost.sum()) / config.DAY_S
    kinds = {k: {"count": int(len(g)), "seconds": float(g["seconds"].sum()), "longest_s": float(g["seconds"].max())}
             for k, g in gaps.groupby("kind")}
    return {"daily": {w: g.drop(columns="wiki").to_dict("records") for w, g in daily.groupby("wiki")},
            "gaps": kinds, "downtime": down[["gap_start_ts", "gap_end_ts", "seconds"]].to_dict("records"),
            "uptime": uptime}


def size_bins(sizes):
    """Signed quarter-decade bins of the size change: 0 stays 0, +-1 is bin +-1, |d| in [10^(i/4), 10^((i+1)/4))."""
    magnitude = np.floor(4 * np.log10(np.maximum(np.abs(sizes), 1))).astype(int) + 1
    return np.where(sizes == 0, 0, np.sign(sizes) * magnitude)


def weighted_moments(values, weights):
    n = weights.sum()
    mean = (values * weights).sum() / n
    var = (weights * (values - mean) ** 2).sum() / n
    skew = (weights * (values - mean) ** 3).sum() / n / var ** 1.5 if var > 0 else 0.0
    return float(mean), float(skew)


def weighted_quantile(values, weights, q):
    order = np.argsort(values)
    cumulative = np.cumsum(weights[order])
    return float(values[order][np.searchsorted(cumulative, q * cumulative[-1])])


def sizes(conn, wiki):
    """Distribution of the size change by label state, from the exact counts of each byte change."""
    frame = query(conn, "size_change", wiki=wiki, start=START, end=END)
    frame["bin"] = size_bins(frame["delta"].to_numpy())
    by_bin = frame.pivot_table(index="bin", columns="state", values="edits", aggfunc="sum", fill_value=0)
    summary = {}
    for state, g in frame.groupby("state"):
        values, weights = g["delta"].to_numpy(float), g["edits"].to_numpy(float)
        mean, skew = weighted_moments(values, weights)
        summary[state] = {"edits": int(weights.sum()), "mean": mean, "skewness": skew,
                          "median": weighted_quantile(values, weights, 0.5),
                          "p05": weighted_quantile(values, weights, 0.05), "p95": weighted_quantile(values, weights, 0.95),
                          "zero_share": float(weights[values == 0].sum() / weights.sum()),
                          "removal_share": float(weights[values < 0].sum() / weights.sum())}
    return {"bins": [{"bin": int(b), **{s: int(v) for s, v in row.items()}} for b, row in by_bin.iterrows()],
            "summary": summary}


def lorenz(counts, points=CURVE_POINTS):
    """Cumulative share of edits against cumulative share of units, least active first; and the Gini coefficient."""
    c = np.sort(np.asarray(counts, float))
    share = np.concatenate([[0.0], np.cumsum(c) / c.sum()])
    units = np.linspace(0, 1, len(share))
    at = np.linspace(0, 1, points)
    gini = 1 - float(np.sum((share[1:] + share[:-1]) / len(c)))
    return {"units": at.tolist(), "edits": np.interp(at, units, share).tolist(), "gini": gini}


def concentration(conn, wiki, name):
    frame = query(conn, name, wiki=wiki, start=START, end=END)
    counts = frame["edits"].to_numpy()
    top = np.sort(counts)[::-1]
    one_percent = max(1, math.ceil(0.01 * len(top)))
    groups = []
    for low, high in ACTIVITY:
        g = frame[(frame["edits"] >= low) & ((frame["edits"] <= high) if high else True)]
        groups.append({"low": low, "high": high, "units": int(len(g)), "edits": int(g["edits"].sum()),
                       "tagged": int(g["tagged"].sum()), "definite": int(g["definite"].sum())})
    return {"units": int(len(counts)), "edits": int(counts.sum()), "median": float(np.median(counts)),
            "single_share": float((counts == 1).mean()), "top1_share": float(top[:one_percent].sum() / counts.sum()),
            "lorenz": lorenz(counts), "by_activity": groups}


def hour_weekday(conn, wiki):
    frame = query(conn, "hour_weekday", wiki=wiki, start=START, end=END)
    grid = np.zeros((7, 24), int)
    grid[frame["weekday"], frame["hour"]] = frame["edits"]
    return grid.tolist()


def correlations(conn, wiki):
    """Pearson correlations of the Q3 characteristics and the tag (point-biserial for 0/1 columns), definite outcomes."""
    frame = q3.load(conn, wiki)
    frame = frame[frame["state"] != "unknown"]
    matrix = frame[list(CORRELATED)].astype(float).corr(method="pearson")
    return {"columns": list(CORRELATED), "matrix": matrix.round(4).to_numpy().tolist(), "edits": int(len(frame))}


def explore(conn, wiki):
    return {"hour_weekday": hour_weekday(conn, wiki),
            "categories": query(conn, "categories", wiki=wiki, start=START, end=END).to_dict("records"),
            "sizes": sizes(conn, wiki),
            "editors": concentration(conn, wiki, "editor_activity"),
            "pages": concentration(conn, wiki, "page_activity"),
            "receipt_delay": query(conn, "receipt_delay", wiki=wiki).to_dict("records"),
            "label_checks": query(conn, "label_checks", wiki=wiki).to_dict("records"),
            "correlations": correlations(conn, wiki)}


# Q1: profiles and shares from the frozen models

TRAITS = {"log_edits": "many edits", "page_spread": "many pages", "log_size": "large changes", "removal_share": "removals",
          "new_share": "new pages", "minor_share": "minor edits", "empty_share": "no summaries"}


def describe(z, features=editor_days.FEATURES):
    """Short name of a cluster: its most raised feature if it lies at least 0.8 training SD above the mean."""
    top = int(np.argmax(z))
    if z[top] >= 0.8:
        return TRAITS[features[top]]
    return "few edits" if z[features.index("log_edits")] < 0 else "mixed"


def frozen_q1(out):
    record = json.loads((out / "q1.json").read_text(encoding="utf-8"))
    if db.sha256(out / "q1_models.joblib") != record["models_file_sha256"]:
        raise SystemExit("q1_models.joblib is not the frozen file")
    return joblib.load(out / "q1_models.joblib")


def profiles(conn, wiki, models):
    """Training means of the seven features per cluster, and the same in training standard deviations from the mean."""
    train = editor_days.editor_days(editor_days.load_edits(conn, wiki, "train"))
    features = list(editor_days.FEATURES)
    mean, sd = train[features].mean(), train[features].std(ddof=0)
    out = {}
    for name, p in q1.profiles(train, models).items():
        out[name] = {"clusters": [int(c) for c in p.index], "features": features,
                     "share_of_days": p["share_of_days"].tolist(), "edits": p["edits"].tolist(),
                     "temporary": p["temporary"].tolist(), "values": p[features].to_numpy().tolist(),
                     "z": ((p[features] - mean) / sd).to_numpy().tolist()}
        out[name]["names"] = [describe(z) for z in out[name]["z"]]
    return out


def editor_bootstrap(editor, group, tagged, groups, draws=DRAWS, seed=SEED):
    """Tagged share per group with a 95 % interval from resampling whole editors with replacement."""
    editors = int(editor.max()) + 1
    shape = (editors, groups)
    n = sparse.csr_matrix((np.ones(len(editor)), (editor, group)), shape=shape)
    t = sparse.csr_matrix((tagged.astype(float), (editor, group)), shape=shape)
    rng, shares = np.random.default_rng(seed), np.empty((draws, groups))
    for i in range(draws):
        w = np.bincount(rng.integers(0, editors, editors), minlength=editors).astype(float)
        with np.errstate(invalid="ignore", divide="ignore"):
            shares[i] = (t.T @ w) / (n.T @ w)
    point = np.asarray(t.sum(axis=0)).ravel() / np.asarray(n.sum(axis=0)).ravel()
    return point, np.nanpercentile(shares, [2.5, 97.5], axis=0).T


def q1_shares(conn, wiki, models, stored, profile, groupings=("baseline", "kmeans")):
    """Test-day tag share per baseline group and cluster (definite outcomes); must equal q1_test.json."""
    edits = editor_days.load_edits(conn, wiki, "test")
    days = editor_days.editor_days(edits)
    frame, _ = q1.outcome_frame(conn, wiki, "test", edits, days, models, final_evaluation=True)
    frame = frame[frame["state"] != "unknown"]
    editor = pd.factorize(frame["editor_id"])[0]
    tagged = (frame["state"] == "tag_observed").to_numpy()
    names = {"baseline": sorted(days["category"].unique()),
             **{g: [f"{c}: {n}" for c, n in zip(p["clusters"], p["names"], strict=True)] for g, p in profile.items()}}
    out = {}
    for g in groupings:
        group = frame[f"g_{g}"].to_numpy().astype(int)
        point, ci = editor_bootstrap(editor, group, tagged, int(group.max()) + 1)
        rows = []
        for i in np.unique(group):
            rows.append({"group": int(i), "name": names[g][i],
                         "edits": int((group == i).sum()), "share": float(point[i]), "ci": ci[i].tolist()})
        expected = {s["group"]: (s["edits"], s["tag_pct"]) for s in stored[g]["shares"]}
        if {r["group"]: (r["edits"], round(100 * r["share"], 2)) for r in rows} != expected:
            raise AssertionError(f"{wiki} {g}: the shares differ from q1_test.json")
        out[g] = rows
    return out


# Q2: anomaly timeline from the stored test scores

def timeline(conn, out, wiki, ranking, stored, method=TIMELINE_METHOD, alpha=BURST_ALPHA):
    """Edits in the method's daily top k per UTC hour of the test days, against the number expected if they were spread
    like all eligible edits of that day. A burst is an hour with a Poisson upper tail below alpha / hours; descriptive."""
    scores = out / q2.SCORES
    if db.sha256(scores) != ranking["scores_file_sha256"]:
        raise SystemExit(f"{scores} is not the file written by the test evaluation")
    with closing(sqlite3.connect(f"{scores.resolve().as_uri()}?mode=ro&immutable=1", uri=True)) as s:
        versions = s.execute("SELECT model_version FROM models WHERE wiki = ? AND model_version LIKE ?",
                             (wiki, f"q2-{wiki}-{method}-%")).fetchall()
        if len(versions) != 1:
            raise AssertionError(f"{wiki}: expected one {method} model in {scores.name}, found {len(versions)}")
        version, = versions[0]
        frame = pd.DataFrame(s.execute("SELECT rev_id, day, rank, k FROM edit_scores WHERE model_version = ?",
                                       (version,)).fetchall(), columns=["rev_id", "day", "rank", "k"])
    rows = pd.DataFrame([tuple(r)[:3] for r in labels.read_labels(conn, wiki, "test", final_evaluation=True)],
                        columns=["rev_id", "event_ts", "state"])
    who = pd.DataFrame(map(tuple, conn.execute("SELECT rev_id, editor_id FROM edits WHERE wiki = ? AND event_ts >= ? AND "
                                               "event_ts < ?", (wiki, split.TEST.start, split.TEST.end))),
                       columns=["rev_id", "editor_id"])
    frame = frame.merge(rows, on="rev_id", how="left", validate="one_to_one").merge(
        who, on="rev_id", how="left", validate="one_to_one")
    if frame["state"].isna().any():
        raise AssertionError("every scored test edit needs a label row")
    frame["hour"] = (frame["event_ts"] // 3600).astype(int)
    frame["flagged"] = frame["rank"] <= frame["k"]
    top = frame[frame["flagged"]]
    if sorted(frame["day"].unique()) != sorted(d["day"] for d in stored["days"]):
        raise AssertionError(f"{wiki}: the scored days differ from q2_test.json")
    for d in stored["days"]:
        day = top[top["day"] == d["day"]]
        tagged, unknown = (day["state"] == "tag_observed").sum(), (day["state"] == "unknown").sum()
        if ((frame["day"] == d["day"]).sum(), tagged, unknown) != (d["eligible"], d["tagged"], d["unknown"]) or not \
                math.isclose(tagged / (len(day) - unknown), d["precision"]):
            raise AssertionError(f"{wiki} day {d['day']}: the top k differs from q2_test.json")
    hours = frame.groupby("hour").agg(day=("day", "first"), edits=("rev_id", "size"), flagged=("flagged", "sum"))
    hours["tagged"] = top.groupby("hour")["state"].apply(lambda s: (s == "tag_observed").sum())
    hours["unknown"] = top.groupby("hour")["state"].apply(lambda s: (s == "unknown").sum())
    hours["editors"] = top.groupby("hour")["editor_id"].nunique()
    hours = hours.fillna(0)
    per_day = frame.groupby("day").agg(edits=("rev_id", "size"), k=("k", "first"))
    hours["expected"] = per_day.loc[hours["day"], "k"].to_numpy() * hours["edits"] / per_day.loc[hours["day"], "edits"].to_numpy()
    hours["p"] = stats.poisson.sf(hours["flagged"] - 1, hours["expected"])
    hours["burst"] = hours["p"] < alpha / len(hours)
    hours = hours.reset_index()
    return {"method": method, "alpha": alpha, "hours": [
        {"hour_ts": int(r.hour) * 3600, "edits": int(r.edits), "flagged": int(r.flagged), "tagged": int(r.tagged),
         "unknown": int(r.unknown), "editors": int(r.editors), "expected": float(r.expected), "p": float(r.p), "burst": bool(r.burst)}
        for r in hours.itertuples()]}


# report

def pct(x, digits=1):
    return f"{100 * x:.{digits}f} %"


def markdown(record):
    c = record["collection"]
    lines = ["# Exploration of the collected data", "",
             "Generated by `python -m analysis.explore`. Human edits of the 27 complete days (23 Oct - 18 Nov 2026) unless a",
             "table says otherwise; each wiki apart. SQL in `analysis/queries/`.", "",
             "## Collection (Q-E1, Q-E2)", "",
             "| gap kind | count | total | longest |", "|---|---|---|---|"]
    for k, g in c["gaps"].items():
        lines.append(f"| {k} | {g['count']} | {g['seconds'] / 60:.1f} min | {g['longest_s'] / 60:.1f} min |")
    low = min(c["uptime"], key=c["uptime"].get)
    lines += ["", f"Lowest daily uptime of the collector: {pct(c['uptime'][low], 2)} on {low}; every other complete day "
              f"{pct(min(v for d, v in c['uptime'].items() if d != low), 2)} or more.", ""]
    for wiki, r in record["wikis"].items():
        daily = pd.DataFrame(c["daily"][wiki])
        full = daily[(daily["day"] >= "2026-10-23") & (daily["day"] <= "2026-11-18")]
        lines += [f"## {wiki}", "", "### Volume and labels per day (Q-E1)", "",
                  "| | min | median | max |", "|---|---|---|---|"]
        for col, name in (("human", "human edits"), ("bot", "bot edits"), ("late", "late edits (all, bots too)")):
            lines.append(f"| {name} per day | {full[col].min():,} | {full[col].median():,.0f} | {full[col].max():,} |")
        tag = full["tag_observed"] / full["human"]
        unk = full["unknown"] / full["human"]
        lines += [f"| tagged share of human edits | {pct(tag.min(), 2)} | {pct(tag.median(), 2)} | {pct(tag.max(), 2)} |",
                  f"| unknown share of human edits | {pct(unk.min(), 2)} | {pct(unk.median(), 2)} | {pct(unk.max(), 2)} "
                  f"({full.loc[unk.idxmax(), 'day']}) |", "",
                  "### Account categories (Q-E4)", "",
                  "| category | edits | share | editors | edits per editor | tagged share (definite) |", "|---|---|---|---|---|---|"]
        total = sum(x["edits"] for x in r["categories"])
        for x in r["categories"]:
            lines.append(f"| {x['category']} | {x['edits']:,} | {pct(x['edits'] / total)} | {x['editors']:,} | "
                         f"{x['edits'] / x['editors']:.1f} | {pct(x['tagged'] / x['definite'], 2)} |")
        lines += ["", "### Size change in bytes (Q-E5)", "",
                  "| label | edits | median | 5 % | 95 % | mean | skewness | no change | removals |", "|---|---|---|---|---|---|---|---|---|"]
        for state, s in r["sizes"]["summary"].items():
            lines.append(f"| {state} | {s['edits']:,} | {s['median']:+.0f} | {s['p05']:+.0f} | {s['p95']:+.0f} | {s['mean']:+.0f} | "
                         f"{s['skewness']:.1f} | {pct(s['zero_share'])} | {pct(s['removal_share'])} |")
        lines += ["", "### Concentration (Q-E6, Q-E7)", "",
                  "| unit | count | median edits | with one edit | edits by the top 1 % | Gini |", "|---|---|---|---|---|---|"]
        for unit in ("editors", "pages"):
            x = r[unit]
            lines.append(f"| {unit} | {x['units']:,} | {x['median']:.0f} | {pct(x['single_share'])} | {pct(x['top1_share'])} | "
                         f"{x['lorenz']['gini']:.3f} |")
        lines += ["", "Tagged share of definite edits by the editor's number of edits in the period:", "",
                  "| edits of the editor | editors | edits | tagged share |", "|---|---|---|---|"]
        for g in r["editors"]["by_activity"]:
            span = f"{g['low']}" if g["low"] == g["high"] else f"{g['low']}-{g['high']}" if g["high"] else f"{g['low']} or more"
            lines.append(f"| {span} | {g['units']:,} | {g['edits']:,} | {pct(g['tagged'] / g['definite'], 2) if g['definite'] else '-'} |")
        lines += ["", "### Receipt delay, all edits of the wiki (Q-E8)", "", "| delay | edits | longest |", "|---|---|---|"]
        for x in r["receipt_delay"]:
            lines.append(f"| {x['delay']} | {x['edits']:,} | {x['longest_s'] / 60:.1f} min |")
        lines += ["", "### Label checks, all edits of the wiki (Q-E9)", "",
                  "| state | reason | edits | age (h): min - mean - max |", "|---|---|---|---|"]
        for x in r["label_checks"]:
            age = "-" if pd.isna(x["min_age_h"]) else f"{x['min_age_h']:.2f} - {x['mean_age_h']:.2f} - {x['max_age_h']:.2f}"
            lines.append(f"| {x['state']} | {x['reason'] or '-'} | {x['edits']:,} | {age} |")
        k = r["correlations"]
        lines += ["", f"### Pearson correlations of the Q3 characteristics, {k['edits']:,} definite edits", "",
                  "| | " + " | ".join(k["columns"]) + " |", "|---" * (len(k["columns"]) + 1) + "|"]
        for name, row in zip(k["columns"], k["matrix"], strict=True):
            lines.append(f"| {name} | " + " | ".join(f"{v:+.2f}" for v in row) + " |")
        t = r["timeline"]
        bursts = [h for h in t["hours"] if h["burst"]]
        lines += ["", f"### Anomaly timeline of the test days ({t['method']})", "",
                  f"{len(bursts)} of {len(t['hours'])} hours are bursts (Poisson upper tail below {t['alpha']} / "
                  f"{len(t['hours'])}).", ""]
        if bursts:
            lines += ["| hour (UTC) | edits | in the top k | expected | tagged | unknown | editors in the top k |",
                      "|---|---|---|---|---|---|---|"]
            for h in bursts:
                lines.append(f"| {pd.Timestamp(h['hour_ts'], unit='s'):%d %b %H:00} | {h['edits']:,} | {h['flagged']} | "
                             f"{h['expected']:.1f} | {h['tagged']} | {h['unknown']} | {h['editors']} |")
        lines += ["", "### Q1 test-day tag share with editor-bootstrap intervals", "",
                  "| grouping | group | edits | tagged share (95 % CI) |", "|---|---|---|---|"]
        for g, rows in r["q1_shares"].items():
            for x in rows:
                lines.append(f"| {g} | {x['name']} | {x['edits']:,} | {pct(x['share'], 2)} ({pct(x['ci'][0], 2)} - "
                             f"{pct(x['ci'][1], 2)}) |")
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.explore")
    parser.add_argument("--db", help=f"assessed database (default: ${config.DB_ENV})")
    parser.add_argument("--out", default=config.OUTPUT_DIR)
    args = parser.parse_args(argv)
    path = db.resolve_path(args.db)
    dataset = db.verify(path)
    conn, out = db.open_readonly(path), Path(args.out)
    models = frozen_q1(out)
    q1_test = json.loads((out / "q1_test.json").read_text(encoding="utf-8"))
    q2_test = json.loads((out / q2.RESULT).read_text(encoding="utf-8"))
    ranking = json.loads((out / q2.RANKING).read_text(encoding="utf-8"))
    record = {"made_at": q2.now(), "dataset_sha256": dataset, "versions": q1.versions(), "period": [START, END],
              "seed": SEED, "draws": DRAWS, "source_sha256": db.sha256(__file__),
              "queries_sha256": {p.name: db.sha256(p) for p in sorted(QUERIES.glob("*.sql"))},
              "collection": collection(conn), "wikis": {}}
    for wiki in config.WIKIS:
        print(wiki, flush=True)
        r = explore(conn, wiki)
        r["q1_profiles"] = profiles(conn, wiki, models[wiki])
        r["q1_shares"] = q1_shares(conn, wiki, models[wiki], q1_test["wikis"][wiki]["test"]["groups"], r["q1_profiles"])
        r["timeline"] = timeline(conn, out, wiki, ranking, q2_test["wikis"][wiki]["test"][TIMELINE_METHOD])
        record["wikis"][wiki] = r
    out.mkdir(parents=True, exist_ok=True)
    (out / "explore.json").write_text(json.dumps(record, indent=1, default=float), encoding="utf-8")
    (out / "explore.md").write_text(markdown(record), encoding="utf-8")
    print(out / "explore.md")


if __name__ == "__main__":
    main()
