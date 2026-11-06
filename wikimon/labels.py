"""Revert label: `mw-reverted` tag observed at the first successful check between 48 and 54 hours.

Each edit is checked once its age reaches 48 h. A failed request is retried up to three
times with back-off; the label is accepted only if the check completes no later than 54 h
after the edit. Otherwise the state is `unknown` with a reason code. Labels are frozen.
A request that never reached Wikimedia (the collector's own network is down) does not use
up a retry: the batch waits for the network, still within the same 48-54 h window.
"""
import logging
import threading
import time

from . import config
from .mwapi import is_network_down

log = logging.getLogger(__name__)


def parse_revisions(data, revids):
    """Map each requested revision ID to (state, reason, page_id) from a prop=revisions response."""
    query = data.get("query", {})
    out = {}
    for page in query.get("pages", []):
        page_id = page.get("pageid")
        for rev in page.get("revisions", []):
            rid = rev.get("revid")
            if rev.get("suppressed"):
                out[rid] = ("unknown", "revision_suppressed", page_id)
            elif config.LABEL_TAG in rev.get("tags", []):
                out[rid] = ("tag_observed", None, page_id)
            else:
                out[rid] = ("tag_not_observed", None, page_id)
    bad = query.get("badrevids", {})
    for item in (bad.values() if isinstance(bad, dict) else bad):
        out[int(item["revid"])] = ("unknown", "revision_not_found", None)
    return {rid: out.get(rid, ("unknown", "not_in_response", None)) for rid in revids}


class NetworkDown(Exception):
    """The label check could not reach Wikimedia at all."""


class LabelWorker:
    def __init__(self, conn, api, clock=time.time):
        self.conn = conn
        self.api = api
        self.clock = clock

    def _write(self, wiki, rev_id, state, reason, checked_at, age, attempts):
        self.conn.execute(
            "INSERT INTO edit_labels (wiki, rev_id, state, reason, checked_at, observation_age_s, attempts) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", (wiki, rev_id, state, reason, checked_at, age, attempts))
        self.conn.execute("DELETE FROM label_queue WHERE wiki = ? AND rev_id = ?", (wiki, rev_id))

    def _set_page_id(self, wiki, rev_id, page_id):
        self.conn.execute("UPDATE edits SET page_id = ? WHERE wiki = ? AND rev_id = ?",
                          (page_id, wiki, rev_id))
        self.conn.execute("UPDATE pages SET page_id = ? WHERE page_id IS NULL AND page_key = "
                          "(SELECT page_key FROM edits WHERE wiki = ? AND rev_id = ?)",
                          (page_id, wiki, rev_id))

    def expire(self):
        """Edits whose 54 h window closed without a successful check become `unknown`."""
        now = self.clock()
        rows = self.conn.execute(
            "SELECT wiki, rev_id, event_ts, attempts, last_error FROM label_queue WHERE event_ts <= ?",
            (now - config.LABEL_CLOSE_S,)).fetchall()
        for r in rows:
            reason = "window_missed" if r["attempts"] == 0 else "request_failed"
            self._write(r["wiki"], r["rev_id"], "unknown", reason, now, None, r["attempts"])
        self.conn.commit()
        return len(rows)

    def due_batch(self, wiki):
        now = self.clock()
        return self.conn.execute(
            "SELECT rev_id, event_ts, attempts FROM label_queue "
            "WHERE wiki = ? AND next_attempt_at <= ? AND event_ts <= ? "
            "ORDER BY next_attempt_at LIMIT ?",
            (wiki, now, now - config.LABEL_OPEN_S, config.LABEL_BATCH)).fetchall()

    def check(self, wiki, rows):
        revids = [r["rev_id"] for r in rows]
        try:
            data = self.api.get(wiki, {"action": "query", "prop": "revisions",
                                       "revids": "|".join(map(str, revids)),
                                       "rvprop": "ids|tags"})
            results = parse_revisions(data, revids)
        except Exception as exc:   # network, HTTP or API error: retry later
            error = f"{type(exc).__name__}: {exc}"[:200]
            if is_network_down(exc):
                self._network_down(wiki, rows, error)
                raise NetworkDown from exc
            self._failed(wiki, rows, error)
            return 0
        checked_at = self.clock()
        for r in rows:
            age = checked_at - r["event_ts"]
            state, reason, page_id = results[r["rev_id"]]
            if page_id:
                self._set_page_id(wiki, r["rev_id"], page_id)
            if age > config.LABEL_CLOSE_S:
                state, reason = "unknown", "late_response"
            self._write(wiki, r["rev_id"], state, reason, checked_at,
                        age if state != "unknown" else None, r["attempts"] + 1)
        self.conn.commit()
        return len(rows)

    def _network_down(self, wiki, rows, error):
        """Postpone the batch without counting an attempt; expire() still closes the window."""
        log.warning("network down, label check postponed for %s (%d edits): %s", wiki, len(rows), error)
        self.conn.executemany(
            "UPDATE label_queue SET next_attempt_at = ?, last_error = ? WHERE wiki = ? AND rev_id = ?",
            [(self.clock() + config.NETWORK_WAIT_S, error, wiki, r["rev_id"]) for r in rows])
        self.conn.commit()

    def _failed(self, wiki, rows, error):
        now = self.clock()
        log.warning("label check failed for %s (%d edits): %s", wiki, len(rows), error)
        for r in rows:
            attempts = r["attempts"] + 1
            if attempts > len(config.LABEL_RETRY_BACKOFF_S):
                self._write(wiki, r["rev_id"], "unknown", "request_failed", now, None, attempts)
            else:
                self.conn.execute(
                    "UPDATE label_queue SET attempts = ?, next_attempt_at = ?, last_error = ? "
                    "WHERE wiki = ? AND rev_id = ?",
                    (attempts, now + config.LABEL_RETRY_BACKOFF_S[attempts - 1], error, wiki, r["rev_id"]))
        self.conn.commit()

    def run_once(self, stop=None):
        done = self.expire()
        try:
            for wiki in config.WIKIS:
                while not (stop and stop.is_set()):
                    rows = self.due_batch(wiki)
                    if not rows:
                        break
                    done += self.check(wiki, rows)
                    if len(rows) < config.LABEL_BATCH:
                        break
        except NetworkDown:
            pass                    # try again at the next poll
        return done

    def run(self, stop: threading.Event):
        while not stop.is_set():
            try:
                self.run_once(stop)
            except Exception:
                log.exception("label worker error")
            stop.wait(config.LABEL_POLL_S)
