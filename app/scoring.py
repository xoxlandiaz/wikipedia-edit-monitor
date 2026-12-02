"""Receipt-time scoring of new edits.

Features come from `analysis.features.as_of`, which reads only rows dated before the edit was received. `scored_at`
is the real time, a few seconds after receipt. A stored score is never changed, and an edit received before the models
were available is never scored.

Window features count edits by receipt time. After the collector was off, the windows of the outage are empty and the
replay puts hours of edits into a few minutes: values never seen in training, which made both anomaly detectors fill
their queues with the edits around a restart (26 Nov 2026). `live_features` therefore treats a disturbed window as
unknown, like a window before the collection start; the anomaly detectors then use the training median
(`q2_design`; the baseline uses no window feature). Live application only: the frozen Q2 features and results are
unchanged. `collection_meta` records when the rule first scored (`RULE_KEY`); stored scores are never recomputed.
"""
import logging
import sqlite3
import time
from collections import Counter

import numpy as np
import pandas as pd

from analysis import config as analysis_config
from analysis import db, features

from . import config

log = logging.getLogger(__name__)
FLOAT_COLUMNS = ("prior_tag_share", "win_1", "win_2", "win_3", "win_4", "win_dev")
RULE_KEY = "disturbed_window_rule_since"


def register(conn, bundle):
    """One row per wiki and method in `models`; needed before a score can refer to it."""
    for wiki in config.WIKIS:
        for method in bundle.methods:
            info = bundle.supervised if method in config.SUPERVISED else bundle.info
            kind = "supervised models (issue #25)" if method in config.SUPERVISED else "Q2 models"
            conn.execute("INSERT OR IGNORE INTO models VALUES (?, ?, ?, ?, ?, ?)", (
                bundle.version(wiki, method), wiki, info["fitted_at"], info["available_at"],
                bundle.info["train_end_ts"], f"{method}, {info['status']} {kind}; available_at: the later "
                "of the last validation label used for the choice and the making of this file"))
    conn.execute("INSERT OR IGNORE INTO collection_meta VALUES (?, ?)", (RULE_KEY, repr(time.time())))
    conn.commit()


def pending(conn, bundle, limit, since=0):
    """Edits received from `since` on, and not before the models were available, without a score of this bundle, oldest first. Bots known at receipt are not scored (plan, section 2)."""
    marks = ", ".join("?" * len(config.WIKIS))
    versions = [bundle.version(w, "baseline") for w in config.WIKIS]
    return conn.execute(
        f"SELECT e.wiki, e.rev_id FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id "
        f"LEFT JOIN edit_scores s ON s.wiki = e.wiki AND s.rev_id = e.rev_id AND s.model_version IN ({marks}) "
        "WHERE e.received_ts >= ? AND s.rev_id IS NULL AND e.bot_flag = 0 AND NOT (COALESCE(d.groups_bot, 0) = 1 AND "
        "COALESCE(d.resolved_at < e.received_ts, 0)) ORDER BY e.received_ts, e.rev_id LIMIT ?",
        (*versions, max(since, bundle.info["available_at"]), limit)).fetchall()


def disturbed(conn, wiki, t_r):
    """Receipt windows before the one of `t_r` whose counts describe the collection, not the editing, as known at `t_r`:
    more than `DOWNTIME_TOLERANCE_S` of recorded collector downtime in total (recorded before `t_r`); no edit of any wiki
    received at all (an outage within a session, such as sleep, leaves no downtime record); or more than
    `CATCH_UP_SHARE` of the window's edits without the bot flag received late. Only the windows `as_of` uses."""
    size = analysis_config.WINDOW_S
    current = int(t_r // size)
    first = current - analysis_config.CLOSED_WINDOWS - analysis_config.NORM_WINDOWS
    down = Counter()
    for start, end in conn.execute(
            "SELECT gap_start_ts, gap_end_ts FROM collection_gaps WHERE kind = 'collector_downtime' AND detected_at < ? "
            "AND gap_end_ts > ? AND gap_start_ts < ?", (t_r, first * size, current * size)):
        for i in range(max(first, int(start // size)), min(current - 1, int(end // size)) + 1):
            down[i] += max(0.0, min(end, (i + 1) * size) - max(start, i * size))
    out = {i for i, seconds in down.items() if seconds > config.DOWNTIME_TOLERANCE_S}
    for i, n, late in conn.execute(
            "SELECT CAST(received_ts / ? AS INTEGER), COUNT(*), SUM(received_ts - event_ts > ?) FROM edits "
            "WHERE wiki = ? AND bot_flag = 0 AND received_ts >= ? AND received_ts < ? GROUP BY 1",
            (size, analysis_config.LATE_RECEIPT_S, wiki, first * size, current * size)):
        if late > config.CATCH_UP_SHARE * n:
            out.add(i)
    start = db.collection_start(conn)
    received = {i for (i,) in conn.execute(
        "SELECT DISTINCT CAST(received_ts / ? AS INTEGER) FROM edits WHERE received_ts >= ? AND received_ts < ?",
        (size, max(first * size, start), current * size))}
    out.update(i for i in range(first, current) if i * size >= start and i not in received)
    return out


def steady(conn, f, cache=None):
    """Blank the window features that rest on disturbed windows: all of them when one of the four closed windows is
    disturbed, the deviation alone when more than `NORM_DISTURBED_SHARE` of the 96 windows of its norm are (a median
    hardly moves for a few). Returns the features (changed in place). `cache` keeps the windows of one batch: they
    depend only on the wiki, the receipt window and the downtimes recorded by then."""
    size = analysis_config.WINDOW_S
    current = int(f["t_r"] // size)
    gaps = conn.execute("SELECT COUNT(*) FROM collection_gaps WHERE detected_at < ?", (f["t_r"],)).fetchone()[0]
    key = (f["wiki"], current, gaps)
    if cache is None or key not in cache:
        bad = disturbed(conn, f["wiki"], f["t_r"])
        if cache is not None:
            cache[key] = bad
    else:
        bad = cache[key]
    closed = range(current - analysis_config.CLOSED_WINDOWS, current)
    norm = range(closed.start - analysis_config.NORM_WINDOWS, closed.start)
    names = []
    if bad.intersection(closed):
        names = ["win_1", "win_2", "win_3", "win_4", "win_late", "win_dev"]
    elif len(bad.intersection(norm)) > config.NORM_DISTURBED_SHARE * analysis_config.NORM_WINDOWS:
        names = ["win_dev"]
    for name in names:
        f[name] = None
    return f


def live_features(conn, wiki, rev_id, lagged, cache=None):
    """Receipt-time features as the live anomaly detectors see them: `as_of` with disturbed windows unknown."""
    return steady(conn, features.as_of(conn, wiki, rev_id, lagged), cache)


def rule_since(conn):
    """When this scorer first ran with the disturbed-window rule; scores stored before it used the raw windows."""
    row = conn.execute("SELECT value FROM collection_meta WHERE key = ?", (RULE_KEY,)).fetchone()
    return None if row is None else float(row[0])


def to_frame(rows):
    frame = pd.DataFrame(rows)
    for c in FLOAT_COLUMNS:
        frame[c] = frame[c].astype(float)
    return frame


def score_pending(conn, bundle, limit=config.SCORE_BATCH, skip=(), since=0):
    """Score new edits; returns (number scored, edits that failed). An edit that fails does not stop the others."""
    register(conn, bundle)
    rows, failed, windows = {w: [] for w in config.WIKIS}, [], {}
    for r in pending(conn, bundle, limit + len(skip), since):
        key = (r["wiki"], r["rev_id"])
        if key in skip:
            continue
        try:
            rows[key[0]].append(live_features(conn, *key, bundle.lagged, windows))
        except Exception as exc:
            log.warning("features of %s %s failed: %s", *key, exc)
            failed.append(key)
    scored = 0
    for wiki, found in rows.items():
        if not found:
            continue
        scored += _store(conn, bundle, wiki, found, failed)
    return scored, failed


def _store(conn, bundle, wiki, found, failed):
    """Score one wiki's edits together; if that fails, one by one, so that a bad edit is found and left out."""
    try:
        return _store_frame(conn, bundle, wiki, to_frame(found))
    except sqlite3.Error:
        raise
    except Exception as exc:
        if len(found) == 1:
            log.warning("scoring of %s %s failed: %s", wiki, found[0]["rev_id"], exc)
            failed.append((wiki, found[0]["rev_id"]))
            return 0
        return sum(_store(conn, bundle, wiki, [one], failed) for one in found)


def _store_frame(conn, bundle, wiki, frame):
    scores = {m: bundle.models[wiki][m].score(frame) for m in bundle.methods}
    if not all(np.isfinite(v).all() for v in scores.values()):
        raise ValueError("score is not a number")
    now = time.time()
    with conn:                          # all methods of an edit or none
        for m, values in scores.items():
            since = bundle.available_at(m)          # a method never scores an edit received before it was available
            conn.executemany("INSERT INTO edit_scores VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", [
                (wiki, int(rev), bundle.version(wiki, m), float(v), now)
                for rev, v, t_r in zip(frame["rev_id"], values, frame["t_r"], strict=True) if t_r >= since])
    return len(frame)


def worker(open_conn, bundle, stop, state):
    """Score until `stop` is set; problems are reported on the monitor page and retried."""
    skip = set()
    while not stop.is_set():
        try:
            conn = open_conn()
            try:
                while not stop.is_set():
                    n, failed = score_pending(conn, bundle, skip=skip,
                                              since=time.time() - config.PENDING_HOURS * 3600)
                    skip.update(failed)
                    state.update(last_run=time.time(), failed=len(skip), error=None)
                    if n < config.SCORE_BATCH:
                        stop.wait(config.SCORE_EVERY_S)
            finally:
                conn.close()
        except Exception as exc:
            log.exception("scorer error")
            state["error"] = f"{type(exc).__name__}: {exc}"
            stop.wait(config.SCORE_EVERY_S)
