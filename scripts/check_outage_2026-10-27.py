"""Read-only check of the 26-27 Oct stream trouble: 10-minute counts and logged gaps."""
import sqlite3
c = sqlite3.connect("file:data/assessed/wikimon.sqlite?mode=ro", uri=True)
q = lambda s, *a: c.execute(s, a).fetchall()
print("gaps since 26 Oct 18:00Z (kind, start, end, seconds):")
for r in q("""SELECT kind, datetime(gap_start_ts,'unixepoch'), datetime(gap_end_ts,'unixepoch'), ROUND(seconds)
              FROM collection_gaps WHERE gap_end_ts >= strftime('%s','2026-10-26 18:00') ORDER BY gap_start_ts"""):
    print(*r)
print("10-min counts by edit time (UTC), enwiki / ruwiki, 26 Oct 18:00 - 27 Oct 12:00:")
for r in q("""SELECT strftime('%Y-%m-%d %H:', event_ts, 'unixepoch') || (CAST(strftime('%M', event_ts, 'unixepoch') AS INT) / 10) || '0' AS t,
                     SUM(wiki='enwiki'), SUM(wiki='ruwiki'), ROUND(AVG(received_ts - event_ts))
              FROM edits WHERE event_ts >= strftime('%s','2026-10-26 18:00') AND event_ts < strftime('%s','2026-10-27 12:00')
              GROUP BY t ORDER BY t"""):
    print(*r)
print("labels by state/reason, checked since 26 Oct 18:00Z:")
print(q("""SELECT state, reason, COUNT(*) FROM edit_labels WHERE checked_at >= strftime('%s','2026-10-26 18:00') GROUP BY 1,2"""))
