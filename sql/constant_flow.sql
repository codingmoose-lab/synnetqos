-- Constant flow with random losses: hold share, holds per second, late packets and exact-length silences.
WITH flow AS (
    SELECT s.losses_per_second, r.*
    FROM receivers r JOIN scenarios s USING (experiment, scenario)
    WHERE r.experiment = 'constant_flow'
),
radio AS (
    SELECT scenario, seed, delay_p50_ms AS radio_delay_ms FROM flow WHERE receiver = 'immediate'
),
exact AS (
    SELECT scenario, seed, timer_ms, sum(times) AS exact_silences
    FROM silences
    WHERE receiver = 'pdcp_reordering' AND silence_us = 1000 * timer_ms
    GROUP BY ALL
)
SELECT f.losses_per_second, f.timer_ms, f.seed,
       f.radio_loss_wait_ms / f.measured_ms AS hold_share,
       1000.0 * f.expiries / f.measured_ms AS holds_per_second,
       f.held::DOUBLE / (f.on_time + f.held + f.given_up) AS late_share,
       1000.0 * coalesce(e.exact_silences, 0) / f.measured_ms AS exact_silences_per_second,
       r.radio_delay_ms
FROM flow f
JOIN radio r USING (scenario, seed)
LEFT JOIN exact e USING (scenario, seed, timer_ms)
WHERE f.receiver = 'pdcp_reordering'
ORDER BY ALL;
