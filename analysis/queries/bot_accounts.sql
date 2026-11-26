-- Q-E11. How many bots do the work? Edits of each bot account (flag or group), most active first, with the edits
-- made without the event's bot flag; no identifier is returned.
SELECT COUNT(*) AS edits, SUM(e.bot_flag) AS flagged, SUM(l.state = 'tag_observed') AS tagged,
       SUM(l.state <> 'unknown') AS definite,
       SUM(e.bot_flag = 0) AS unflagged, SUM(e.bot_flag = 0 AND l.state = 'tag_observed') AS unflagged_tagged
FROM edits e
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
WHERE e.wiki = :wiki AND e.event_ts >= :start AND e.event_ts < :end
  AND (e.bot_flag = 1 OR COALESCE(d.groups_bot, 0) = 1)
GROUP BY e.editor_id
ORDER BY edits DESC
