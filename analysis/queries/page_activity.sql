-- Q-E7. How concentrated are the pages? Number of human edits of each page (stored title; no title is returned).
SELECT COUNT(*) AS edits, SUM(l.state = 'tag_observed') AS tagged, SUM(l.state <> 'unknown') AS definite
FROM edits e
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
WHERE e.wiki = :wiki AND e.event_ts >= :start AND e.event_ts < :end
  AND e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0
GROUP BY e.page_key
