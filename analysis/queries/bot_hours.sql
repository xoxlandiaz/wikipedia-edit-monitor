-- Q-E12. When do bots edit? Bot and human edits by UTC day and hour of the edit (day = days since 1970-01-01).
SELECT CAST(e.event_ts / 86400 AS INTEGER) AS day,
       CAST(strftime('%H', e.event_ts, 'unixepoch') AS INTEGER) AS hour,
       SUM(e.bot_flag = 1 OR COALESCE(d.groups_bot, 0) = 1) AS bot,
       SUM(e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0) AS human
FROM edits e
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
WHERE e.wiki = :wiki AND e.event_ts >= :start AND e.event_ts < :end
GROUP BY day, hour
ORDER BY day, hour
