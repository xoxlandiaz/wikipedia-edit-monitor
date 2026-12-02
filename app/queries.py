"""Questions the application asks the live database. All parameters are bound; nothing is written here."""
import statistics
import time

from analysis import config as analysis_config

from . import config
from .scoring import pending

QUEUE = """
SELECT e.wiki, e.rev_id, e.old_rev_id, p.title, e.received_ts, e.event_ts, e.edit_type, e.minor, e.comment_empty,
       COALESCE(e.len_new, 0) - COALESCE(e.len_old, 0) AS delta, d.category, s.score, s.scored_at,
       (SELECT j.judgement FROM patroller_judgements j WHERE j.wiki = e.wiki AND j.rev_id = e.rev_id
        ORDER BY j.judgement_id DESC LIMIT 1) AS judgement
FROM edit_scores s
JOIN edits e ON e.wiki = s.wiki AND e.rev_id = s.rev_id
JOIN pages p ON p.page_key = e.page_key
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
WHERE s.model_version = ? AND s.wiki = ? AND e.received_ts >= ?
ORDER BY s.score DESC, e.received_ts DESC, e.rev_id DESC LIMIT ?
"""

DETAIL = """
SELECT e.wiki, e.rev_id, e.old_rev_id, p.title, e.received_ts, e.event_ts, e.edit_type, e.minor, e.comment_empty,
       e.len_old, e.len_new, e.bot_flag, d.category, l.state AS label
FROM edits e JOIN pages p ON p.page_key = e.page_key
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
WHERE e.wiki = ? AND e.rev_id = ?
"""

HOURLY = """
SELECT e.wiki, CAST(e.received_ts / 3600 AS INTEGER) * 3600 AS hour, COUNT(*) AS edits,
       SUM(e.bot_flag) AS bots, SUM(s.rev_id IS NOT NULL) AS scored
FROM edits e LEFT JOIN edit_scores s ON s.wiki = e.wiki AND s.rev_id = e.rev_id AND s.model_version IN (?, ?)
WHERE e.received_ts >= ? GROUP BY 1, 2 ORDER BY 2 DESC, 1
"""

LABELS = """
SELECT e.wiki, COUNT(*) AS edits, COALESCE(SUM(l.state = 'tag_observed'), 0) AS tag_observed,
       COALESCE(SUM(l.state = 'tag_not_observed'), 0) AS tag_not_observed,
       COALESCE(SUM(l.state = 'unknown'), 0) AS unknown, SUM(l.state IS NULL) AS waiting,
       MAX(e.received_ts) AS last_received
FROM edits e LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id GROUP BY e.wiki ORDER BY e.wiki
"""

SESSIONS = """
SELECT session_id, started_at, ended_at, last_heartbeat_at, end_reason, events_seen, events_stored, duplicates,
       quarantined FROM collection_sessions ORDER BY session_id DESC LIMIT 5
"""

GAPS = """
SELECT kind, gap_start_ts, gap_end_ts, seconds FROM collection_gaps ORDER BY gap_id DESC LIMIT 10
"""

QUARANTINE = "SELECT reason, COUNT(*) AS n FROM quarantine GROUP BY reason ORDER BY n DESC"

JUDGEMENTS = """
SELECT j.wiki, j.judgement, COUNT(*) AS n FROM patroller_judgements j GROUP BY 1, 2 ORDER BY 1, 2
"""

JUDGED = """
SELECT judgement, judged_at, session_pseudonym FROM patroller_judgements
WHERE wiki = ? AND rev_id = ? ORDER BY judgement_id DESC
"""

CATEGORIES = """
SELECT e.wiki, d.category, COUNT(*) AS edits, COUNT(DISTINCT e.editor_id) AS editors
FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
WHERE e.bot_flag = 0 GROUP BY 1, 2 ORDER BY 1, 3 DESC
"""

SCORE_LAG = """
SELECT s.wiki, COUNT(*) AS scored, AVG(s.scored_at - e.received_ts) AS mean_lag,
       MAX(s.scored_at - e.received_ts) AS max_lag
FROM edit_scores s JOIN edits e ON e.wiki = s.wiki AND e.rev_id = s.rev_id
WHERE s.model_version IN (?, ?) GROUP BY s.wiki ORDER BY s.wiki
"""

BOT = "(e.bot_flag = 1 OR COALESCE(d.groups_bot, 0) = 1)"

# Newest first, so that the limit keeps the latest edits; the caller turns them into the order of receipt.
RECENT = f"""
SELECT e.wiki, e.rev_id, p.title, e.received_ts, e.edit_type = 'new' AS new_page,
       CASE WHEN e.len_new IS NULL THEN NULL ELSE e.len_new - COALESCE(e.len_old, 0) END AS delta, {BOT} AS bot
FROM edits e JOIN pages p ON p.page_key = e.page_key
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
WHERE e.received_ts > ? AND e.received_ts <= ? ORDER BY e.received_ts DESC, e.rev_id DESC LIMIT ?
"""

PULSE = f"""
SELECT e.wiki, CAST(e.received_ts / 60 AS INTEGER) AS minute, SUM(NOT {BOT}) AS human, SUM({BOT}) AS bot
FROM edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
WHERE e.received_ts >= ? AND e.received_ts < ? GROUP BY 1, 2
"""


def rows(conn, sql, params=()):
    return [dict(r) for r in conn.execute(sql, params)]


def queue(conn, bundle, wiki, method, hours, limit=config.QUEUE_SIZE, now=None):
    since = (time.time() if now is None else now) - hours * 3600
    return rows(conn, QUEUE, (bundle.version(wiki, method), wiki, since, limit))


def detail(conn, wiki, rev_id):
    found = rows(conn, DETAIL, (wiki, rev_id))
    return found[0] if found else None


def scores(conn, bundle, wiki, rev_id):
    by_version = {r[0]: r[1] for r in conn.execute(
        "SELECT model_version, score FROM edit_scores WHERE wiki = ? AND rev_id = ?", (wiki, rev_id))}
    return {m: by_version.get(bundle.version(wiki, m)) for m in bundle.methods}


def scored_before(conn, wiki, rev_id, since):
    """True if the edit's scores were stored before `since` (None: the rule has not scored yet)."""
    first = conn.execute("SELECT MIN(scored_at) FROM edit_scores WHERE wiki = ? AND rev_id = ?", (wiki, rev_id)).fetchone()[0]
    return first is not None and (since is None or first < since)


def baseline_versions(bundle):
    return [bundle.version(w, "baseline") for w in config.WIKIS]


def covered(conn, since, now):
    """Seconds of [since, now] during which a collector session was running."""
    return conn.execute(
        "SELECT COALESCE(SUM(MAX(0, MIN(?, stop) - MAX(?, started_at))), 0) FROM (SELECT started_at, "
        "COALESCE(ended_at, last_heartbeat_at, started_at) AS stop FROM collection_sessions)", (now, since)).fetchone()[0]


def burst(conn, wiki, now):
    """Mean of the four closed 15-minute windows against the median of the 96 windows before them.

    None while the collector has not covered these 25 hours: new database, switched off, or windows without any
    edit (the computer slept or had no network; both wikis always have edits)."""
    w, closed, norm = analysis_config.WINDOW_S, analysis_config.CLOSED_WINDOWS, analysis_config.NORM_WINDOWS
    current = int(now // w)
    oldest = current - closed - norm
    if covered(conn, oldest * w, now) < config.MIN_COVERAGE * (now - oldest * w):
        return None
    counts = {i: n for i, n in conn.execute(
        "SELECT CAST(received_ts / ? AS INTEGER), COUNT(*) FROM edits WHERE wiki = ? AND bot_flag = 0 "
        "AND received_ts >= ? AND received_ts < ? GROUP BY 1", (w, wiki, oldest * w, current * w))}
    if len(counts) < config.MIN_COVERAGE * (closed + norm):
        return None
    recent = statistics.fmean(counts.get(current - k, 0) for k in range(1, closed + 1))
    usual = statistics.median(counts.get(i, 0) for i in range(oldest, current - closed))
    ratio = (1 + recent) / (1 + usual)
    return {"recent": recent, "usual": usual, "ratio": ratio, "burst": ratio >= config.BURST_RATIO}


def health(conn, now, state=None):
    """What the warnings on the queue page need."""
    sessions = rows(conn, SESSIONS)
    last = sessions[0] if sessions else None
    beat = last and (last["last_heartbeat_at"] or last["started_at"])
    error = (state or {}).get("collector_error")
    return {"collector_error": error, "collector_running": bool(
                not error and last and last["ended_at"] is None and now - beat < config.STALE_S),
            "history_hours": covered(conn, now - config.HISTORY_HOURS * 3600, now) / 3600,
            "history_complete": covered(conn, now - config.HISTORY_HOURS * 3600, now)
            >= config.MIN_COVERAGE * config.HISTORY_HOURS * 3600, "sessions": sessions}


def status(conn, bundle, state=None, now=None, totals=None):
    """Everything the monitor shows. With `totals` (a dict kept by the caller), the two all-time totals that read the
    whole database (labels, categories) are reused for TOTALS_S seconds; the page that reloads every minute uses this."""
    now = time.time() if now is None else now
    if totals is not None and "at" in totals and 0 <= now - totals["at"] < config.TOTALS_S:
        labels, categories, totals_at = totals["labels"], totals["categories"], totals["at"]
    else:
        labels, categories, totals_at = rows(conn, LABELS), rows(conn, CATEGORIES), now
        if totals is not None:
            totals.update(at=now, labels=labels, categories=categories)
    start = float(conn.execute("SELECT value FROM collection_meta WHERE key = 'collection_start'").fetchone()[0])
    versions = baseline_versions(bundle)
    waiting = len(pending(conn, bundle, 10_000, now - config.PENDING_HOURS * 3600))
    return {
        "collection_start": start, **health(conn, now, state), "gaps": rows(conn, GAPS), "quarantine": rows(conn, QUARANTINE),
        "labels": labels, "hourly": rows(conn, HOURLY, (*versions, now - 24 * 3600)),
        "categories": categories, "totals_at": totals_at, "judgements": rows(conn, JUDGEMENTS),
        "score_lag": rows(conn, SCORE_LAG, versions), "waiting_for_score": waiting,
        "bursts": {w: burst(conn, w, now) for w in config.WIKIS},
        "state": dict(state or {}), "model_status": bundle.info["status"], "model_digest": bundle.digest}


def recent(conn, since, now, limit=config.RECENT_LIMIT):
    """Edits received after `since` and up to `now` (at most the last RECENT_S seconds), in the order of receipt.

    Only what the home page shows: wiki, revision, page title, time, size and whether a bot made it; no account."""
    since = max(since, now - config.RECENT_S)
    found = rows(conn, RECENT, (since, now, limit))[::-1]
    for r in found:
        r["bot"], r["new_page"] = bool(r["bot"]), bool(r["new_page"])
    return found


def pulse(conn, now, minutes=config.PULSE_MINUTES):
    """Human and bot edits per closed minute of receipt (UTC) of each wiki, the oldest first; the open minute is left out."""
    current = int(now // 60)
    first = current - minutes
    counts = {(r["wiki"], r["minute"]): r for r in rows(conn, PULSE, (first * 60, current * 60))}
    return {w: [{"minute": m * 60, "human": counts[w, m]["human"] if (w, m) in counts else 0,
                 "bot": counts[w, m]["bot"] if (w, m) in counts else 0} for m in range(first, current)]
            for w in config.WIKIS}
