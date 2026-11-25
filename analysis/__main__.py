"""Command line: python -m analysis {split,audit,lagged,features,check-features} [--db PATH]"""
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import audit, build, config, db, lagged, q2, split


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m analysis")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("split", help="print the fixed split")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", help=f"assessed database (default: ${config.DB_ENV})")
    common.add_argument("--skip-hash", action="store_true", help="do not verify SHA256 first")
    common.add_argument("--out", default=config.OUTPUT_DIR, help="output folder")
    sub.add_parser("audit", parents=[common], help="write the database audit")
    sub.add_parser("lagged", parents=[common], help="fit the lagged-cluster models (after Q1 is frozen)")
    p = sub.add_parser("features", parents=[common], help="build the feature table")
    p.add_argument("--through", choices=("validation", "test"), default="validation",
                   help="last split part to build (test only after the models are frozen)")
    p = sub.add_parser("check-features", parents=[common], help="compare the table with the SQL reference")
    p.add_argument("--sample", type=int, default=500)
    p.add_argument("--through", choices=("validation", "test"), default="validation")
    args = parser.parse_args(argv)

    if args.command == "split":
        for part in split.PARTS.values():
            first, last = (datetime.fromtimestamp(t, timezone.utc) for t in (part.start, part.end))
            print(f"{part.name:<11}{first:%Y-%m-%d %H:%M} <= event_ts < {last:%Y-%m-%d %H:%M} UTC"
                  f"  ({part.days} days)")
        return 0

    path = db.resolve_path(args.db)
    out = Path(args.out)
    through_test = getattr(args, "through", None) == "test"
    table = out / ("features_through_test.sqlite" if through_test else "features.sqlite")
    if through_test:
        if not (out / q2.RECORD).exists():
            raise SystemExit("q2.json is missing: the test features use test labels; build them after Q2 is frozen")
        q2.check_record(out, json.loads((out / q2.RECORD).read_text(encoding="utf-8")))
    if path in (table.resolve(), table.with_name(table.name + ".partial").resolve()):
        raise SystemExit("the output would overwrite the input database")
    dataset = None if args.skip_hash else db.verify(path)
    conn = db.open_readonly(path)
    if args.command == "audit":
        report, failed = audit.run(conn)
        out.mkdir(parents=True, exist_ok=True)
        (out / "audit.md").write_text(report, encoding="utf-8")
        print(f"{out / 'audit.md'}: {'all checks ok' if not failed else 'FAILED: ' + ', '.join(failed)}")
        return int(bool(failed))
    if args.command == "lagged":
        if dataset is None:
            raise SystemExit("the lagged models are fitted on the verified dataset only")
        lagged.fit(conn, out)
        print(out / lagged.RECORD_FILE)
        return 0
    if args.command == "features":
        models, digest = lagged.load(out)
        parts = ("train", "validation") + (("test",) if through_test else ())
        print(build.build(conn, table, parts, models, dataset_sha256=dataset, models_sha256=digest))
        return 0
    if args.sample < 1:
        raise SystemExit("--sample must be at least 1")
    if not table.is_file():
        raise SystemExit(f"{table} not found; run `features` first")
    try:
        models, digest = lagged.load(out)
        built_from = build.info(table).get("dataset_sha256")
        if dataset and built_from and built_from != dataset:
            raise SystemExit(f"{table} was built from another dataset: {built_from}")
        if build.info(table).get("lagged_models_sha256") != digest:
            raise SystemExit(f"{table} was built with other lagged-cluster models; rebuild it with `features`")
        checked, differences = build.compare(conn, table, args.sample, models)
    except sqlite3.OperationalError as exc:
        raise SystemExit(f"{table} cannot be read ({exc}); rebuild it with `features`") from None
    except KeyError as exc:
        raise SystemExit(f"{table} was not built from this database: edit {exc} not found") from None
    for d in differences[:20]:
        print(*d)
    print(f"{checked} edits checked, {len(differences)} differences")
    return int(bool(differences) or not checked)


if __name__ == "__main__":
    sys.exit(main())
