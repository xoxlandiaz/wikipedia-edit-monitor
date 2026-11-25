"""Receipt-time scoring of new edits.

Features come from `analysis.features.as_of`, which reads only rows dated before the edit was received. `scored_at`
is the real time, a few seconds after receipt. A stored score is never changed, and an edit received before the models
were available is never scored.
"""
import logging
import sqlite3
import time

import numpy as np
import pandas as pd

from analysis import features

from . import config

log = logging.getLogger(__name__)
FLOAT_COLUMNS = ("prior_tag_share", "win_1", "win_2", "win_3", "win_4", "win_dev")


def register(conn, bundle):
    """One row per wiki and method in `models`; needed before a score can refer to it."""
    for wiki in config.WIKIS:
        for method in config.METHODS:
            conn.execute("INSERT OR IGNORE INTO models VALUES (?, ?, ?, ?, ?, ?)", (
                bundle.version(wiki, method), wiki, bundle.info["fitted_at"], bundle.info["available_at"],
                bundle.info["train_end_ts"], f"{method}, {bundle.info['status']} Q2 models; available_at: the later "
                "of the last validation label used for the choice and the making of this file"))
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


def to_frame(rows):
    frame = pd.DataFrame(rows)
    for c in FLOAT_COLUMNS:
        frame[c] = frame[c].astype(float)
    return frame


def score_pending(conn, bundle, limit=config.SCORE_BATCH, skip=(), since=0):
    """Score new edits; returns (number scored, edits that failed). An edit that fails does not stop the others."""
    register(conn, bundle)
    rows, failed = {w: [] for w in config.WIKIS}, []
    for r in pending(conn, bundle, limit + len(skip), since):
        key = (r["wiki"], r["rev_id"])
        if key in skip:
            continue
        try:
            rows[key[0]].append(features.as_of(conn, *key, bundle.lagged))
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
    scores = {m: bundle.models[wiki][m].score(frame) for m in config.METHODS}
    if not all(np.isfinite(v).all() for v in scores.values()):
        raise ValueError("score is not a number")
    now = time.time()
    with conn:                          # all methods of an edit or none
        for m, values in scores.items():
            conn.executemany("INSERT INTO edit_scores VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", [
                (wiki, int(rev), bundle.version(wiki, m), float(v), now)
                for rev, v in zip(frame["rev_id"], values, strict=True)])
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
