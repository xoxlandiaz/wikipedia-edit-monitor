-- Q-E5. How large are the changes? Human edits by exact size change in bytes and label state.
-- A missing old length (a new page) counts as 0; edits without a new length are left out.
SELECT e.len_new - COALESCE(e.len_old, 0) AS delta, l.state, COUNT(*) AS edits
FROM edits e
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
WHERE e.wiki = :wiki AND e.event_ts >= :start AND e.event_ts < :end
  AND e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0 AND e.len_new IS NOT NULL
GROUP BY delta, l.state
