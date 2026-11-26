-- Q-E10. How are bot edits marked, and how do they differ from human edits? All edits by marking: the event's bot
-- flag and the account's bot group, both, one of them, or neither (human). Bot = flag or group, as in Q1, Q3 and
-- the exploration. Removals and no change are counted among edits of existing pages (new pages have no old length).
SELECT CASE WHEN e.bot_flag = 1 AND COALESCE(d.groups_bot, 0) = 1 THEN 'flag and group'
            WHEN e.bot_flag = 1 THEN 'flag only'
            WHEN COALESCE(d.groups_bot, 0) = 1 THEN 'group only'
            ELSE 'human' END AS marking,
       COUNT(*) AS edits,
       COUNT(DISTINCT e.editor_id) AS accounts,
       SUM(l.state = 'tag_observed') AS tagged,
       SUM(l.state <> 'unknown') AS definite,
       SUM(l.state = 'unknown') AS unknown,
       SUM(e.minor) AS minor,
       SUM(e.comment_empty) AS empty,
       SUM(e.edit_type = 'new') AS new_pages,
       SUM(e.len_old IS NOT NULL) AS existing,
       SUM(e.len_new < e.len_old) AS removals,
       SUM(e.len_new = e.len_old) AS no_change,
       SUM(e.received_ts - e.event_ts > :late_s) AS late
FROM edits e
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
WHERE e.wiki = :wiki AND e.event_ts >= :start AND e.event_ts < :end
GROUP BY 1
