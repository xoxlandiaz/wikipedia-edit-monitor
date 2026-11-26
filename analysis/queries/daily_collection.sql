-- Q-E1. What was collected each UTC day of the edit, and what happened to the labels?
-- One row per wiki and day; bots counted with everything known about them (event flag or bot group).
-- Label states are counted for human edits only, the edits that Q1-Q3 use.
SELECT e.wiki,
       date(e.event_ts, 'unixepoch') AS day,
       SUM(e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0) AS human,
       SUM(e.bot_flag = 1 OR COALESCE(d.groups_bot, 0) = 1) AS bot,
       SUM(e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0 AND l.state = 'tag_observed') AS tag_observed,
       SUM(e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0 AND l.state = 'tag_not_observed') AS tag_not_observed,
       SUM(e.bot_flag = 0 AND COALESCE(d.groups_bot, 0) = 0 AND l.state = 'unknown') AS unknown,
       SUM(e.received_ts - e.event_ts > :late_s) AS late
FROM edits e
JOIN editors d ON d.wiki = e.wiki AND d.editor_id = e.editor_id
LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
GROUP BY e.wiki, day
ORDER BY e.wiki, day
