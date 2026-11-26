-- Q-E4. Who edits? Human edits and editors by account category, with the label states.
-- unknown, IP and unresolved accounts form one group "other", as in Q3.
SELECT CASE WHEN d.category IN ('permanent', 'temporary') THEN d.category ELSE 'other' END AS category,
       COUNT(*) AS edits,
       COUNT(DISTINCT e.editor_id) AS editors,
       SUM(l.state = 'tag_observed') AS tagged,
       SUM(l.state <> 'unknown') AS definite
FROM edits e
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
WHERE e.wiki = :wiki AND e.event_ts >= :start AND e.event_ts < :end
  AND e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0
GROUP BY 1
ORDER BY edits DESC
