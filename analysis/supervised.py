"""Supervised models, an addition to Q2 (issue #25): python -m analysis.supervised [--freeze | --past-test | --live DB]

Rules in docs/supervised_protocol.md, fixed before any fit. The frozen Q1 and Q2 files are not changed: this module
reads their outputs and adds its own. Settings are chosen on the validation days only. Every test ranks and writes
its top lists before it reads an outcome, and runs once.

* main test: live edits of four days after the freeze, from a read-only copy of the live application's database;
* secondary: the Q2 test days 15-18 November, already read once for Q2 (a second use, reported as such).
"""
import argparse
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression

from . import build, config, db, lagged, q1, q2, q2_design, ranking, split
from .classifier import Classifier

SEED = 20261201
METHODS = ("logistic", "boosting")
GRID = {
    "logistic": [dict(C=c, class_weight=w) for c in (0.01, 0.1, 1.0) for w in (None, "balanced")],
    "boosting": [dict(learning_rate=r, max_leaf_nodes=n, l2_regularization=l2)
                 for r in (0.05, 0.1) for n in (15, 63) for l2 in (0.0, 1.0)],
}
LOGISTIC_ITER, BOOSTING_ITER = 2000, 300
DEFINITE = ("tag_observed", "tag_not_observed")

DRAFT, RECORD, MODELS = "supervised_draft.json", "supervised.json", "supervised_models.joblib"
PAST = {"ranking": "supervised_past_ranking.json", "started": "supervised_past_started.json",
        "result": "supervised_past.json"}
LIVE = {"ranking": "supervised_live_ranking.json", "started": "supervised_live_started.json",
        "result": "supervised_live.json", "scores": "supervised_live_scores.sqlite"}

# Main test days: 3-6 December 2026, or the first four complete UTC days after a later freeze (protocol).
LIVE_FIRST = datetime(2026, 12, 3, tzinfo=timezone.utc).timestamp()
LIVE_DAY_COUNT = 4


# Files whose code decides a feature, a score, a ranking or a result of these models, the live application's feature
# rule included. A change refuses the freeze and both tests; other files (figures, reproduction) may change meanwhile.
CHECKED = ("supervised.py", "classifier.py", "q2.py", "q2_design.py", "detectors.py", "ranking.py", "features.py",
           "lagged.py", "clustering.py", "editor_days.py", "evaluation.py", "labels.py", "config.py", "db.py", "split.py",
           "build.py", "q1.py")
APP_CHECKED = ("scoring.py", "config.py")
META_KEYS = ("dataset", "collection_start", "collection_start_iso", "key_fingerprint", "schema_version")


def source_hashes():
    here = Path(__file__).parent
    return ({f"analysis/{f}": db.sha256(here / f) for f in CHECKED}
            | {f"app/{f}": db.sha256(here.parent / "app" / f) for f in APP_CHECKED})


def changed_sources(then):
    current = source_hashes()
    return [f for f, h in then.items() if current.get(f) != h]


def make(method, params):
    if method == "logistic":
        return LogisticRegression(C=params["C"], class_weight=params["class_weight"], max_iter=LOGISTIC_ITER)
    return HistGradientBoostingClassifier(max_iter=BOOSTING_ITER, early_stopping=False, random_state=SEED, **params)


def training_rows(train, state):
    """Training edits with a definite outcome and their 0/1 target; `unknown` and unlabelled edits are left out."""
    s = train["rev_id"].map(state)
    use = s.isin(DEFINITE).to_numpy()
    return use, (s[use] == "tag_observed").to_numpy(int)


def fit(method, params, design, train, use, y):
    return Classifier(design, make(method, params).fit(design.transform(train)[use], y))


def live_days(frozen_at):
    """Day numbers (UTC days of event_ts) of the main test, fixed by the protocol."""
    first = max(LIVE_FIRST, (int(frozen_at // config.DAY_S) + 1) * config.DAY_S)
    start = int(first // config.DAY_S)
    return list(range(start, start + LIVE_DAY_COUNT))


def q2_record(out):
    """The frozen Q2 record, with its files unchanged."""
    if not (out / q2.RECORD).exists():
        raise SystemExit(f"{q2.RECORD} is missing: the supervised models are fitted after Q2 is frozen")
    record = json.loads((out / q2.RECORD).read_text(encoding="utf-8"))
    q2.check_record(out, record)
    return record


def q2_models(out):
    """The frozen Q2 models of one wiki, main seeds only."""
    trained = joblib.load(out / q2.MODELS)
    return {w: {m: trained[w][m] for m in q2.METHODS} for w in config.WIKIS}


def coefficients(model):
    return dict(zip(model.design.names(), map(float, model.model.coef_[0]), strict=True)) | {
        "intercept": float(model.model.intercept_[0])}


def draft(conn, out, report=print):
    if (out / RECORD).exists():
        raise SystemExit(f"{RECORD} exists: the supervised models are frozen")
    frozen = q2_record(out)
    table = q2.table_info(out)
    if build.content_sha256(table, ("train", "validation")) != frozen["features_content_sha256"]:
        raise SystemExit(f"{table}: the training or validation rows differ from the frozen Q2 ones")
    baseline = q2_models(out)
    models, wikis = {}, {}
    for wiki in config.WIKIS:
        t = time.time()
        k = frozen["wikis"][wiki]["k_clusters"]
        train, validation = (q2_design.load(table, wiki, p) for p in ("train", "validation"))
        train_state, train_rows = q2.outcomes(conn, wiki, "train")
        use, y = training_rows(train, train_state)
        design = q2_design.Design.fit(train, k)
        grid = {(m, i): fit(m, p, design, train, use, y) for m in METHODS for i, p in enumerate(GRID[m])}
        ranked = q2.rank_all(wiki, validation, grid | {"baseline": baseline[wiki]["baseline"]})
        report(f"{wiki}: {len(grid)} settings fitted on {use.sum():,} training edits ({time.time() - t:.0f} s)")
        state, rows = q2.outcomes(conn, wiki, "validation")          # read after every validation edit is ranked
        settings = [{"method": m, "index": i, "params": GRID[m][i], "pr_auc": ranking.pr_auc(ranked[m, i], state),
                     "precision": float(ranking.daily(ranked[m, i], state)["precision"].mean())} for m, i in grid]
        chosen = {m: max((s for s in settings if s["method"] == m), key=lambda s: s["pr_auc"]) for m in METHODS}
        models[wiki] = {m: grid[m, c["index"]] for m, c in chosen.items()}
        final = {"baseline": ranked["baseline"]} | {m: ranked[m, c["index"]] for m, c in chosen.items()}
        wikis[wiki] = {
            "train_edits": len(train), "train_definite": int(use.sum()), "train_tagged": int(y.sum()),
            "train_labels_last_checked_at": float(train_rows["checked_at"].max()),
            "validation_edits": len(validation), "settings": settings, "chosen": chosen,
            "validation": q2.evaluate(final, state, rows.set_index("rev_id")["reason"]),
            "labels": q2.label_summary(rows, validation["rev_id"]),
            "validation_top_sha256": {m: q2.top_hash(r) for m, r in final.items()},
            "logistic_coefficients": coefficients(models[wiki]["logistic"])}
        report(f"  chosen: { {m: c['params'] for m, c in chosen.items()} } ({time.time() - t:.0f} s)")
    available = max(max(r["labels"]["last_checked_at"], r["train_labels_last_checked_at"]) for r in wikis.values())
    if available >= split.TEST.start:
        raise AssertionError("every label used to fit or choose must be recorded before the Q2 test period")
    joblib.dump(models, out / MODELS)
    record = {
        "drafted_at": q2.now(), "labels_final_at": q2.iso(available), "dataset_sha256": config.DB_SHA256,
        "q2_record_frozen_at": frozen["frozen_at"], "q2_models_file_sha256": frozen["models_file_sha256"],
        "features_content_sha256": frozen["features_content_sha256"], "models_file_sha256": db.sha256(out / MODELS),
        "source_files_sha256": source_hashes(), "versions": q1.versions(),
        "settings": {"grid": GRID, "seed": SEED, "logistic_max_iter": LOGISTIC_ITER, "boosting_max_iter": BOOSTING_ITER},
        "wikis": wikis}
    (out / DRAFT).write_text(json.dumps(record, indent=1, default=float), encoding="utf-8")
    (out / "supervised.md").write_text(markdown(record), encoding="utf-8")
    report(out / "supervised.md")
    return record


def markdown(record):
    lines = ["# Supervised models on the validation days (settings chosen here; optimistic)", ""]
    for wiki, r in record["wikis"].items():
        lines += [f"## {wiki}", "", f"Training: {r['train_definite']:,} of {r['train_edits']:,} edits with a definite "
                  f"outcome, {r['train_tagged']:,} tagged. Validation: {r['validation_edits']:,} eligible edits.", "",
                  "| model | setting | PR-AUC | mean precision@k | chosen |", "|---|---|---|---|---|"]
        for s in r["settings"]:
            mark = "yes" if r["chosen"][s["method"]]["index"] == s["index"] else ""
            lines.append(f"| {s['method']} | {s['params']} | {s['pr_auc']:.4f} | {s['precision']:.3f} | {mark} |")
        lines += ["", "| model | precision@k (95 %) | minus baseline (95 %) | tie-averaged | PR-AUC |", "|---|---|---|---|---|"]
        for m, v in r["validation"].items():
            p = v["precision"]
            lines.append(f"| {m} | {p['mean']:.3f} ({p['ci'][0]:.3f}-{p['ci'][1]:.3f}) | {p['diff']:+.3f} "
                         f"({p['diff_ci'][0]:+.3f} to {p['diff_ci'][1]:+.3f}) | {v['tie_averaged']['mean']:.3f} | "
                         f"{v['pr_auc']:.4f} |")
        lines.append("")
    return "\n".join(lines)


def check_record(out, record):
    if not (out / MODELS).exists() or db.sha256(out / MODELS) != record["models_file_sha256"]:
        raise SystemExit(f"{MODELS} does not belong to the record")
    if q2_record(out)["models_file_sha256"] != record["q2_models_file_sha256"]:
        raise SystemExit("other Q2 models than the supervised models were chosen against")
    files = changed_sources(record["source_files_sha256"])
    if files:
        raise SystemExit("changed since the supervised models were drafted: " + ", ".join(files))


def freeze(out, now=None):
    if (out / RECORD).exists():
        raise SystemExit(f"{RECORD} exists: already frozen")
    if not (out / DRAFT).exists():
        raise SystemExit("no draft: run `python -m analysis.supervised` first")
    record = json.loads((out / DRAFT).read_text(encoding="utf-8"))
    check_record(out, record)
    frozen_at = now or time.time()
    available = max(frozen_at, datetime.fromisoformat(record["labels_final_at"]).timestamp())
    record = {"frozen_at": q2.iso(frozen_at), "available_at": q2.iso(available),
              "live_days": live_days(frozen_at), **record}
    (out / RECORD).write_text(json.dumps(record, indent=1, default=float), encoding="utf-8")
    return record


def frozen_record(out, steps):
    """The frozen record, once per test: refuses a second run or an interrupted one."""
    if not (out / RECORD).exists():
        raise SystemExit(f"{RECORD} is missing: freeze the supervised models first")
    if (out / steps["result"]).exists():
        raise SystemExit("these days were already evaluated once")
    if (out / steps["started"]).exists():
        raise SystemExit(f"an earlier run read outcomes and did not finish; see {steps['started']}")
    record = json.loads((out / RECORD).read_text(encoding="utf-8"))
    check_record(out, record)
    if record["versions"] != q1.versions():
        raise SystemExit(f"library versions differ from the freeze: {record['versions']}")
    table = q2.table_info(out)
    for wiki in config.WIKIS:
        recorded = record["wikis"][wiki]["validation_top_sha256"]
        models = {m: v for m, v in all_models(out, wiki).items() if m in recorded}
        ranked = q2.rank_all(wiki, q2_design.load(table, wiki, "validation"), models)
        if {m: q2.top_hash(r) for m, r in ranked.items()} != recorded:
            raise SystemExit(f"{wiki}: the frozen models no longer give the recorded validation rankings")
    return record


def all_models(out, wiki):
    return q2_models(out)[wiki] | joblib.load(out / MODELS)[wiki]


def write_ranking(out, steps, scored, extra):
    tops = {w: {m: q2.top_hash(r) for m, r in ranked.items()} for w, (_, ranked) in scored.items()}
    path = out / steps["ranking"]
    if path.exists() and json.loads(path.read_text(encoding="utf-8")).get("top_sha256") != tops:
        raise SystemExit(f"{steps['ranking']} of an earlier attempt differs from the rankings made now")
    path.write_text(json.dumps({"ranked_at": q2.now(), "top_sha256": tops, **extra}, indent=1), encoding="utf-8")
    (out / steps["started"]).write_text(json.dumps({"started_at": q2.now()}), encoding="utf-8")


def past_test(conn, out):
    """Secondary: 15-18 November, outcomes already read for Q2. Ranks first, then reads the outcomes, once."""
    record = frozen_record(out, PAST)
    frozen = q2_record(out)
    table = q2.table_info(out, "features_through_test.sqlite")
    if not build.made_by(table, frozen["source_files_sha256"]):
        raise SystemExit(f"{table} was built by other code than Q2 was frozen with")
    if build.content_sha256(table, ("train", "validation")) != record["features_content_sha256"]:
        raise SystemExit(f"{table}: the training or validation rows differ from the frozen ones")
    if not (out / q2.RANKING).exists():
        raise SystemExit(f"{q2.RANKING} is missing: the Q2 test comes first")
    q2_ranking = json.loads((out / q2.RANKING).read_text(encoding="utf-8"))
    if db.sha256(table) != q2_ranking["features_file_sha256"]:
        raise SystemExit(f"{table} is not the table the Q2 test ranked")
    scored = {}
    for wiki in config.WIKIS:
        frame = q2_design.load(table, wiki, "test")
        scored[wiki] = (frame, q2.rank_all(wiki, frame, all_models(out, wiki)))
        if {m: q2.top_hash(scored[wiki][1][m]) for m in q2.METHODS} != {
                m: q2_ranking["top_sha256"][wiki][m] for m in q2.METHODS}:
            raise SystemExit(f"{wiki}: the frozen Q2 models no longer give the rankings of the Q2 test")
    write_ranking(out, PAST, scored, {"features_file_sha256": db.sha256(table)})
    results = {}
    for wiki, (frame, ranked) in scored.items():
        state, rows = q2.outcomes(conn, wiki, "test", final_evaluation=True)
        results[wiki] = {"edits": len(frame), "labels": q2.label_summary(rows, frame["rev_id"]),
                         "test": q2.evaluate(ranked, state, rows.set_index("rev_id")["reason"])}
    q2_test = out / q2.RESULT
    if q2_test.exists():                    # the frozen models must give the Q2 test numbers again
        old = json.loads(q2_test.read_text(encoding="utf-8"))["wikis"]
        for wiki, r in results.items():
            r["q2_methods_agree"] = all(
                [d["tagged"] for d in r["test"][m]["days"]] == [d["tagged"] for d in old[wiki]["test"][m]["days"]]
                for m in q2.METHODS)
    result = {"evaluated_at": q2.now(), "second_use": True, "models_file_sha256": record["models_file_sha256"],
              "source_sha256": db.sha256(__file__), "versions": q1.versions(), "wikis": results}
    (out / PAST["result"]).write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    return result


# --- main test on the live database -----------------------------------------------------------------------------

ELIGIBLE_SQL = (
    "SELECT e.rev_id FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id "
    "WHERE e.wiki = ? AND e.event_ts >= ? AND e.event_ts < ? AND e.received_ts >= ? AND e.bot_flag = 0 "
    "AND NOT (COALESCE(d.groups_bot, 0) = 1 AND COALESCE(d.resolved_at < e.received_ts, 0)) "
    "ORDER BY e.received_ts, e.rev_id")


def eligible(conn, wiki, days, available_at):
    """Edits of the days not known as bots at receipt and received once the models existed (live scorer rule)."""
    start, end = days[0] * config.DAY_S, (days[-1] + 1) * config.DAY_S
    return [r for (r,) in conn.execute(ELIGIBLE_SQL, (wiki, start, end, available_at))]


def check_live(conn, days):
    """Before any feature is built: the copy was taken after every outcome of the days was final."""
    end = (days[-1] + 1) * config.DAY_S
    last = conn.execute("SELECT MAX(received_ts) FROM edits").fetchone()[0] or 0
    if last < end + config.LABEL_CLOSE_S:
        raise SystemExit(f"the copy ends at {q2.iso(last)}: take it after {q2.iso(end + config.LABEL_CLOSE_S)}")
    missing = conn.execute(
        "SELECT COUNT(*) FROM edits e LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id "
        "WHERE e.event_ts >= ? AND e.event_ts < ? AND l.rev_id IS NULL", (days[0] * config.DAY_S, end)).fetchone()[0]
    if missing:
        raise SystemExit(f"{missing} edits of the test days have no label row yet")


def downtime(conn, days):
    """Seconds of recorded collector downtime per test day (reported, never used to replace a day)."""
    out = {}
    for day in days:
        a, b = day * config.DAY_S, (day + 1) * config.DAY_S
        total, end = 0.0, a
        for s, e in conn.execute("SELECT MAX(gap_start_ts, ?), MIN(gap_end_ts, ?) FROM collection_gaps WHERE kind = "
                                 "'collector_downtime' AND gap_end_ts > ? AND gap_start_ts < ? ORDER BY 1", (a, b, a, b)):
            total += max(0.0, e - max(s, end))          # overlapping rows are counted once
            end = max(end, e)
        out[day] = total
    return out


def stored_agreement(conn, wiki, ranked):
    """Share of edits whose replayed score equals the score the live application stored at receipt, per Q2 method."""
    out = {}
    for m in q2.METHODS:
        r, out[m] = ranked[m].set_index("rev_id")["score"], {}
        rows = conn.execute("SELECT model_version, rev_id, score FROM edit_scores WHERE wiki = ? AND model_version LIKE ?",
                            (wiki, f"live-{wiki}-{m}-%")).fetchall()
        for version in sorted({v for v, _, _ in rows}):
            stored = pd.Series({rev: s for v, rev, s in rows if v == version})
            stored = stored[stored.index.isin(r.index)]
            diff = (r[stored.index] - stored).abs()
            out[m][version] = {"stored": len(stored), "of": len(r), "equal": int((diff <= 1e-9).sum()),
                               "max_abs_diff": float(diff.max()) if len(diff) else None}
    return out


def live_frames(conn, wiki, rev_ids, lagged_models, report=print):
    """Receipt-time features as the live scorer builds them, replayed on the copy."""
    from app import scoring                       # the live application's own rule for disturbed windows
    rows, cache, t = [], {}, time.time()
    for i, rev in enumerate(rev_ids):
        rows.append(scoring.live_features(conn, wiki, rev, lagged_models, cache))
        if (i + 1) % 20000 == 0:
            report(f"  {wiki}: features of {i + 1:,} of {len(rev_ids):,} edits ({time.time() - t:.0f} s)")
    return scoring.to_frame(rows)


def write_scores(path, scored):
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as c, c:
        for wiki, (frame, _) in scored.items():          # the replayed receipt-time features, for an audit
            frame.to_sql("features", c, if_exists="append", index=False)
        c.execute("CREATE TABLE scores (wiki TEXT, method TEXT, rev_id INTEGER, t_r REAL, day INTEGER, score REAL, "
                  "rank INTEGER, k INTEGER, PRIMARY KEY (wiki, method, rev_id))")
        for wiki, (frame, ranked) in scored.items():
            t_r = frame.set_index("rev_id")["t_r"]
            for m, r in ranked.items():
                c.executemany("INSERT INTO scores VALUES (?, ?, ?, ?, ?, ?, ?, ?)", zip(
                    [wiki] * len(r), [m] * len(r), r["rev_id"].tolist(), r["rev_id"].map(t_r).tolist(),
                    r["day"].tolist(), r["score"].tolist(), r["rank"].tolist(), r["k"].tolist(), strict=True))


def live_outcomes(conn, wiki, days):
    """(state by rev_id, label rows) of every edit of the live days; read only after the rankings are written."""
    rows = pd.DataFrame(conn.execute(
        "SELECT e.rev_id, e.event_ts, l.state, l.reason, l.checked_at, l.observation_age_s FROM edits e "
        "LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id WHERE e.wiki = ? AND e.event_ts >= ? "
        "AND e.event_ts < ?", (wiki, days[0] * config.DAY_S, (days[-1] + 1) * config.DAY_S)).fetchall(),
        columns=["rev_id", "event_ts", "state", "reason", "checked_at", "observation_age_s"])
    return rows.set_index("rev_id")["state"], rows


def copy_identity(conn, copy):
    """Which database was evaluated: hash of the copy, a few `collection_meta` rows, and its integrity."""
    if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise SystemExit("the copy fails PRAGMA quick_check: take it again with sqlite3 .backup")
    meta = dict(conn.execute(f"SELECT key, value FROM collection_meta WHERE key IN ({', '.join('?' * len(META_KEYS))})",
                             META_KEYS).fetchall())
    return {"copy_sha256": db.sha256(copy) if copy else None, "collection_meta": meta}


def live_test(conn, out, lagged_models, copy=None, report=print):
    """Main test: score and rank every eligible edit of the live days, write them, then read the outcomes. Once."""
    record = frozen_record(out, LIVE)
    if lagged.load(out)[1] != q2_record(out)["lagged_models_file_sha256"]:
        raise SystemExit("other lagged-cluster models than Q2 was frozen with")
    days = record["live_days"]
    check_live(conn, days)
    available = datetime.fromisoformat(record["available_at"]).timestamp()
    identity = copy_identity(conn, copy)
    chosen = {}
    for wiki in config.WIKIS:                   # cheap checks before hours of feature building
        chosen[wiki] = eligible(conn, wiki, days, available)
        found = {int(d) for (d,) in conn.execute(
            f"SELECT DISTINCT CAST(event_ts / {config.DAY_S} AS INTEGER) FROM edits WHERE wiki = ? AND rev_id IN "
            "(SELECT value FROM json_each(?))", (wiki, json.dumps(chosen[wiki])))}
        if sorted(found) != days:
            raise SystemExit(f"{wiki}: the live days are incomplete")
    scored = {}
    for wiki in config.WIKIS:
        frame = live_frames(conn, wiki, chosen[wiki], lagged_models, report)
        scored[wiki] = (frame, q2.rank_all(wiki, frame, all_models(out, wiki)))
    write_scores(out / LIVE["scores"], scored)
    write_ranking(out, LIVE, scored, {"days": days, "scores_file_sha256": db.sha256(out / LIVE["scores"]),
                                      "sources_sha256": source_hashes(), **identity})
    results = {}
    for wiki, (frame, ranked) in scored.items():
        state, rows = live_outcomes(conn, wiki, days)
        results[wiki] = {"edits": len(frame), "labels": q2.label_summary(rows, frame["rev_id"]),
                         "test": q2.evaluate(ranked, state, rows.set_index("rev_id")["reason"]),
                         "stored_scores": stored_agreement(conn, wiki, ranked)}
    result = {"evaluated_at": q2.now(), "days": days, "downtime_s": downtime(conn, days), **identity,
              "models_file_sha256": record["models_file_sha256"], "source_sha256": db.sha256(__file__),
              "versions": q1.versions(), "wikis": results}
    (out / LIVE["result"]).write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.supervised")
    parser.add_argument("--db", help=f"assessed database (default: ${config.DB_ENV})")
    parser.add_argument("--out", default=config.OUTPUT_DIR)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--freeze", action="store_true", help="freeze the reviewed draft")
    action.add_argument("--past-test", action="store_true", help="secondary: evaluate 15-18 November, once")
    action.add_argument("--live", metavar="COPY", help="main test: read-only copy of the live database, once")
    args = parser.parse_args(argv)
    out = Path(args.out)
    if args.freeze:
        record = freeze(out)
        print(out / RECORD, "live days:", [q2.iso(d * config.DAY_S)[:10] for d in record["live_days"]])
        return
    if args.live:
        live_test(db.open_readonly(args.live), out, lagged.load(out)[0], copy=args.live)
        print(out / LIVE["result"])
        return
    path = db.resolve_path(args.db)
    db.verify(path)
    conn = db.open_readonly(path)
    if args.past_test:
        past_test(conn, out)
        print(out / PAST["result"])
    else:
        draft(conn, out)


if __name__ == "__main__":
    main()
