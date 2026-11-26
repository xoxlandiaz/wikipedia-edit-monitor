-- Q-E8. How long after the edit did the collector receive it? All edits of the wiki, bots included.
SELECT CASE WHEN e.received_ts - e.event_ts < 10 THEN 'under 10 s'
            WHEN e.received_ts - e.event_ts < 60 THEN '10-60 s'
            WHEN e.received_ts - e.event_ts < 600 THEN '1-10 min'
            WHEN e.received_ts - e.event_ts < 3600 THEN '10-60 min'
            ELSE '1 h or more' END AS delay,
       COUNT(*) AS edits,
       MAX(e.received_ts - e.event_ts) AS longest_s
FROM edits e
WHERE e.wiki = :wiki
GROUP BY delay
ORDER BY MIN(e.received_ts - e.event_ts)
