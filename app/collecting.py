"""The wikimon collector inside the application: one per database, stopped without signals."""
import logging
import sqlite3
from pathlib import Path

from wikimon import config as wikimon_config
from wikimon import db
from wikimon.collector import Collector, SetupError, check_database, open_stream, start_workers
from wikimon.mwapi import MwApi
from wikimon.pseudonym import load_key

from . import config, live_db

log = logging.getLogger(__name__)
JOIN_S = 120            # the resolver may be waiting for the API; names it still holds would be lost


def load_checked_key(path, key_file):
    """The key of this database, or an explanation. Checked before anything is started."""
    if not Path(key_file).is_file():
        raise live_db.LiveDbError(f"{key_file} is missing: the live database cannot be continued without its key; "
                                  "move the database away to start a new one")
    conn = live_db.open_live(path)
    try:
        key = load_key(key_file)
        check_database(conn, key)
        return key
    except (SetupError, ValueError) as exc:
        raise live_db.LiveDbError(str(exc)) from exc
    finally:
        conn.close()


class Lock:
    """Held while a collector runs, so that a second one cannot damage the first one's session.

    A transaction on a small SQLite file: works on every system and ends with the process."""

    def __init__(self, path):
        path = Path(path).resolve()                     # one lock per file, whatever it is called
        self.conn = sqlite3.connect(str(path) + ".lock", timeout=0, isolation_level=None, check_same_thread=False)
        try:
            self.conn.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            self.conn.close()
            raise live_db.LiveDbError(f"a collector is already running on {path}") from exc

    def release(self):
        self.conn.close()


class Runner:
    """One collector run. `run` blocks; `stop` may be called from any thread."""

    def __init__(self, path, key, state, api=None, opener=open_stream):
        self.path, self.key, self.state, self.api, self.opener = path, key, state, api, opener
        self.collector = None
        self.stopping = False

    def run(self, max_seconds=None):
        try:
            # also the longest time that a silent stream can delay the stop (the collector's default is 90 s)
            wikimon_config.READ_TIMEOUT_S = config.STREAM_TIMEOUT_S
            conn = live_db.open_live(self.path)
            try:
                api = self.api or MwApi(wikimon_config.user_agent(db.get_meta(conn, "contact")))
                self.collector = Collector(conn, self.key, api, opener=self.opener)
                if self.stopping:                       # stopped before there was a collector to stop
                    return "stopped"
                _, threads = start_workers(self.collector, self.path, api, self.collector.stop)
                reason = self.collector.run(max_seconds)
                for t in threads:
                    t.join(timeout=JOIN_S)
                return reason
            finally:
                if self.collector is not None:
                    self.collector.stop.set()           # also ends its workers when it failed
                conn.close()
        except Exception as exc:
            log.exception("collector stopped")
            self.state["collector_error"] = f"{type(exc).__name__}: {exc}"
            return "error"

    def stop(self):
        self.stopping = True
        if self.collector is not None:
            self.collector.stop.set()
