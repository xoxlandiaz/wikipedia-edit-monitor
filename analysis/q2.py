"""Q2 pipeline: python -m analysis.q2 [--freeze | --final-test]

1. (default) fit every setting on the training edits, score ALL eligible validation edits, only then read the
   validation outcomes, choose the setting of each method by validation PR-AUC, write the draft;
2. `--freeze`: turn the reviewed draft into `q2.json` (this unlocks the test steps, see README);
3. `--final-test`: once; scores and rankings of the test days are written before any test outcome is read.

The validation results are optimistic, because the settings are chosen on the same days. Every daily top k is
a retrospective evaluation of receipt-time scores: they are not scores that were computed while collecting, but are
computed afterwards by replaying the stored edits, each from what was recorded before its receipt, and are stored
before any outcome is joined to them.
"""
import argparse
import hashlib
import json
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from . import build, config, db, detectors, labels, lagged, q1, q2_design, ranking, split

METHODS = ("baseline", "iforest", "lof")
ROBUST_SEEDS = tuple(detectors.SEED + i for i in range(5))
MODELS, DRAFT, RECORD = "q2_models.joblib", "q2_draft.json", "q2.json"
RANKING, STARTED, RESULT, SCORES = ("q2_test_ranking.json", "q2_test_started.json", "q2_test.json",
                                    "q2_test_scores.sqlite")
SOURCE_DIR = "q2_source"
TEST_SAMPLE = 200       # test rows recomputed with the SQL reference before the evaluation


def now():
    return datetime.now(timezone.utc).isoformat()


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def seed_models(wiki, k, train, chosen):
    """The chosen settings with other seeds: a declared secondary output of validation and test."""
    return {f"{m}_seed_{seed}": detectors.fit(m, chosen[m]["params"], train, wiki, k, seed)
            for m in ("iforest", "lof") for seed in ROBUST_SEEDS if seed != detectors.SEED
            and (m == "iforest" or wiki in detectors.LOF_SAMPLE)}       # a full LOF fit has no random part


def rank_all(wiki, frame, models):
    return {name: ranking.rank(wiki, frame["rev_id"], frame["event_ts"], m.score(frame))
            for name, m in models.items()}


def outcomes(conn, wiki, part, final_evaluation=False):
    """(state by rev_id, all label rows of the part)."""
    rows = labels.read_labels(conn, wiki, part, final_evaluation=final_evaluation)
    frame = pd.DataFrame([tuple(r) for r in rows],
                         columns=["rev_id", "event_ts", "state", "reason", "checked_at", "observation_age_s"])
    return frame.set_index("rev_id")["state"], frame


def top_hash(ranked):
    """Hash of the rankings' heads: rev_ids in order, per day. Does not depend on the last digits of scores."""
    top = ranked[ranked["rank"] <= ranked["k"]]
    return hashlib.sha256(json.dumps(top[["day", "rank", "rev_id"]].to_numpy().tolist()).encode()).hexdigest()


def evaluate(ranked, state, reason):
    """Evaluation of named rankings against the one called `baseline`."""
    days = {n: ranking.daily(r, state, reason) for n, r in ranked.items()}
    out = {}
    for n, r in ranked.items():
        out[n] = {"days": days[n].to_dict("records"),
                  "pr_auc": ranking.pr_auc(r, state),
                  "pr_auc_unknown_as_not": ranking.pr_auc(r, state, unknown_as_not_observed=True)}
        for column in ("precision", "low", "high", "tie_averaged"):
            out[n][column] = ranking.compare(days[n], days["baseline"], column)
        out[n]["unknown_bounds"] = ranking.bounds(days[n], days["baseline"])
        out[n]["tie_unknown_bounds"] = ranking.bounds(days[n], days["baseline"], "tie_low", "tie_high")
        out[n].update(ranking.verdict(out[n]["precision"], out[n]["tie_averaged"], out[n]["unknown_bounds"],
                                      out[n]["tie_unknown_bounds"]))
        if n in METHODS:
            out[n]["curve_precision"] = ranking.precision_curve(r, state)
            out[n]["curve_pr"] = ranking.pr_curve(r, state)
    return out


def fit_grid(train, wiki, k):
    return {(method, i): detectors.fit(method, params, train, wiki, k)
            for method in METHODS for i, params in enumerate(detectors.GRID[method])}


def choose(table):
    """Per method the setting with the highest validation PR-AUC (the first one on a tie)."""
    return {m: max((r for r in table if r["method"] == m), key=lambda r: r["pr_auc"]) for m in METHODS}


def label_summary(frame, rev_ids):
    used = frame[frame["rev_id"].isin(set(rev_ids))]
    age = used.loc[used["state"] != "unknown", "observation_age_s"]
    return {"states": {s: int(n) for s, n in used["state"].value_counts().items()},
            "unknown_reasons": {s: int(n) for s, n in used.loc[used["state"] == "unknown", "reason"].fillna("not recorded").value_counts().items()},
            "age_h": [float(age.min() / 3600), float(age.median() / 3600), float(age.max() / 3600)],
            "last_checked_at": float(used["checked_at"].max())}


def robustness(wiki, k, train, validation, chosen, models, state):
    """Checks with the chosen settings; none of them is used to choose anything."""
    base = rank_all(wiki, validation, {"baseline": models["baseline"]})
    base_days = ranking.daily(base["baseline"], state)

    def result(method, rank_frame, reference=base_days):
        d = ranking.daily(rank_frame, state)
        return {"precision": float(d["precision"].mean()), "pr_auc": ranking.pr_auc(rank_frame, state),
                "diff": ranking.compare(d, reference)["diff"], "method": method}
    out = {"complete_history_only": [], "without_prev_cluster": [], "without_backfilled_context": []}
    full = train[train["history_7d_complete"] == 1]
    for m in ("iforest", "lof"):
        params = chosen[m]["params"]

        def ranked(model, frame=validation):
            return rank_all(wiki, frame, {m: model})[m]
        out["complete_history_only"].append(result(m, ranked(detectors.fit(m, params, full, wiki, k))))
        out["without_prev_cluster"].append(
            result(m, ranked(detectors.fit(m, params, train, wiki, k, use_cluster=False))))
        clean = validation[validation["win_late"] == 0]
        clean_base = ranking.daily(rank_all(wiki, clean, {"b": models["baseline"]})["b"], state)
        out["without_backfilled_context"].append(result(m, ranked(models[m], clean), clean_base))
    return out


def table_info(out, name="features.sqlite"):
    table = out / name
    if not table.is_file():
        raise SystemExit(f"{table} not found; run `features` first")
    info = build.info(table)
    if info.get("dataset_sha256") != config.DB_SHA256:
        raise SystemExit(f"{table} was not built from the verified dataset")
    if info.get("lagged_models_sha256") != lagged.load(out)[1]:
        raise SystemExit(f"{table} was built with other lagged-cluster models; rebuild it with `features`")
    return table


def check_open(out):
    for name in (RECORD, RANKING, STARTED, RESULT, "q1_test_started.json", "q1_test.json"):
        if (out / name).exists():
            raise SystemExit(f"{name} exists: Q2 is frozen and can no longer be refitted")


def draft(conn, out, report=print):
    check_open(out)
    table, (_, lagged_sha) = table_info(out), lagged.load(out)
    if not build.made_by(table, q1.file_hashes()):
        raise SystemExit(f"{table} was built by other code; rebuild it with `features`")
    ks = {w: r["k"] for w, r in json.loads((out / lagged.RECORD_FILE).read_text(encoding="utf-8"))["wikis"].items()}
    frozen, wikis = {}, {}
    for wiki in config.WIKIS:                       # separate strata
        t = time.time()
        train, validation = (q2_design.load(table, wiki, p) for p in ("train", "validation"))
        grid = fit_grid(train, wiki, ks[wiki])
        ranked = rank_all(wiki, validation, grid)   # every edit is scored and ranked before outcomes are read
        report(f"{wiki}: {len(grid)} settings fitted and scored in {time.time() - t:.0f} s")
        state, rows = outcomes(conn, wiki, "validation")
        settings = [{"method": m, "index": i, "params": detectors.GRID[m][i], "pr_auc": ranking.pr_auc(r, state),
                     "precision": float(ranking.daily(r, state)["precision"].mean())}
                    for (m, i), r in ranked.items()]
        chosen = choose(settings)
        models = {m: grid[m, c["index"]] for m, c in chosen.items()}
        final = {m: ranked[m, c["index"]] for m, c in chosen.items()}
        seeds = seed_models(wiki, ks[wiki], train, chosen)
        models |= seeds
        final |= rank_all(wiki, validation, seeds)
        frozen[wiki] = models
        wikis[wiki] = {"k_clusters": ks[wiki], "train_edits": len(train), "validation_edits": len(validation),
                       "settings": settings, "chosen": chosen, "validation": evaluate(final, state, rows.set_index("rev_id")["reason"]),
                       "labels": label_summary(rows, validation["rev_id"]),
                       "validation_top_sha256": {m: top_hash(r) for m, r in final.items()},
                       "robustness": robustness(wiki, ks[wiki], train, validation, chosen, models, state)}
        report(f"  chosen: { {m: c['params'] for m, c in chosen.items()} } ({time.time() - t:.0f} s)")
    available = max(r["labels"]["last_checked_at"] for r in wikis.values())
    if available >= split.TEST.start:
        raise AssertionError("every validation label must be recorded before the test period")
    joblib.dump(frozen, out / MODELS)
    record = {
        "drafted_at": now(),
        # in the replayed timeline the models can exist once the last validation label was recorded
        "available_at": iso(available), "test_starts_at": iso(split.TEST.start),
        "dataset_sha256": config.DB_SHA256,
        "q1_models_file_sha256": db.sha256(out / "q1_models.joblib"), "lagged_models_file_sha256": lagged_sha,
        "features_content_sha256": build.content_sha256(table, ("train", "validation")),
        "models_file_sha256": db.sha256(out / MODELS), "source_files_sha256": q1.file_hashes(),
        "versions": q1.versions(), "split": {p.name: [p.start, p.end] for p in split.PARTS.values()},
        "settings": {"grid": detectors.GRID, "seed": detectors.SEED, "if_trees": detectors.IF_TREES,
                     "lof_sample": detectors.LOF_SAMPLE, "robust_seeds": ROBUST_SEEDS, "tie_seed": ranking.TIE_SEED,
                     "max_budget": ranking.MAX_BUDGET, "budget_share": ranking.BUDGET_SHARE},
        "wikis": wikis}
    (out / DRAFT).write_text(json.dumps(record, indent=1, default=float), encoding="utf-8")
    (out / "q2.md").write_text(markdown(record), encoding="utf-8")
    report(out / "q2.md")
    return record


def markdown(record):
    lines = ["# Q2 on the validation days (test days not read; optimistic, settings chosen on these days)", "",
             "Outcome: tag observed at the first successful check between 48 and 54 hours. Daily top k: retrospective "
             "evaluation of scores computed from receipt-time features.", ""]
    for wiki, r in record["wikis"].items():
        lab = r["labels"]
        lines += [f"## {wiki}: {r['validation_edits']:,} eligible validation edits", "",
                  f"Outcomes: {lab['states']}; unknown: {lab['unknown_reasons']}; "
                  f"observation age {lab['age_h'][0]:.2f} / {lab['age_h'][1]:.2f} / {lab['age_h'][2]:.2f} h "
                  "(min / median / max).", "", "### Settings (chosen by validation PR-AUC)", "",
                  "| method | setting | PR-AUC | mean precision@k | chosen |", "|---|---|---|---|---|"]
        for s in r["settings"]:
            mark = "yes" if r["chosen"][s["method"]]["index"] == s["index"] else ""
            lines.append(f"| {s['method']} | {s['params']} | {s['pr_auc']:.4f} | {s['precision']:.3f} | {mark} |")
        lines += ["", "### Chosen settings", "",
                  "| method | precision@k (95 %) | minus baseline (95 %) | unknown: none / all tagged | "
                  "tie-averaged | coverage | PR-AUC | PR-AUC, unknown not observed |", "|---" * 8 + "|"]
        for m, v in ((m, r["validation"][m]) for m in METHODS):
            p = v["precision"]
            cover = np.mean([d["coverage"] for d in v["days"]])
            lines.append(
                f"| {m} | {p['mean']:.3f} ({p['ci'][0]:.3f}-{p['ci'][1]:.3f}) | {p['diff']:+.3f} "
                f"({p['diff_ci'][0]:+.3f} to {p['diff_ci'][1]:+.3f}) | {v['low']['mean']:.3f} / {v['high']['mean']:.3f} | "
                f"{v['tie_averaged']['mean']:.3f} | {cover:.3f} | {v['pr_auc']:.4f} | {v['pr_auc_unknown_as_not']:.4f} |")
        lines += ["", "| method | verdict | robust to unknown | minus baseline, tie-averaged (95 %) | "
                  "unknown worst for the method | unknown best for the method | the same two, tie-averaged | |", "|---" * 8 + "|"]
        for m, v in ((m, r["validation"][m]) for m in METHODS if m != "baseline"):
            cells = [v["tie_averaged"], *(v[b][side] for b in ("unknown_bounds", "tie_unknown_bounds")
                                          for side in ("worst_for_method", "best_for_method"))]
            lines.append(f"| {m} | {v['verdict']} | {'yes' if v['robust_to_unknown'] else 'no'} | " + " | ".join(
                f"{c['diff']:+.3f} ({c['diff_ci'][0]:+.3f} to {c['diff_ci'][1]:+.3f})" for c in cells) + " |")
        lines += ["", "| day | method | eligible | k | tagged | unknown | reasons | precision | tied at the limit | base rate |",
                  "|---" * 10 + "|"]
        for m, v in ((m, r["validation"][m]) for m in METHODS):
            for d in v["days"]:
                lines.append(f"| {iso(d['day'] * config.DAY_S)[:10]} | {m} | {d['eligible']:,} | {d['k']} | {d['tagged']} | "
                             f"{d['unknown']} | {d['unknown_reasons']} | {d['precision']:.3f} | {d['tied_at_limit']:,} | {d['base_rate']:.4f} |")
        lines += ["", "### Robustness (not used to choose)", "", "| check | method | precision@k | minus baseline | PR-AUC |",
                  "|---|---|---|---|---|"]
        for name, v in r["validation"].items():
            if name not in METHODS:
                lines.append(f"| other seed | {name} | {v['precision']['mean']:.3f} | {v['precision']['diff']:+.3f} | "
                             f"{v['pr_auc']:.4f} |")
        for check, rows in r["robustness"].items():
            for x in rows:
                lines.append(f"| {check} | {x['method']} | {x['precision']:.3f} | {x['diff']:+.3f} | {x['pr_auc']:.4f} |")
        lines.append("")
    return "\n".join(lines)


def check_record(out, record):
    """The files a draft or frozen record was made from are still the same."""
    if not (out / MODELS).exists() or db.sha256(out / MODELS) != record.get("models_file_sha256"):
        raise SystemExit(f"{MODELS} does not belong to the record")
    if db.sha256(out / "q1_models.joblib") != record["q1_models_file_sha256"]:
        raise SystemExit("Q2 was fitted with other Q1 models")
    if lagged.load(out)[1] != record["lagged_models_file_sha256"]:
        raise SystemExit("Q2 was fitted with other lagged-cluster models")
    if record["dataset_sha256"] != config.DB_SHA256:
        raise SystemExit("Q2 was fitted on another dataset")


def freeze(out):
    check_open(out)
    if not (out / DRAFT).exists():
        raise SystemExit("no draft: run `python -m analysis.q2` first")
    record = json.loads((out / DRAFT).read_text(encoding="utf-8"))
    check_record(out, record)
    files = q1.changed_files(record["source_files_sha256"])
    if files:
        raise SystemExit("changed since the draft: " + ", ".join(files))
    table = table_info(out)
    if not build.made_by(table, record["source_files_sha256"]):
        raise SystemExit("features.sqlite was built by other code than the draft")
    if build.content_sha256(table, ("train", "validation")) != record["features_content_sha256"]:
        raise SystemExit("features.sqlite changed since the draft")
    q1_record = json.loads((out / "q1.json").read_text(encoding="utf-8"))
    if q1.source_sha256(out / q1.SOURCE_DIR) != q1_record["source_sha256"]:
        raise SystemExit(f"{q1.SOURCE_DIR} is not the source Q1 was frozen with")
    files = q1.changed_since_freeze(out / q1.SOURCE_DIR)
    if files:
        raise SystemExit("changed since Q1 was frozen: " + ", ".join(files))
    shutil.rmtree(out / SOURCE_DIR, ignore_errors=True)
    shutil.copytree(Path(__file__).parent, out / SOURCE_DIR,
                    ignore=lambda _, names: [n for n in names if not n.endswith(".py")])
    (out / RECORD).write_text(json.dumps({"frozen_at": now(), **record}, indent=1), encoding="utf-8")
    return record


def check_test_table(conn, out, record, table):
    """The test features are complete and made by the frozen code. Reads no outcome of the evaluation, although
    the features themselves contain labels recorded before each edit's receipt."""
    if not build.made_by(table, record["source_files_sha256"]):
        raise SystemExit(f"{table} was built by other code than Q2 was frozen with; rebuild it")
    if build.content_sha256(table, ("train", "validation")) != record["features_content_sha256"]:
        raise SystemExit(f"{table}: the training or validation rows differ from the frozen ones")
    checked, differences = build.compare(conn, table, TEST_SAMPLE, lagged.load(out)[0], sample_part="test")
    if differences or not checked:
        raise SystemExit(f"{table} differs from the database: {differences[:3]}")
    days = set(range(int(split.TEST.start // config.DAY_S), int(split.TEST.end // config.DAY_S)))
    for wiki in config.WIKIS:
        if set(ranking.day_of(q2_design.load(table, wiki, "test")["event_ts"]).tolist()) != days:
            raise SystemExit(f"{wiki}: the test days are incomplete")
    missing = conn.execute("SELECT COUNT(*) FROM edits e LEFT JOIN edit_labels l ON l.wiki = e.wiki AND "
                           "l.rev_id = e.rev_id WHERE e.event_ts >= ? AND e.event_ts < ? AND l.rev_id IS NULL",
                           (split.TEST.start, split.TEST.end)).fetchone()[0]
    if missing:
        raise SystemExit(f"{missing} test edits have no label row")


def ready_for_test(conn, out):
    """(record, models, feature table) after every check that reads no outcome."""
    if not (out / RECORD).exists():
        raise SystemExit(f"{RECORD} is missing: freeze Q2 first")
    if (out / RESULT).exists():
        raise SystemExit("the test days were already evaluated once")
    if (out / STARTED).exists():
        raise SystemExit(f"an earlier evaluation read test labels and did not finish; see {STARTED}")
    record = json.loads((out / RECORD).read_text(encoding="utf-8"))
    check_record(out, record)
    files = q1.changed_files(record["source_files_sha256"])
    if files:
        raise SystemExit("changed since Q2 was frozen: " + ", ".join(files))
    if record["versions"] != q1.versions():
        raise SystemExit(f"library versions differ from the freeze: {record['versions']}")
    table, models = table_info(out, "features_through_test.sqlite"), joblib.load(out / MODELS)
    for wiki in config.WIKIS:
        ranked = rank_all(wiki, q2_design.load(table, wiki, "validation"), models[wiki])
        if {m: top_hash(r) for m, r in ranked.items()} != record["wikis"][wiki]["validation_top_sha256"]:
            raise SystemExit(f"{wiki}: the frozen models no longer give the recorded validation rankings")
    check_test_table(conn, out, record, table)
    return record, models, table


def write_scores(path, record, scored):
    """Replayed receipt-time scores of all eligible test edits (`scored_at` is t_r, not the time of computation); columns
    as in wikimon/schema.sql, plus day, rank and k."""
    path.unlink(missing_ok=True)
    fitted = datetime.fromisoformat(record["drafted_at"]).timestamp()
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE models (model_version TEXT PRIMARY KEY, wiki TEXT, fitted_at REAL, "
                     "available_at REAL, train_end_ts REAL, notes TEXT)")
        conn.execute("CREATE TABLE edit_scores (wiki TEXT, rev_id INTEGER, model_version TEXT, score REAL, "
                     "scored_at REAL, day INTEGER, rank INTEGER, k INTEGER, PRIMARY KEY (wiki, rev_id, model_version))")
        for wiki, (frame, ranked) in scored.items():
            t_r = frame.set_index("rev_id")["t_r"]
            for m, r in ranked.items():
                version = f"q2-{wiki}-{m}-{record['models_file_sha256'][:12]}"
                conn.execute("INSERT INTO models VALUES (?, ?, ?, ?, ?, ?)", (
                    version, wiki, fitted, record["wikis"][wiki]["labels"]["last_checked_at"], split.TRAIN.end,
                    "fitted and scored retrospectively by replay; scored_at is t_r; available_at is the last "
                    "validation label used for the choice"))
                conn.executemany("INSERT INTO edit_scores VALUES (?, ?, ?, ?, ?, ?, ?, ?)", zip(
                    [wiki] * len(r), r["rev_id"].tolist(), [version] * len(r), r["score"].tolist(),
                    r["rev_id"].map(t_r).tolist(), r["day"].tolist(), r["rank"].tolist(), r["k"].tolist(), strict=True))


def final_test(conn, out):
    """The single evaluation: score, rank, write, and only then join the test outcomes to the rankings."""
    record, models, table = ready_for_test(conn, out)
    scored = {}
    for wiki in config.WIKIS:
        frame = q2_design.load(table, wiki, "test")
        scored[wiki] = (frame, rank_all(wiki, frame, models[wiki]))
    tops = {w: {m: top_hash(r) for m, r in ranked.items()} for w, (_, ranked) in scored.items()}
    if (out / RANKING).exists() and json.loads((out / RANKING).read_text(encoding="utf-8")).get("top_sha256") != tops:
        raise SystemExit(f"{RANKING} of an earlier attempt differs from the rankings made now")
    write_scores(out / SCORES, record, scored)
    (out / RANKING).write_text(json.dumps({
        "ranked_at": now(), "scores_file_sha256": db.sha256(out / SCORES), "features_file_sha256": db.sha256(table),
        "top_sha256": tops,
        "budget": {w: {int(d): int(k) for d, k in ranked["baseline"].groupby("day")["k"].first().items()}
                   for w, (_, ranked) in scored.items()}}, indent=1), encoding="utf-8")
    (out / STARTED).write_text(json.dumps({"started_at": now()}), encoding="utf-8")
    results = {}
    for wiki, (frame, ranked) in scored.items():
        state, rows = outcomes(conn, wiki, "test", final_evaluation=True)
        results[wiki] = {"edits": len(frame), "labels": label_summary(rows, frame["rev_id"]),
                         "test": evaluate(ranked, state, rows.set_index("rev_id")["reason"])}
    (out / RESULT).write_text(json.dumps({
        "evaluated_at": now(), "models_file_sha256": record["models_file_sha256"],
        "source_files_sha256": q1.file_hashes(), "versions": q1.versions(), "wikis": results},
        indent=1, default=float), encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.q2")
    parser.add_argument("--db", help=f"assessed database (default: ${config.DB_ENV})")
    parser.add_argument("--out", default=config.OUTPUT_DIR)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--freeze", action="store_true", help="freeze the reviewed draft")
    action.add_argument("--final-test", action="store_true", help="evaluate the test days, once")
    args = parser.parse_args(argv)
    out = Path(args.out)
    if args.freeze:
        freeze(out)
        print(out / RECORD)
        return
    if not args.final_test:
        check_open(out)
    path = db.resolve_path(args.db)
    db.verify(path)
    conn = db.open_readonly(path)
    if args.final_test:
        final_test(conn, out)
        print(out / RESULT)
    else:
        draft(conn, out)


if __name__ == "__main__":
    main()
