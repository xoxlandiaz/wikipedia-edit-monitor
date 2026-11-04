"""Read-only health summary: sessions, gaps, daily edits and label states, label queue."""
import sqlite3
import time
c = sqlite3.connect("file:data/assessed/wikimon.sqlite?mode=ro", uri=True)
q = lambda s, *a: c.execute(s, a).fetchall()
now = time.time()
print("now UTC:", time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now)))
print("sessions:", q("""SELECT session_id, datetime(started_at,'unixepoch'), datetime(last_heartbeat_at,'unixepoch'),
                        end_reason, events_stored FROM collection_sessions ORDER BY session_id"""))
print("last edit:", q("SELECT wiki, datetime(MAX(event_ts),'unixepoch'), datetime(MAX(received_ts),'unixepoch') FROM edits GROUP BY wiki"))
print("gaps since 27 Oct 12:00Z:", q("""SELECT kind, datetime(gap_start_ts,'unixepoch'), ROUND(seconds) FROM collection_gaps
                                        WHERE gap_start_ts >= strftime('%s','2026-10-27 12:00') ORDER BY gap_start_ts"""))
print("labels by state/reason:", q("SELECT state, reason, COUNT(*) FROM edit_labels GROUP BY 1, 2 ORDER BY 3 DESC"))
print("label queue: total, overdue (>54h old):",
      q("SELECT COUNT(*), SUM(event_ts < ? - 194400) FROM label_queue", now))
print("daily (wiki, day, edits, tag_observed, tag_not_observed, unknown, not_yet_checked):")
for r in q("SELECT * FROM v_daily_collection ORDER BY wiki, day"):
    print(*r)
