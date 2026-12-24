-- Holes that were never filled, by cause, with the frames simulated in the same cells.
SELECT h.experiment, s.service, s.users, coalesce(s.variation, '') AS variation, h.fate,
       count(*) AS holes,
       avg(h.next_deadline_ms) AS mean_slack_ms
FROM holes h
JOIN scenarios s USING (experiment, scenario)
WHERE h.fate <> 'arrived'
GROUP BY ALL
ORDER BY ALL;
