-- Milliseconds per second and user during which later packets waited, by what the receiver was waiting for.
SELECT s.service, s.users, r.receiver, r.timer_ms,
       1000 * sum(r.recovery_wait_ms) / sum(r.measured_ms) AS recovery,
       1000 * sum(r.radio_loss_wait_ms) / sum(r.measured_ms) AS radio_loss,
       1000 * sum(r.discard_wait_ms) / sum(r.measured_ms) AS discard,
       sum(r.holds) AS holds,
       sum(r.expiries) AS expiries
FROM receivers r
JOIN scenarios s USING (experiment, scenario)
WHERE r.experiment = 'users'
GROUP BY ALL
ORDER BY ALL;
