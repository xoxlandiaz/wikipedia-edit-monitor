"""Additional evaluation of the frozen Q2 models on 9-14 November: python -m analysis.unseen [--features | --run]

A robustness check that was decided after the test was read; rules in docs/unseen_days_protocol.md. Nothing is fitted
or chosen. The scores and rankings of all edits are written before any outcome of these days is read.
"""
import argparse
import json
from pathlib import Path

import joblib

from . import build, config, db, lagged, q1, q2, q2_design, ranking, split

FIRST, LAST = split.GAP.start + 3 * config.DAY_S, split.GAP.end          # 9 Nov <= event_ts < 15 Nov
DAYS = range(int(FIRST // config.DAY_S), int(LAST // config.DAY_S))
TABLE, RANKING, STARTED, RESULT = ("features_gap.sqlite", "q2_unseen_ranking.json", "q2_unseen_started.json",
                                   "q2_unseen.json")
SAMPLE = 200


def frozen_record(out):
    """The frozen record, after checking that models, libraries and the code it names are unchanged."""
    if not (out / q2.RECORD).exists():
        raise SystemExit(f"{q2.RECORD} is missing: freeze Q2 first")
    if not (out / q2.RESULT).exists():
        raise SystemExit("the test days come first: this check is secondary to them")
    record = json.loads((out / q2.RECORD).read_text(encoding="utf-8"))
    q2.check_record(out, record)
    files = q1.changed_files(record["source_files_sha256"])
    if files:
        raise SystemExit("changed since Q2 was frozen: " + ", ".join(files))
    if record["versions"] != q1.versions():
        raise SystemExit(f"library versions differ from the freeze: {record['versions']}")
    return record


def features(conn, out, dataset_sha256):
    record = frozen_record(out)
    if (out / STARTED).exists():
        raise SystemExit(f"{STARTED} exists: the outcomes of these days were already read")
    models, digest = lagged.load(out)
    if digest != record["lagged_models_file_sha256"]:
        raise SystemExit("other lagged-cluster models than Q2 was frozen with")
    return build.build(conn, out / TABLE, ("gap",), models, dataset_sha256=dataset_sha256, models_sha256=digest)


def load(out, wiki):
    frame = q2_design.load(out / TABLE, wiki, "gap")
    return frame[(frame["event_ts"] >= FIRST) & (frame["event_ts"] < LAST)].reset_index(drop=True)


def check_table(conn, out, record):
    table = q2.table_info(out, TABLE)
    if not build.made_by(table, record["source_files_sha256"]):
        raise SystemExit(f"{table} was built by other code than Q2 was frozen with; rebuild it")
    checked, differences = build.compare(conn, table, SAMPLE, lagged.load(out)[0])
    if differences or not checked:
        raise SystemExit(f"{table} differs from the database: {differences[:3]}")
    for wiki in config.WIKIS:
        if set(ranking.day_of(load(out, wiki)["event_ts"]).tolist()) != set(DAYS):
            raise SystemExit(f"{wiki}: the days are incomplete")
    return table


def run(conn, out):
    """Once: score, rank, write the hashes of the top lists, and only then join the outcomes."""
    if (out / RESULT).exists():
        raise SystemExit("these days were already evaluated once")
    record = frozen_record(out)
    table = check_table(conn, out, record)
    models = joblib.load(out / q2.MODELS)
    scored = {w: (frame := load(out, w), q2.rank_all(w, frame, models[w])) for w in config.WIKIS}
    tops = {w: {m: q2.top_hash(r) for m, r in ranked.items()} for w, (_, ranked) in scored.items()}
    if (out / RANKING).exists() and json.loads((out / RANKING).read_text(encoding="utf-8"))["top_sha256"] != tops:
        raise SystemExit(f"{RANKING} of an earlier attempt differs from the rankings made now")
    (out / RANKING).write_text(json.dumps({
        "ranked_at": q2.now(), "features_file_sha256": db.sha256(table), "top_sha256": tops}, indent=1), encoding="utf-8")
    (out / STARTED).write_text(json.dumps({"started_at": q2.now()}), encoding="utf-8")
    results = {}
    for wiki, (frame, ranked) in scored.items():
        state, rows = q2.outcomes(conn, wiki, "gap")
        results[wiki] = {"edits": len(frame), "labels": q2.label_summary(rows, frame["rev_id"]),
                         "unseen": q2.evaluate(ranked, state, rows.set_index("rev_id")["reason"])}
    result = {"evaluated_at": q2.now(), "days": list(DAYS), "models_file_sha256": record["models_file_sha256"],
              "unseen_source_sha256": db.sha256(__file__), "versions": q1.versions(), "wikis": results}
    (out / RESULT).write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis.unseen")
    parser.add_argument("--db", help=f"assessed database (default: ${config.DB_ENV})")
    parser.add_argument("--out", default=config.OUTPUT_DIR)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--features", action="store_true", help="build the feature table of the gap days")
    action.add_argument("--run", action="store_true", help="evaluate 9-14 November, once")
    args = parser.parse_args(argv)
    out, path = Path(args.out), db.resolve_path(args.db)
    dataset = db.verify(path)
    conn = db.open_readonly(path)
    if args.features:
        print(features(conn, out, dataset))
    else:
        run(conn, out)
        print(out / RESULT)


if __name__ == "__main__":
    main()
