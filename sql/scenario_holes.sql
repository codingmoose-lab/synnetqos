-- Hole records of one experiment with the scenario they belong to.
SELECT s.service, s.users, coalesce(s.variation, '') AS variation, h.*
FROM holes h
JOIN scenarios s USING (experiment, scenario)
WHERE h.experiment = $experiment
ORDER BY h.scenario, h.seed, h."user", h.detected_us;
