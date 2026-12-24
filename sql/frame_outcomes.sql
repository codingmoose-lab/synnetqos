-- What happened to the frames of every scenario under each receive path.
SELECT r.experiment, s.service, s.users, coalesce(s.variation, '') AS variation, r.receiver, r.timer_ms,
       sum(r.frames) AS frames,
       sum(r.on_time) AS on_time,
       sum(r.lost_on_radio) AS lost_on_radio,
       sum(r.discarded) AS discarded,
       sum(r.late_on_radio) AS late_on_radio,
       sum(r.given_up) AS given_up,
       sum(r.held) AS held,
       avg((r.on_time >= 0.99 * r.frames)::DOUBLE) AS satisfied_users,
       sum(r.packets_out_of_order)::DOUBLE / sum(r.packets_delivered) AS out_of_order_share
FROM receivers r
JOIN scenarios s USING (experiment, scenario)
WHERE r.experiment IN ('users', 'variations', 'timers')
GROUP BY ALL
ORDER BY ALL;
