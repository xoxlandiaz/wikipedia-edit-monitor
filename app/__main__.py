"""Command line: python -m app {init,collect,score,serve,run,build-models,build-history}"""
import argparse
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

from . import bundle, collecting, config, history, live_db, login, scoring, supervised_check, supervised_results

log = logging.getLogger(__name__)
RETRY_BIND_S = 30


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
    itself: then it returns the collector's reason, so that a service manager can start everything again.
    127.0.0.1 is bound before anything starts; a network address is only a convenience: while it cannot be bound
    (no network yet at boot, a changed address), collection goes on and binding is tried again."""
    from werkzeug.serving import make_server

    from .web import create_app
    state, stop = {}, threading.Event()
    live_db.open_live(args.db).close()
    network, web = access(args)
    context = web.pop("context", None)
    app = create_app(models, args.db, state, past=history.load_or_none(),
                     supervised=supervised_results.load(), **web)
    scheme = "https" if context else "http"
    threading.Thread(target=supervised_check.warm, name="check-warm", daemon=True,
                     args=(app.extensions["supervised_check"], lambda: live_db.open_live(args.db), time.time, stop)).start()

    def listen(host):
        try:
            server = make_server(host, args.port, app, threaded=True, request_handler=login.Handler)
        except SystemExit as exc:               # Werkzeug ends the process when it cannot bind
            raise OSError(f"the address cannot be used (see the message above): {exc}") from None
        return login.use_tls(server, context) if context else server

    try:
        server = listen("127.0.0.1")            # if the port is taken, nothing else is started
    except OSError as exc:
        raise SystemExit(f"cannot listen on 127.0.0.1:{args.port} ({exc}); is another copy running?") from exc
    servers, lock = [server], threading.Lock()

    def shut_all():
        with lock:
            running = list(servers)
        for s in running:                       # from own threads: shutdown waits for serve_forever
            threading.Thread(target=s.shutdown, name="shutdown", daemon=True).start()

    def on_network(host):
        while not stop.is_set():
            try:
                s = listen(host)
            except OSError as exc:
                log.warning("cannot listen on %s:%s (%s); trying again in %s s", host, args.port, exc, RETRY_BIND_S)
                stop.wait(RETRY_BIND_S)
                continue
            with lock:
                if stop.is_set():
                    s.server_close()
                    return
                servers.append(s)
            print(f"open {scheme}://{host}:{s.server_port}", flush=True)
            s.serve_forever()
            return

    threads = [threading.Thread(target=scoring.worker, name="scorer", daemon=True,
                                args=(lambda: live_db.open_live(args.db), models, stop, state))]
    runner, ended = None, []

    def collect():
        reason = runner.run()
        if not stop.is_set():                   # not asked to stop: a page without collection would look alive
            ended.append(str(reason))
            stop.set()
            shut_all()
    if key is not None:
        runner = collecting.Runner(args.db, key, state)
        threads.append(threading.Thread(target=collect, name="collector", daemon=True))
    others = [threading.Thread(target=on_network, args=(h,), name=f"web {h}", daemon=True) for h in network]
    try:
        for t in threads + others:
            t.start()
        print(f"open {scheme}://127.0.0.1:{server.server_port}  (Ctrl+C stops everything)", flush=True)
        server.serve_forever()                                      # returns on KeyboardInterrupt
    finally:
        handle_stop_signals(signal.SIG_IGN)     # a second Ctrl+C would lose the collector's session
        print("stopping; the collector closes its session, this may take a minute", flush=True)
        stop.set()                              # the collector first: a stuck connection must not delay it
        if runner is not None:
            runner.stop()
        shut_all()
        for t in others:
            t.join(timeout=5)
        for t in threads:
            if t.ident is not None:             # it was started
                t.join(timeout=collecting.JOIN_S + 10)
    return ended[0] if ended else None


def access(args):
    """The network addresses to listen on besides 127.0.0.1, and the sign-in of the page. A network address needs
    an account and HTTPS; an account, once set, is needed on every address."""
    network = list(dict.fromkeys(login.check_host(h) for h in args.host or []))
    account = login.load_account(config.LOGIN_FILE)
    if network and account is None:
        raise login.LoginError(f"{', '.join(network)} is a network address: set a password first "
                               "(python -m app set-password)")
    web = {"hosts": network}
    if account is not None:
        web.update(guard=login.Guard(config.LOGIN_FILE), secret_key=login.session_key(config.SESSION_KEY_FILE))
    if network:
        web.update(context=login.tls_context(config.TLS_CERT, config.TLS_KEY), secure=True)
    return network, web


def set_password():
    import getpass
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise login.LoginError("run it as the service user, so that the service can read the file: "
                               "sudo -u wikimon .venv/bin/python -m app set-password")
    user = input("user name: ").strip()
    first = getpass.getpass("new password: ")
    if first != getpass.getpass("the same password again: "):
        raise login.LoginError("the two passwords differ; nothing was changed")
    login.set_password(config.LOGIN_FILE, user, first)
    print(f"stored in {config.LOGIN_FILE} (only its hash); earlier sign-ins have ended")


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
        "build-supervised": "make the file of the frozen supervised models from data/analysis",
        "build-supervised-results": "make the file of the supervised test results for the results page",
        "build-history": "make the file of historical days from data/analysis and the assessed database (read-only)",
        "set-password": "set the account that the page asks for (needed for a network address)"}
    for name, text in commands.items():
        s = sub.add_parser(name, help=text)
        if name in ("build-models", "build-supervised"):
            s.add_argument("--analysis", type=Path, default=config.ROOT / "data" / "analysis")
            s.add_argument("--target", type=Path,
                           default=config.BUNDLE if name == "build-models" else config.SUPERVISED_BUNDLE)
            continue
        if name == "build-supervised-results":
            s.add_argument("--analysis", type=Path, default=config.ROOT / "data" / "analysis")
            s.add_argument("--target", type=Path, default=supervised_results.FILE)
            continue
        if name == "set-password":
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
            s.add_argument("--host", action="append", metavar="ADDRESS",
                           help="also listen on this private network address (needs set-password and HTTPS); "
                                "127.0.0.1 is always used")
        if name in ("score", "serve", "run"):
            s.add_argument("--bundle", type=Path, default=config.BUNDLE)
            s.add_argument("--supervised", type=Path, default=config.SUPERVISED_BUNDLE,
                           help="file of the supervised models; used if it exists")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    lock = None
    handle_stop_signals(signal.default_int_handler)
    try:
        if args.cmd == "set-password":
            set_password()
            return 0
        if args.cmd == "build-models":
            print(bundle.build(args.analysis, args.target))
            return 0
        if args.cmd == "build-supervised":
            print(bundle.build_supervised(args.analysis, args.target))
            return 0
        if args.cmd == "build-supervised-results":
            print(supervised_results.build(args.analysis, args.target))
            return 0
        if args.cmd == "build-history":
            print(history.build(history.open_assessed(args.db), args.analysis, args.target))
            return 0
        models = bundle.load(args.bundle, supervised=args.supervised) if "bundle" in args else None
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
    except (live_db.LiveDbError, bundle.BundleError, history.HistoryError, login.LoginError,
            supervised_results.ResultsError) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit("interrupted")
    finally:
        if lock is not None:
            lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
