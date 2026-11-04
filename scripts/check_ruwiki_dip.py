"""Read-only check of the ruwiki 24 Oct dip: hourly counts, gaps, quarantine."""
import sqlite3
c = sqlite3.connect("file:data/assessed/wikimon.sqlite?mode=ro", uri=True)
q = lambda s, *a: c.execute(s, a).fetchall()
print("gaps:", q("SELECT kind, datetime(gap_start_ts,'unixepoch'), seconds, note FROM collection_gaps"))
print("quarantine:", q("SELECT wiki, reason, COUNT(*) FROM quarantine GROUP BY 1, 2"))
print("hourly (UTC) 23-25 Oct, enwiki / ruwiki:")
rows = q("""SELECT strftime('%Y-%m-%d %H', event_ts, 'unixepoch') h,
                   SUM(wiki='enwiki'), SUM(wiki='ruwiki')
            FROM edits WHERE event_ts >= strftime('%s','2026-10-23') AND event_ts < strftime('%s','2026-10-26')
            GROUP BY h ORDER BY h""")
for r in rows:
    print(*r)
