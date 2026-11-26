-- Q-E3. When in the week do people edit? Human edits by UTC weekday (0 = Sunday) and hour of the edit.
SELECT CAST(strftime('%w', e.event_ts, 'unixepoch') AS INTEGER) AS weekday,
       CAST(strftime('%H', e.event_ts, 'unixepoch') AS INTEGER) AS hour,
       COUNT(*) AS edits
FROM edits e
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
WHERE e.wiki = :wiki AND e.event_ts >= :start AND e.event_ts < :end
  AND e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0
GROUP BY weekday, hour
ORDER BY weekday, hour
