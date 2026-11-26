"""Command line: python -m app {init,collect,score,serve,run,build-models,build-history}"""
import argparse
import logging
import signal
import sys
import threading
from pathlib import Path

from . import bundle, collecting, config, history, live_db, scoring


def handle_stop_signals(handler):
    """Ctrl+C and `kill` do the same, also in a process started in the background, where Ctrl+C is ignored."""
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, handler)


def minutes(value):
    number = float(value)
    if not 0 < number <= 60 * 24 * 7:
        raise argparse.ArgumentTypeError("must be more than 0 and at most one week")
    return number


def serve(args, models, key=None):
    """Web page and scorer; with a key also the collector. Ends on Ctrl+C or `kill`, or when the collector ends by
    itself: then it returns the collector's reason, so that a service manager can start everything again."""
    from werkzeug.serving import make_server

    from .web import create_app
    state, stop = {}, threading.Event()
    live_db.open_live(args.db).close()
    # binds the port first: if it is taken, nothing else is started
    server = make_server("127.0.0.1", args.port, create_app(models, args.db, state, past=history.load_or_none()), threaded=True)
    threads = [threading.Thread(target=scoring.worker, name="scorer", daemon=True,
                                args=(lambda: live_db.open_live(args.db), models, stop, state))]
    runner, ended = None, []

    def collect():
        reason = runner.run()
        if not stop.is_set():                   # not asked to stop: a page without collection would look alive
            ended.append(str(reason))
            # from its own thread: shutdown waits for serve_forever, which may not have started
            threading.Thread(target=server.shutdown, name="shutdown", daemon=True).start()
    if key is not None:
        runner = collecting.Runner(args.db, key, state)
        threads.append(threading.Thread(target=collect, name="collector", daemon=True))
    try:
        for t in threads:
            t.start()
        print(f"open http://127.0.0.1:{server.server_port}  (Ctrl+C stops everything)", flush=True)
        server.serve_forever()                                      # returns on KeyboardInterrupt
    finally:
        handle_stop_signals(signal.SIG_IGN)     # a second Ctrl+C would lose the collector's session
        print("stopping; the collector closes its session, this may take a minute", flush=True)
        stop.set()
        if runner is not None:
            runner.stop()
        for t in threads:
            if t.ident is not None:             # it was started
                t.join(timeout=collecting.JOIN_S + 10)
    return ended[0] if ended else None


def score_all(conn, models):
    total, skip = 0, set()
    while True:
        n, failed = scoring.score_pending(conn, models, skip=skip)
        total, skip = total + n, skip | set(failed)
        if n == 0 and not failed:
            return total, skip


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m app")
    sub = p.add_subparsers(dest="cmd", required=True)
    commands = {
        "init": "create the live database", "collect": "collect new edits for some minutes",
        "score": "score the edits that have no score yet", "serve": "web page and scorer, without the collector",
        "run": "collector, scorer and web page together", "build-models": "make the model bundle from data/analysis",
        "build-history": "make the file of historical days from data/analysis and the assessed database (read-only)"}
    for name, text in commands.items():
        s = sub.add_parser(name, help=text)
        if name == "build-models":
            s.add_argument("--analysis", type=Path, default=config.ROOT / "data" / "analysis")
            s.add_argument("--target", type=Path, default=config.BUNDLE)
            continue
        if name == "build-history":
            s.add_argument("--db", help="assessed database (default: $WIKIMON_DB); opened read-only")
            s.add_argument("--analysis", type=Path, default=config.ROOT / "data" / "analysis")
            s.add_argument("--target", type=Path, default=config.HISTORY)
            continue
        s.add_argument("--db", type=Path, default=config.LIVE_DB)
        if name in ("init", "collect", "run"):
            s.add_argument("--key-file", type=Path, default=config.KEY_FILE)
        if name == "collect":
            s.add_argument("--minutes", type=minutes, default=2)
        if name in ("serve", "run"):
            s.add_argument("--port", type=int, default=8765)
        if name in ("score", "serve", "run"):
            s.add_argument("--bundle", type=Path, default=config.BUNDLE)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    lock = None
    handle_stop_signals(signal.default_int_handler)
    try:
        if args.cmd == "build-models":
            print(bundle.build(args.analysis, args.target))
            return 0
        if args.cmd == "build-history":
            print(history.build(history.open_assessed(args.db), args.analysis, args.target))
            return 0
        models = bundle.load(args.bundle) if "bundle" in args else None
        key = None
        if args.cmd in ("init", "run"):
            made = live_db.init(args.db, args.key_file)
            print("created" if made else "already exists", args.db)
        if args.cmd in ("collect", "run"):
            key = collecting.load_checked_key(args.db, args.key_file)
            lock = collecting.Lock(args.db)
        if args.cmd == "collect":
            state = {}
            print("ended:", collecting.Runner(args.db, key, state).run(args.minutes * 60))
            return 1 if state else 0
        if args.cmd == "score":
            total, failed = score_all(live_db.open_live(args.db), models)
            print(f"scored {total} edits, {len(failed)} failed")
            return 1 if failed else 0
        if args.cmd in ("serve", "run"):
            ended = serve(args, models, key)
            if ended is not None:
                sys.exit(f"the collector ended by itself ({ended}; see the log above); everything was stopped")
    except (live_db.LiveDbError, bundle.BundleError, history.HistoryError) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit("interrupted")
    finally:
        if lock is not None:
            lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
