"""Assessed collector: Wikimedia EventStreams recentchange -> SQLite.

Stores article edits (namespace 0) of English and Russian Wikipedia in full. Resumes from
the stored Last-Event-ID; logs every session, connection and gap; drops any event dated
before the approved collection start, so stream recovery never pulls in older events.
"""
import http.client
import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import config, db, events
from .editors import EditorResolver, classify_name, fetch_temp_prefixes
from .labels import LabelWorker
from .mwapi import MwApi
from .pseudonym import Pseudonymiser, fingerprint

log = logging.getLogger(__name__)


class SetupError(Exception):
    pass


def open_stream(last_event_id, since_ts, user_agent):
    """Open the SSE stream; resume from Last-Event-ID, or start at `since_ts` on first run."""
    headers = {"User-Agent": user_agent, "Accept": "text/event-stream"}
    url = config.STREAM_URL
    if last_event_id:
        headers["Last-Event-ID"] = last_event_id
    else:
        since = datetime.fromtimestamp(since_ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        url += "?" + urllib.parse.urlencode({"since": since})
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=config.READ_TIMEOUT_S)


def check_database(conn, key):
    """Refuse to run on a database that is not an initialised dataset or uses another key."""
    if db.get_meta(conn, "collection_start") is None:
        raise SetupError("database not initialised; run `python -m wikimon init` first")
    if db.get_meta(conn, "key_fingerprint") != fingerprint(key):
        raise SetupError("pseudonymisation key does not match the one this database was created with")
    if db.get_meta(conn, "collection_end") is not None:
        raise SetupError("collection of new edits is closed (collection_end is set); only "
                         "`python -m wikimon drain` may run on this database")


class Collector:
    def __init__(self, conn, key, api, opener=open_stream, clock=time.time, sleep=time.sleep):
        check_database(conn, key)
        self.conn = conn
        self.api = api
        self.opener = opener
        self.clock = clock
        self.sleep = sleep
        self.pseudo = Pseudonymiser(key)
        self.collection_start = float(db.get_meta(conn, "collection_start"))
        self.dataset = db.get_meta(conn, "dataset")
        self.temp_prefixes = {w: tuple(json.loads(db.get_meta(conn, f"temp_prefixes_{w}", '["~"]')))
                              for w in config.WIKIS}
        self.resolver = None          # set by start_workers(); tests may call resolver directly
        self.stop = threading.Event()
        self.deadline = None          # optional time limit (smoke tests)
        self.session_id = None
        self.last_event_id = None
        self.last_meta_ts = None
        self.counts = dict.fromkeys(("events_seen", "events_matched", "events_stored",
                                     "duplicates", "quarantined", "dropped_pre_start"), 0)
        self._new_names = []
        self._dirty = 0
        self._last_commit = 0.0

    # ---- sessions ---------------------------------------------------------------------
    def start_session(self):
        now = self.clock()
        prev = self.conn.execute(
            "SELECT * FROM collection_sessions ORDER BY session_id DESC LIMIT 1").fetchone()
        if prev is not None and prev["ended_at"] is None:
            self.conn.execute("UPDATE collection_sessions SET ended_at = last_heartbeat_at, "
                              "end_reason = 'crash_or_killed' WHERE session_id = ?", (prev["session_id"],))
        # raw names of editors still pending at the previous stop are gone
        self.conn.execute("UPDATE editors SET category = 'unknown', category_reason = "
                          "'unresolved_at_shutdown', resolved_at = ? WHERE category = 'pending'", (now,))
        cur = self.conn.execute(
            "INSERT INTO collection_sessions (started_at, last_heartbeat_at, code_version) VALUES (?, ?, ?)",
            (now, now, config.CODE_VERSION))
        self.session_id = cur.lastrowid
        if prev is not None:
            self.last_event_id = prev["last_event_id"]
            self.last_meta_ts = prev["last_event_meta_ts"]
            prev_end = prev["ended_at"] or prev["last_heartbeat_at"] or prev["started_at"]
            self._gap("collector_downtime", prev_end, now,
                      "replay from stored Last-Event-ID" if self.last_event_id else "no resume position")
        self.conn.commit()
        log.info("session %s started (dataset=%s, resume=%s)", self.session_id, self.dataset,
                 "Last-Event-ID" if self.last_event_id else "since collection start")

    def end_session(self, reason):
        self.commit(force=True)
        self.conn.execute("UPDATE collection_sessions SET ended_at = ?, end_reason = ? WHERE session_id = ?",
                          (self.clock(), reason, self.session_id))
        self.conn.commit()

    def _gap(self, kind, start, end, note):
        self.conn.execute(
            "INSERT INTO collection_gaps (session_id, kind, gap_start_ts, gap_end_ts, seconds, detected_at, note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", (self.session_id, kind, start, end, end - start, self.clock(), note))
        log.warning("%s: %.0f s (%s)", kind, end - start, note)

    # ---- event handling ----------------------------------------------------------------
    def handle(self, event_id, data, received_ts):
        self.counts["events_seen"] += 1
        self._dirty += 1
        if event_id:
            self.last_event_id = event_id
        try:
            ev = json.loads(data)
        except ValueError:
            self._quarantine(received_ts, None, "invalid_json")
            return
        if not isinstance(ev, dict):
            self._quarantine(received_ts, None, "invalid_json")
            return
        meta = ev.get("meta") if isinstance(ev.get("meta"), dict) else {}
        try:
            meta_ts = events.parse_dt(meta["dt"])
        except (KeyError, TypeError, ValueError):
            meta_ts = None
        if meta_ts is not None:
            if self.last_meta_ts is not None and meta_ts - self.last_meta_ts > config.GAP_THRESHOLD_S:
                self._gap("stream_data_gap", self.last_meta_ts, meta_ts, "jump in stream time")
            self.last_meta_ts = meta_ts if self.last_meta_ts is None else max(self.last_meta_ts, meta_ts)
        if meta.get("domain") == "canary" or not events.in_scope(ev):
            return
        self.counts["events_matched"] += 1
        reason = events.validate(ev)
        if reason:
            self._quarantine(received_ts, ev, reason)
            return
        if ev["timestamp"] < self.collection_start or meta_ts < self.collection_start:
            self.counts["dropped_pre_start"] += 1
            return
        self._store(ev, meta, meta_ts, received_ts)

    def _quarantine(self, received_ts, ev, reason):
        self.counts["quarantined"] += 1
        ev = ev or {}
        meta = ev.get("meta") if isinstance(ev.get("meta"), dict) else {}
        rev = ev.get("revision") if isinstance(ev.get("revision"), dict) else {}
        rev_id = rev.get("new") if isinstance(rev.get("new"), int) else None
        self.conn.execute(
            "INSERT INTO quarantine (session_id, received_ts, event_id, wiki, rev_id, reason) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (self.session_id, received_ts, str(meta.get("id"))[:64] if meta.get("id") else None,
             ev.get("wiki") if ev.get("wiki") in config.WIKIS else None, rev_id, reason))

    def _store(self, ev, meta, meta_ts, received_ts):
        wiki, name = ev["wiki"], ev["user"]
        editor_id = self.pseudo(name)
        category = classify_name(name, self.temp_prefixes[wiki])
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO editors (wiki, editor_id, category, groups_bot, first_seen_ts, resolved_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (wiki, editor_id, category, None if category == "pending" else 0, received_ts,
             None if category == "pending" else received_ts))
        if cur.rowcount and category == "pending":
            self._new_names.append((wiki, name, editor_id))
        self.conn.execute("INSERT OR IGNORE INTO pages (wiki, title, first_seen_ts) VALUES (?, ?, ?)",
                          (wiki, ev["title"], received_ts))
        page_key = self.conn.execute("SELECT page_key FROM pages WHERE wiki = ? AND title = ?",
                                     (wiki, ev["title"])).fetchone()[0]
        rev, length = ev["revision"], ev.get("length") or {}
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO edits (wiki, rev_id, old_rev_id, page_key, editor_id, event_id, edit_type, "
            "event_ts, meta_dt_ts, received_ts, session_id, bot_flag, minor, patrolled, len_old, len_new, "
            "comment_empty) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (wiki, rev["new"], rev.get("old"), page_key, editor_id, meta["id"], ev["type"],
             float(ev["timestamp"]), meta_ts, received_ts, self.session_id, int(ev["bot"]),
             int(bool(ev.get("minor"))), None if ev.get("patrolled") is None else int(bool(ev["patrolled"])),
             length.get("old"), length.get("new"), int(not (ev.get("comment") or "").strip())))
        if not cur.rowcount:
            self.counts["duplicates"] += 1
            return
        self.counts["events_stored"] += 1
        self.conn.execute("INSERT INTO label_queue (wiki, rev_id, event_ts, next_attempt_at) VALUES (?, ?, ?, ?)",
                          (wiki, rev["new"], float(ev["timestamp"]),
                           float(ev["timestamp"]) + config.LABEL_OPEN_S))

    def commit(self, force=False):
        now = self.clock()
        if not force and self._dirty < config.COMMIT_EVERY_EVENTS and now - self._last_commit < config.COMMIT_EVERY_S:
            return
        sets = ", ".join(f"{k} = ?" for k in self.counts)
        params = list(self.counts.values())
        self.conn.execute(
            f"UPDATE collection_sessions SET last_event_id = ?, last_event_meta_ts = ?, "
            f"last_heartbeat_at = ?, {sets} WHERE session_id = ?",
            [self.last_event_id, self.last_meta_ts, now, *params, self.session_id])
        self.conn.commit()
        self._dirty, self._last_commit = 0, now
        if self.resolver is not None:
            for item in self._new_names:
                self.resolver.submit(*item)
            self._new_names = []

    # ---- stream loop -------------------------------------------------------------------
    def run_connection(self):
        mode = "last_event_id" if self.last_event_id else "since_start"
        cur = self.conn.execute(
            "INSERT INTO stream_connections (session_id, connected_at, resume_mode) VALUES (?, ?, ?)",
            (self.session_id, self.clock(), mode))
        conn_id, seen_before, reason = cur.lastrowid, self.counts["events_seen"], "server_closed"
        self.conn.commit()
        try:
            resp = self.opener(self.last_event_id, self.collection_start, self.api.user_agent)
            try:
                for event_id, data in events.iter_sse(resp):
                    self.handle(event_id, data, self.clock())
                    self.commit()
                    if self.deadline is not None and self.clock() >= self.deadline:
                        self.stop.set()
                    if self.stop.is_set():
                        reason = "stopped"
                        break
            finally:
                close = getattr(resp, "close", None)
                if close:
                    close()
        except urllib.error.HTTPError as exc:
            reason = f"http_{exc.code}"
        except (urllib.error.URLError, socket.timeout, OSError, http.client.HTTPException) as exc:
            reason = f"network: {type(exc).__name__}"[:100]
        except Exception as exc:   # unexpected: log, keep the session alive, reconnect
            log.exception("stream loop error")
            reason = f"error: {type(exc).__name__}"[:100]
        finally:
            self.commit(force=True)
            self.conn.execute("UPDATE stream_connections SET disconnected_at = ?, end_reason = ?, "
                              "events_seen = ? WHERE connection_id = ?",
                              (self.clock(), reason, self.counts["events_seen"] - seen_before, conn_id))
            self.conn.commit()
        log.info("connection closed: %s (%d events)", reason, self.counts["events_seen"] - seen_before)
        return reason

    def run(self, max_seconds=None):
        self.start_session()
        backoff = config.RECONNECT_MIN_S
        self.deadline = None if max_seconds is None else self.clock() + max_seconds
        end_reason = "stopped"
        try:
            while not self.stop.is_set():
                if self.deadline is not None and self.clock() >= self.deadline:
                    break
                reason = self.run_connection()
                if reason in ("server_closed", "stopped"):
                    backoff = config.RECONNECT_MIN_S
                else:
                    backoff = min(backoff * 2, config.RECONNECT_MAX_S)
                if not self.stop.is_set():
                    self.stop.wait(backoff)
        except KeyboardInterrupt:
            end_reason = "interrupted"
        finally:
            if end_reason == "stopped" and self.deadline is not None and self.clock() >= self.deadline:
                end_reason = "time_limit"
            self.end_session(end_reason)   # pushes the last queued names to the resolver
            self.stop.set()
        return end_reason


def start_workers(collector, db_path, api, stop):
    """Editor resolver and label worker in background threads, each with its own connection."""
    resolver = EditorResolver(None, api)
    labeller = LabelWorker(None, api)
    collector.resolver = resolver

    def run_in_thread(worker):
        worker.conn = db.connect(db_path)    # SQLite connections stay in their own thread
        worker.run(stop)

    threads = [threading.Thread(target=run_in_thread, args=(w,), name=n, daemon=True)
               for w, n in ((resolver, "resolver"), (labeller, "labels"))]
    for t in threads:
        t.start()
    return resolver, threads


RUNNING_HEARTBEAT_S = 120      # a session with a newer heartbeat is taken to be still running


def close_collection(conn, clock=time.time):
    """End the collection period: no new edits are ever stored in this database again.

    Records the end of the collection period (when the last stream session stopped) and the
    last stored edit. Editors still pending lost their raw names at the stop and become
    `unknown`. Runs once; later calls return the values already recorded.
    """
    if db.get_meta(conn, "collection_end") is None:
        now = clock()
        last = conn.execute("SELECT * FROM collection_sessions ORDER BY session_id DESC LIMIT 1").fetchone()
        if last is not None and last["ended_at"] is None:
            if now - (last["last_heartbeat_at"] or last["started_at"]) < RUNNING_HEARTBEAT_S:
                raise SetupError("the stream collector seems to be running (recent heartbeat); stop it first")
            conn.execute("UPDATE collection_sessions SET ended_at = last_heartbeat_at, "
                         "end_reason = 'crash_or_killed' WHERE session_id = ?", (last["session_id"],))
        conn.execute("UPDATE editors SET category = 'unknown', category_reason = "
                     "'unresolved_at_shutdown', resolved_at = ? WHERE category = 'pending'", (now,))
        end = conn.execute("SELECT MAX(COALESCE(ended_at, last_heartbeat_at, started_at)) "
                           "FROM collection_sessions").fetchone()[0]
        edge = conn.execute("SELECT MAX(event_ts), MAX(received_ts), COUNT(*) FROM edits").fetchone()
        end = now if end is None else end
        values = {"collection_end": f"{end:.3f}", "collection_end_iso": _iso(end),
                  "collection_closed_at_iso": _iso(now), "edits_at_close": edge[2]}
        if edge[0] is not None:
            values["last_edit_event_iso"] = _iso(edge[0])
            values["last_edit_received_iso"] = _iso(edge[1])
            values["labels_complete_by_iso"] = _iso(edge[0] + config.LABEL_CLOSE_S)
        for k, v in values.items():
            db.set_meta(conn, k, v)
        conn.commit()
        log.info("collection closed: end %s, last edit %s, %s edits", values["collection_end_iso"],
                 values.get("last_edit_event_iso"), edge[2])
    keys = ("collection_end_iso", "last_edit_event_iso", "last_edit_received_iso",
            "labels_complete_by_iso", "edits_at_close")
    return {k: db.get_meta(conn, k) for k in keys}


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def drain_labels(labeller, stop, poll_s=None, report=None):
    """Label checks only (no stream): run until every queued edit has its frozen label."""
    poll_s = config.LABEL_POLL_S if poll_s is None else poll_s
    while not stop.is_set():
        try:
            labeller.run_once(stop)
        except Exception:
            log.exception("label worker error")
        left = labeller.conn.execute("SELECT COUNT(*) FROM label_queue").fetchone()[0]
        if report:
            report(left)
        if left == 0:
            return "labels_complete"
        stop.wait(poll_s)
    return "stopped"


def initialise(db_path, key, dataset, contact, collection_start, api=None):
    """Create the database and record the dataset, collection start, contact and key fingerprint."""
    conn = db.create(db_path)
    if db.get_meta(conn, "collection_start") is not None:
        raise SetupError("database already initialised; collection start is fixed")
    api = api or MwApi(config.user_agent(contact))
    db.set_meta(conn, "dataset", dataset)
    db.set_meta(conn, "collection_start", f"{collection_start:.3f}")
    db.set_meta(conn, "collection_start_iso",
                datetime.fromtimestamp(collection_start, timezone.utc).isoformat())
    db.set_meta(conn, "contact", contact)
    db.set_meta(conn, "key_fingerprint", fingerprint(key))
    db.set_meta(conn, "schema_created_at", f"{time.time():.3f}")
    db.set_meta(conn, "code_version", config.CODE_VERSION)
    for wiki in config.WIKIS:
        prefixes, raw = fetch_temp_prefixes(api, wiki)
        db.set_meta(conn, f"temp_prefixes_{wiki}", json.dumps(list(prefixes)))
        db.set_meta(conn, f"siteinfo_autocreatetempuser_{wiki}", raw)
    conn.commit()
    return conn
