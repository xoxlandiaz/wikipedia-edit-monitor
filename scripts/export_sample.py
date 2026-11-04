"""Export a small random sample of the assessed database to CSV (read-only).

Usage: python scripts/export_sample.py [--db data/assessed/wikimon.sqlite] [--n 500]
Writes data/samples/sample_edits_<UTC date>.csv and daily_summary_<UTC date>.csv.
The database is opened with mode=ro, so the running collector is not affected.
"""
import argparse
import csv
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

EDITS_SQL = """
SELECT e.wiki, e.rev_id, e.old_rev_id, p.title, e.page_id, e.edit_type,
       datetime(e.event_ts, 'unixepoch') AS edit_time_utc,
       ROUND(e.received_ts - e.event_ts, 1) AS receipt_delay_s,
       e.editor_id, v.editor_category, v.is_bot, e.minor, e.patrolled,
       e.len_old, e.len_new, e.len_new - e.len_old AS len_diff, e.comment_empty,
       l.state AS label_state, l.reason AS label_reason,
       ROUND(l.observation_age_s / 3600.0, 2) AS label_age_h
FROM (SELECT * FROM edits WHERE wiki = ? ORDER BY random() LIMIT ?) e
JOIN pages p ON p.page_key = e.page_key
JOIN v_edits v ON v.wiki = e.wiki AND v.rev_id = e.rev_id
LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
ORDER BY e.event_ts
"""


def write_csv(path, cur):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:   # BOM so Excel shows Cyrillic
        w = csv.writer(f)
        w.writerow([d[0] for d in cur.description])
        rows = cur.fetchall()
        w.writerows(rows)
    return len(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/assessed/wikimon.sqlite")
    ap.add_argument("--n", type=int, default=500, help="random edits per wiki")
    ap.add_argument("--out", default="data/samples")
    args = ap.parse_args()

    conn = sqlite3.connect(f"file:{Path(args.db).as_posix()}?mode=ro", uri=True)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    edits_path = out / f"sample_edits_{day}.csv"
    with open(edits_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        header = None
        total = 0
        for wiki in ("enwiki", "ruwiki"):
            cur = conn.execute(EDITS_SQL, (wiki, args.n))
            if header is None:
                header = [d[0] for d in cur.description]
                w.writerow(header)
            rows = cur.fetchall()
            w.writerows(rows)
            total += len(rows)
    print(f"{edits_path}: {total} rows")

    summary_path = out / f"daily_summary_{day}.csv"
    n = write_csv(summary_path, conn.execute("SELECT * FROM v_daily_collection ORDER BY wiki, day"))
    print(f"{summary_path}: {n} rows")


if __name__ == "__main__":
    main()
