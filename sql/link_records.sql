-- Radio link and HARQ totals of every scenario.
SELECT u.experiment, s.service, s.users, coalesce(s.variation, '') AS variation,
       count(*) AS user_runs,
       median(u.mean_snr_db) AS median_snr_db,
       sum(u.packets) AS packets,
       sum(u.harq_exhausted) AS harq_exhausted,
       sum(u.nack_read_as_ack) AS nack_read_as_ack,
       sum(u.missed_grant_read_as_ack) AS missed_grant_read_as_ack,
       sum(u.discarded) AS discarded,
       sum(u.failed_first_transmissions)::DOUBLE / sum(u.first_transmissions) AS first_block_error,
       avg(u.cell_resource_use) AS resource_use
FROM users u
JOIN scenarios s USING (experiment, scenario)
WHERE u.experiment <> 'constant_flow'
GROUP BY ALL
ORDER BY ALL;
