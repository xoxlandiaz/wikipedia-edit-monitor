"""Reproducible database audit. Writes a Markdown report.

Tag outcomes are read only for the training part. For later days the audit uses nothing but label
availability (`unknown` and its reason), so its output does not depend on later tag outcomes.
"""
from . import config, split

TRAIN = (split.TRAIN.start, split.TRAIN.end)
HUMAN = "e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0"
JOIN = "edits e JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id"
PENDING = ("(d.category NOT IN ('temporary', 'ip') AND "
           "(d.resolved_at IS NULL OR d.resolved_at >= e.received_ts))")
LABELS = "JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id"
TAG = ("COUNT(*) AS edits, SUM(l.state = 'tag_observed') AS tagged, SUM(l.state = 'unknown') AS unknown, "
       "ROUND(100.0 * SUM(l.state = 'tag_observed') / NULLIF(SUM(l.state <> 'unknown'), 0), 2) AS tag_pct")
# A missing revision shows at the NEXT stored edit of its page, usually after the gap. Its own time is
# taken from the next stored revision number of the wiki.
IN_GAP = ("EXISTS (SELECT 1 FROM collection_gaps g WHERE g.kind = 'stream_data_gap' AND "
          "t >= g.gap_start_ts AND t < g.gap_end_ts)")
CHAIN = ("WITH pairs AS (SELECT wiki, old_rev_id, LAG(rev_id) OVER (PARTITION BY wiki, page_key "
         "ORDER BY rev_id) AS previous FROM edits), "
         "missing AS (SELECT wiki, (SELECT n.event_ts FROM edits n WHERE n.wiki = p.wiki "
         "AND n.rev_id > p.old_rev_id ORDER BY n.rev_id LIMIT 1) AS t "
         "FROM pairs p WHERE previous IS NOT NULL AND old_rev_id <> previous), "
         f"m AS (SELECT wiki, {IN_GAP} AS in_gap, COUNT(*) AS missing FROM missing GROUP BY 1, 2), "
         f"e AS (SELECT wiki, {IN_GAP} AS in_gap, COUNT(*) AS edits "
         "FROM (SELECT wiki, event_ts AS t FROM edits) GROUP BY 1, 2) "
         "SELECT e.wiki, e.in_gap, e.edits, COALESCE(m.missing, 0) AS missing_predecessors, "
         "ROUND(1000.0 * COALESCE(m.missing, 0) / e.edits, 2) AS per_1000_edits "
         "FROM e LEFT JOIN m ON m.wiki = e.wiki AND m.in_gap = e.in_gap ORDER BY 1, 2")

# (title, SQL returning one number, expected value)
CHECKS = [
    ("edits without a label", "SELECT COUNT(*) FROM edits e LEFT JOIN edit_labels l ON l.wiki = e.wiki "
     "AND l.rev_id = e.rev_id WHERE l.rev_id IS NULL", 0),
    ("labels without an edit", "SELECT COUNT(*) FROM edit_labels l LEFT JOIN edits e ON e.wiki = l.wiki "
     "AND e.rev_id = l.rev_id WHERE e.rev_id IS NULL", 0),
    ("edits still waiting for a label", "SELECT COUNT(*) FROM label_queue", 0),
    ("matched events not accounted for", "SELECT COALESCE(SUM(events_matched - events_stored - duplicates "
     "- quarantined - dropped_pre_start), 0) FROM collection_sessions", 0),
    ("stored events minus edits", "SELECT (SELECT COALESCE(SUM(events_stored), 0) FROM collection_sessions) "
     "- (SELECT COUNT(*) FROM edits)", 0),
    ("edits outside the collection period", "SELECT COUNT(*) FROM edits WHERE event_ts < (SELECT value + 0.0 "
     "FROM collection_meta WHERE key = 'collection_start') OR event_ts > (SELECT value + 0.0 "
     "FROM collection_meta WHERE key = 'collection_end')", 0),
    ("definite labels outside 48-54 h", "SELECT COUNT(*) FROM edit_labels WHERE state <> 'unknown' AND "
     "(observation_age_s IS NULL OR observation_age_s NOT BETWEEN 172800 AND 194400)", 0),
    ("receipt order running backwards", "SELECT COUNT(*) FROM (SELECT received_ts - LAG(received_ts) OVER "
     "(ORDER BY rowid) AS step FROM edits) WHERE step < 0", 0),
    ("page_id missing <> label unknown", "SELECT COUNT(*) FROM edits e " + LABELS +
     " WHERE (e.page_id IS NULL) <> (l.state = 'unknown')", 0),
    ("labels recorded before their edit was received", "SELECT COUNT(*) FROM edits e " + LABELS +
     " WHERE l.checked_at <= e.received_ts", 0),
    ("quarantined revisions stored later", "SELECT COUNT(*) FROM quarantine q JOIN edits e "
     "ON e.wiki = q.wiki AND e.rev_id = q.rev_id", 0),
]

# (title, SQL, parameters); every query touching l.state = 'tag_observed' is bound to TRAIN
TABLES = [
    ("Edits per day: human and bot",
     f"SELECT e.wiki, date(e.event_ts, 'unixepoch') AS day, SUM({HUMAN}) AS human, "
     f"COUNT(*) - SUM({HUMAN}) AS bot, SUM(e.received_ts - e.event_ts > {config.LATE_RECEIPT_S}) AS late "
     f"FROM {JOIN} GROUP BY 1, 2 ORDER BY 1, 2", ()),
    ("Human edits by split part (event_ts) and how many fall elsewhere by received_ts",
     "SELECT e.wiki, CASE " + " ".join(
         f"WHEN e.event_ts >= {p.start} AND e.event_ts < {p.end} THEN '{p.name}'"
         for p in split.PARTS.values()) + " ELSE 'outside' END AS part, COUNT(*) AS edits, "
     "SUM(date(e.event_ts, 'unixepoch') <> date(e.received_ts, 'unixepoch')) AS other_receipt_day "
     f"FROM {JOIN} WHERE {HUMAN} GROUP BY 1, 2 ORDER BY 1, MIN(e.event_ts)", ()),
    ("Label availability per day",
     "SELECT e.wiki, date(e.event_ts, 'unixepoch') AS day, COUNT(*) AS edits, "
     "SUM(l.state = 'unknown') AS unknown, "
     "ROUND(100.0 * SUM(l.state = 'unknown') / COUNT(*), 2) AS unknown_pct, "
     "SUM(COALESCE(l.reason, '') = 'request_failed') AS request_failed, "
     "SUM(COALESCE(l.reason, '') = 'revision_not_found') AS revision_not_found "
     f"FROM edits e {LABELS} GROUP BY 1, 2 ORDER BY 1, 2", ()),
    ("Unknown labels by edit type and editor category (human)",
     "SELECT e.wiki, e.edit_type, d.category, COUNT(*) AS edits, "
     "SUM(COALESCE(l.reason, '') = 'revision_not_found') AS not_found, "
     "ROUND(100.0 * SUM(COALESCE(l.reason, '') = 'revision_not_found') / COUNT(*), 2) AS not_found_pct "
     f"FROM {JOIN} {LABELS} WHERE {HUMAN} GROUP BY 1, 2, 3 ORDER BY 6 DESC", ()),
    ("Clock: receipt before the edit time, by session",
     "SELECT session_id, COUNT(*) AS edits, SUM(received_ts < event_ts) AS received_before_edit, "
     "ROUND(MIN(received_ts - event_ts), 2) AS min_lag_s FROM edits GROUP BY 1", ()),
    ("Missing page predecessors inside and outside logged stream gaps", CHAIN, ()),
    ("Silences over two minutes between consecutive receipts, by day",
     "SELECT date(t, 'unixepoch') AS day, COUNT(*) AS silences, ROUND(SUM(t - p) / 60, 1) AS minutes, "
     "ROUND(MAX(t - p) / 60, 1) AS longest FROM (SELECT received_ts AS t, LAG(received_ts) OVER "
     "(ORDER BY received_ts) AS p FROM edits) WHERE t - p > 120 GROUP BY 1", ()),
    ("Stream connection time per day, % of the collection period in that day",
     "WITH p AS (SELECT (SELECT value + 0.0 FROM collection_meta WHERE key = 'collection_start') AS a, "
     "(SELECT value + 0.0 FROM collection_meta WHERE key = 'collection_end') AS z), "
     "days AS MATERIALIZED (SELECT DISTINCT CAST(event_ts / 86400 AS INTEGER) * 86400.0 AS s FROM edits), "
     "c AS MATERIALIZED (SELECT n.connected_at AS a, COALESCE(n.disconnected_at, s.ended_at) AS z, "
     "n.events_seen > 0 OR n.disconnected_at IS NULL AS delivering "     # crash: counter never written
     "FROM stream_connections n JOIN collection_sessions s ON s.session_id = n.session_id), "
     "x AS (SELECT s, MIN(c.z, s + 86400, p.z) - MAX(c.a, s, p.a) AS up, delivering, "
     "MIN(s + 86400, p.z) - MAX(s, p.a) AS span FROM days, p, c WHERE c.a < s + 86400 AND c.z > s) "
     "SELECT date(s, 'unixepoch') AS day, ROUND(100 * SUM(MAX(up, 0)) / MAX(span), 2) AS connected_pct, "
     "ROUND(100 * SUM(CASE WHEN delivering THEN MAX(up, 0) ELSE 0 END) / MAX(span), 2) "
     "AS delivering_pct FROM x GROUP BY s ORDER BY s", ()),
    ("Edits whose editor category was not yet recorded at receipt",
     f"SELECT e.wiki, COUNT(*) AS edits, SUM({PENDING}) AS pending, "
     f"ROUND(100.0 * SUM({PENDING}) / COUNT(*), 2) AS pct FROM {JOIN} GROUP BY 1", ()),
    ("Concentration of human edits over editors",
     "SELECT wiki, MAX(m) AS editors, MAX(t) AS edits, "
     "ROUND(100.0 * SUM(CASE WHEN r <= m * 0.01 THEN n END) / MAX(t), 1) AS top_1pct_share FROM "
     "(SELECT wiki, n, ROW_NUMBER() OVER (PARTITION BY wiki ORDER BY n DESC) AS r, "
     "COUNT(*) OVER (PARTITION BY wiki) AS m, SUM(n) OVER (PARTITION BY wiki) AS t FROM "
     f"(SELECT e.wiki AS wiki, COUNT(*) AS n FROM {JOIN} WHERE {HUMAN} GROUP BY e.wiki, e.editor_id)) "
     "GROUP BY 1", ()),
    ("Training part only: outcome by editor category (human)",
     f"SELECT e.wiki, d.category, {TAG} FROM {JOIN} {LABELS} "
     f"WHERE {HUMAN} AND e.event_ts >= ? AND e.event_ts < ? GROUP BY 1, 2", TRAIN),
    ("Training part only: outcome by edit type (human)",
     f"SELECT e.wiki, e.edit_type, {TAG} FROM {JOIN} {LABELS} "
     f"WHERE {HUMAN} AND e.event_ts >= ? AND e.event_ts < ? GROUP BY 1, 2", TRAIN),
    ("Training part only: outcome by day (human)",
     f"SELECT e.wiki, date(e.event_ts, 'unixepoch') AS day, {TAG} FROM {JOIN} {LABELS} "
     f"WHERE {HUMAN} AND e.event_ts >= ? AND e.event_ts < ? GROUP BY 1, 2", TRAIN),
]


def run(conn):
    """Return (Markdown report, names of failed checks)."""
    lines, failed = ["# Database audit", "", "| check | found | expected | |", "|---|---|---|---|"], []
    integrity = conn.execute("PRAGMA quick_check").fetchone()[0]
    broken_fk = len(conn.execute("PRAGMA foreign_key_check").fetchall())
    results = [("quick_check", integrity, "ok"), ("foreign key violations", broken_fk, 0)]
    results += [(title, conn.execute(sql).fetchone()[0], expected) for title, sql, expected in CHECKS]
    for title, found, expected in results:
        ok = found == expected
        lines.append(f"| {title} | {found} | {expected} | {'ok' if ok else 'FAIL'} |")
        if not ok:
            failed.append(title)
    for title, sql, params in TABLES:
        cur = conn.execute(sql, params)
        names = [c[0] for c in cur.description]
        lines += ["", f"## {title}", "", "| " + " | ".join(names) + " |", "|---" * len(names) + "|"]
        lines += ["| " + " | ".join("" if v is None else str(v) for v in row) + " |" for row in cur]
    return "\n".join(lines) + "\n", failed
