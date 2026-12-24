-- Frames on time for every user, load, receive path and cell of the user-count experiment.
SELECT s.service, s.users, r.seed, r."user", r.receiver, r.timer_ms, r.frames, r.on_time
FROM receivers r
JOIN scenarios s USING (experiment, scenario)
WHERE r.experiment = 'users'
ORDER BY s.service, s.users, r.seed, r."user", r.receiver, r.timer_ms;
