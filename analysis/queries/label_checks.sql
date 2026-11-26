-- Q-E9. When was the label observed? Label state and reason of all edits of the wiki, with the age range
-- of the observation (definite labels must lie between 48 and 54 hours).
SELECT l.state, COALESCE(l.reason, '') AS reason, COUNT(*) AS edits,
       MIN(l.observation_age_s) / 3600.0 AS min_age_h,
       MAX(l.observation_age_s) / 3600.0 AS max_age_h,
       AVG(l.observation_age_s) / 3600.0 AS mean_age_h
FROM edit_labels l
WHERE l.wiki = :wiki
GROUP BY l.state, reason
ORDER BY edits DESC
