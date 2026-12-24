# Result tables

The simulator output is stored as Parquet files under `results/nr_downlink/`. Each experiment has its own files, named `<experiment>_<table>.parquet`. DuckDB joins them as one star schema with a table of scenarios in the centre.

```
users ───────┐
receivers ───┼── scenarios
holes ───────┤
silences ────┘
```

| Table | One row for | Keys |
|---|---|---|
| `scenarios` | a cell configuration with all its settings | experiment, scenario |
| `users` | a user in a cell | experiment, scenario, seed, user |
| `receivers` | a user, receive path and timer | the same and receiver, timer_ms |
| `holes` | a run of missing packets seen by a user | the same as `users` and detected_us, first_count |
| `silences` | a length of delivery interval in a constant flow | the same as `receivers` and silence_us |

| Experiment | Cells | Purpose |
|---|---|---|
| `training` | 2, 4, 6 and 8 users, both services, 60 cells each | fits the decision tree and supplies the timer rule |
| `users` | 1 to 12 users, both services, 100 cells each | satisfied and supported users |
| `timers` | 6 users, both services, 100 cells each | frames lost for every configurable timer up to 200 ms |
| `variations` | 6 virtual reality users, 11 changed settings, 100 cells each | other cell settings |
| `constant_flow` | one packet per millisecond, 8 loss rates, 20 cells each | test of the closed form |

`timeline_packets.parquet` holds the packets of Figure 1, and `release_tree_depth.csv` the cross-validation of the decision tree.

## Columns

**receivers**

| Column | Meaning |
|---|---|
| `frames`, `on_time` | frames that arrived at the gNB in the measured time, and those complete at the application within the delay budget |
| `lost_on_radio`, `discarded`, `late_on_radio` | frames with a packet lost over the air, frames with a packet dropped by the gNB, frames decoded after the budget |
| `given_up`, `held` | frames with a decoded packet that the receiver refused, and frames handed over after the budget although they were decoded in time |
| `packets_delivered`, `packets_given_up`, `packets_out_of_order` | packets handed over, refused, and handed over behind a later packet |
| `holds`, `expiries`, `early_releases` | timer starts, expiries, and releases before the expiry |
| `recovery_wait_ms`, `radio_loss_wait_ms`, `discard_wait_ms` | time on hold by the fate of the first missing packet |
| `delay_p50_ms`, `delay_p95_ms`, `delay_p99_ms` | quantiles of the frame delay, empty if they fall on a frame that never arrives |

**users**

| Column | Meaning |
|---|---|
| `mean_snr_db`, `distance_m`, `line_of_sight` | radio link of the user |
| `packets`, `packets_arrived` | packets offered in the measured time, and those decoded completely |
| `harq_exhausted`, `nack_read_as_ack`, `missed_grant_read_as_ack` | packets lost after the last transmission, through a misread negative feedback, and through a missed grant |
| `discarded` | packets dropped by the gNB |
| `first_transmissions`, `failed_first_transmissions`, `missed_grants` | HARQ counts of the whole run |
| `resource_blocks`, `cell_resource_use` | resource blocks used by the user, and share of the blocks used in the cell |

**holes**

| Column | Meaning |
|---|---|
| `missing_packets` | length of the hole |
| `pending_processes`, `most_grants`, `oldest_pending_ms` | undecoded HARQ processes, their largest number of grants, and the age of the oldest one |
| `silence_before_ms` | time since the last packet that raised the highest number |
| `recent_holes` | holes detected in the preceding 100 ms |
| `quality_offset_db` | last measured SNR minus the mean of all earlier measurements |
| `last_mcs` | modulation and coding scheme of the last grant |
| `fate`, `recovery_ms` | whether and when the first missing packet arrived, unknown to the receiver at that time |
| `frame`, `frame_decoded_on_time` | frame of the first missing packet, and whether all its packets were decoded within the budget |
| `next_deadline_ms` | time to the deadline of the first frame that the hole can still delay |

## Queries

All comparisons start from the queries in `sql/`. A table can also be read directly:

```python
from pathlib import Path
from synnetqos.results_store import connect

store = connect(Path("."))
question = (
    "SELECT s.users, r.receiver, r.timer_ms, avg(r.on_time / r.frames) AS on_time "
    "FROM receivers r JOIN scenarios s USING (experiment, scenario) "
    "WHERE r.experiment = 'users' AND s.service = 'vr' AND r.timer_ms IN (0, 100) "
    "GROUP BY ALL ORDER BY ALL"
)
print(store.execute(question).df())
```

## Comparison tables

`scripts/04_compare_receivers.py` and `scripts/05_compare_lena_runs.py` write these files under `results/analysis/`.

| File | Content | Shown in |
|---|---|---|
| `satisfied_users.csv`, `supported_users.csv` | satisfied share at every load and supported users, with 95% intervals | Figure 5 |
| `frame_outcomes.csv` | frames by outcome for every scenario and receive path | |
| `frame_loss_by_timer.csv` | simulated and calculated loss for every timer | Figure 4 |
| `hold_causes.csv` | time on hold by cause | Figure 6 |
| `constant_flow.csv` | simulated and calculated holds, late packets and silences | Figure 3 |
| `timer_choices.csv`, `variation_choices.csv` | chosen timers and the loss of every release rule | |
| `choices_from_few_cells.csv` | timers chosen from the records of 1 to 40 cells | |
| `release_tree_scores.csv` | scores of the decision tree on separate cells | |
| `link_records.csv`, `lost_holes.csv` | radio link totals and permanent holes by cause | |
| `lena_silences.csv`, `lena_silences_by_receiver.csv`, `lena_timer_events.csv` | archived 5G-LENA runs | Figure 7 |
| `lena_xr_agreement.csv` | frames for which the replay and 5G-LENA differ | |
| `lena_xr_receivers.csv` | frames on time and satisfied users in the 5G-LENA video cells | |
| `lena_xr_held_frames.csv` | counted and calculated late frames behind permanent holes | |

The tables under `results/ns3_lena/` are described in `simulators/ns3_lena/README.md`.
