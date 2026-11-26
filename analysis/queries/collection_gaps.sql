-- Q-E2. When was the collector not running, and which stream gaps did it record?
-- Gaps belong to the collector, not to a wiki.
SELECT kind, gap_start_ts, gap_end_ts, seconds, note
FROM collection_gaps
ORDER BY gap_start_ts
