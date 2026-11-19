"""Command line: python -m wikimon {init,run,drain,status} --db PATH"""
import argparse
import logging
import logging.handlers
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config, db
from .collector import Collector, SetupError, close_collection, drain_labels, initialise, start_workers
from .labels import LabelWorker
from .mwapi import MwApi
from .pseudonym import DEFAULT_KEY_FILE, create_key, fingerprint, load_key


def setup_logging(db_path):
    log_dir = Path(db_path).parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(threadName)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(log_dir / "collector.log", maxBytes=5_000_000,
                                              backupCount=10, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[fh, sh])


def cmd_init(args):
    if create_key(args.key_file):
        print(f"Created a new pseudonymisation key at {args.key_file}. Back it up; never commit it.")
    start = time.time() if args.collection_start is None else \
        datetime.fromisoformat(args.collection_start.replace("Z", "+00:00")).timestamp()
    if start < time.time() - 7 * 86400:
        sys.exit("collection start is more than 7 days ago; the stream cannot replay that far")
    conn = initialise(args.db, load_key(args.key_file), args.dataset, args.contact, start)
    for row in conn.execute("SELECT key, value FROM collection_meta ORDER BY key"):
        print(f"  {row['key']}: {row['value']}")


def cmd_run(args):
    setup_logging(args.db)
    conn = db.connect(args.db)
    key = load_key(args.key_file)
    contact = db.get_meta(conn, "contact")
    api = MwApi(config.user_agent(contact))
    try:
        collector = Collector(conn, key, api)
    except SetupError as exc:
        sys.exit(str(exc))
    stop = collector.stop
    _, threads = start_workers(collector, args.db, api, stop)
    reason = collector.run(max_seconds=args.max_minutes * 60 if args.max_minutes else None)
    for t in threads:                     # the resolver drains its queue before exiting
        t.join(timeout=120)
    logging.getLogger("wikimon").info("session ended: %s", reason)


def cmd_drain(args):
    """End the collection period, then run label checks only until every edit has its label."""
    setup_logging(args.db)
    log = logging.getLogger("wikimon")
    conn = db.connect(args.db)
    key = load_key(args.key_file)
    if db.get_meta(conn, "key_fingerprint") != fingerprint(key):
        sys.exit("pseudonymisation key does not match the one this database was created with")
    try:
        info = close_collection(conn)
    except SetupError as exc:
        sys.exit(str(exc))
    for k, v in info.items():
        log.info("%s: %s", k, v)
    api = MwApi(config.user_agent(db.get_meta(conn, "contact")))
    labeller = LabelWorker(conn, api)
    stop = threading.Event()
    last = [0.0]

    def report(left):
        if time.time() - last[0] >= 600 or left == 0:
            last[0] = time.time()
            log.info("drain: %d edits still waiting for a label (all done by %s)",
                     left, info["labels_complete_by_iso"])
    try:
        reason = drain_labels(labeller, stop, report=report)
    except KeyboardInterrupt:
        reason = "interrupted"
    log.info("drain ended: %s", reason)
    if reason != "labels_complete":
        sys.exit(1)


def fmt_ts(ts):
    return "-" if ts is None else datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def cmd_status(args):
    conn = db.connect(args.db)
    print(f"dataset: {db.get_meta(conn, 'dataset')}, collection start: {db.get_meta(conn, 'collection_start_iso')}")
    if db.get_meta(conn, "collection_end") is not None:
        print(f"collection CLOSED: end {db.get_meta(conn, 'collection_end_iso')}, "
              f"last edit {db.get_meta(conn, 'last_edit_event_iso')}, "
              f"edits {db.get_meta(conn, 'edits_at_close')}; labels complete by "
              f"{db.get_meta(conn, 'labels_complete_by_iso')}; still waiting: "
              f"{conn.execute('SELECT COUNT(*) FROM label_queue').fetchone()[0]}")
    print("\nlast sessions:")
    for r in conn.execute("SELECT * FROM collection_sessions ORDER BY session_id DESC LIMIT 5"):
        print(f"  #{r['session_id']} {fmt_ts(r['started_at'])} -> {fmt_ts(r['ended_at'] or r['last_heartbeat_at'])} "
              f"{r['end_reason'] or 'running?'}; seen {r['events_seen']}, stored {r['events_stored']}, "
              f"dup {r['duplicates']}, quarantined {r['quarantined']}, pre-start dropped {r['dropped_pre_start']}")
    print("\nedits and labels per wiki:")
    for r in conn.execute("SELECT wiki, SUM(edits) n, TOTAL(tag_observed) obs, TOTAL(tag_not_observed) nobs, "
                          "TOTAL(unknown) unk, TOTAL(not_yet_checked) wait FROM v_daily_collection GROUP BY wiki"):
        print(f"  {r['wiki']}: {r['n']} edits; tag_observed {r['obs']:.0f}, tag_not_observed {r['nobs']:.0f}, "
              f"unknown {r['unk']:.0f}, waiting {r['wait']:.0f}")
    print("\neditor categories:")
    for r in conn.execute("SELECT wiki, category, COUNT(*) n, SUM(groups_bot) bots FROM editors GROUP BY 1, 2"):
        print(f"  {r['wiki']} {r['category']}: {r['n']} (bot group: {r['bots'] or 0})")
    print("\ngaps:")
    for r in conn.execute("SELECT * FROM collection_gaps ORDER BY gap_id DESC LIMIT 10"):
        print(f"  {r['kind']} {fmt_ts(r['gap_start_ts'])} .. {fmt_ts(r['gap_end_ts'])} ({r['seconds']:.0f} s) {r['note'] or ''}")
    q = conn.execute("SELECT reason, COUNT(*) n FROM quarantine GROUP BY reason").fetchall()
    if q:
        print("\nquarantine: " + ", ".join(f"{r['reason']} {r['n']}" for r in q))


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m wikimon")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("init", "run", "drain", "status"):
        s = sub.add_parser(name)
        s.add_argument("--db", required=True, help="SQLite file of this dataset")
        s.add_argument("--key-file", type=Path, default=DEFAULT_KEY_FILE)
        if name == "init":
            s.add_argument("--dataset", required=True, choices=("assessed", "smoke_test"))
            s.add_argument("--contact", required=True, help="contact for the User-Agent header")
            s.add_argument("--collection-start", help="ISO time; default: now")
        if name == "run":
            s.add_argument("--max-minutes", type=float, help="stop after this many minutes (smoke tests)")
    args = p.parse_args(argv)
    {"init": cmd_init, "run": cmd_run, "drain": cmd_drain, "status": cmd_status}[args.cmd](args)


if __name__ == "__main__":
    main()
