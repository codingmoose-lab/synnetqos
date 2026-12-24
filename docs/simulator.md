# NR downlink simulator

`simulators/nr_downlink/` holds a slot-level simulator of the downlink of one NR sector in C++20. It needs only the standard library. A run simulates a cell once, stores its transport blocks and replays any number of receive paths over them. In RLC unacknowledged mode nothing above HARQ returns to the gNB, so the replay is exact.

```bash
python -c "from pathlib import Path; from synnetqos.downlink import build; print(build(Path('.')))"
build/nr_downlink OUTPUT_FOLDER --holes SETTINGS_FILE [SETTINGS_FILE ...]
```

A settings file has one `key = value` per line, and `receiver` lines may repeat. `scripts/02_simulate_cells.py` writes these files from `config/downlink_cells.toml`. Unknown keys stop the program with the file name and line number.

```
scenario = example
seed = 101
users = 6
receiver = immediate 0
receiver = pdcp_reordering 100
receiver = harq_indicator 8 wait=3.5
```

## Cell

- **Sites.** Nineteen sites with three sectors stand on a hexagonal grid. Users are placed at random in the central hexagon, at least 10 m from the site, and attach to the sector that they receive best. All users are outdoors. Those of one cell share the resources of a single sector.
- **Path loss.** Path loss, line-of-sight probability, shadowing and the horizontal sector pattern follow the urban microcell model of TR 38.901. The base station is 10 m high and the user 1.5 m. The serving link has `beam_gain_db` more gain than its neighbours.
- **Interference.** The six strongest neighbours switch on and off at random in `neighbour_band_parts` separate parts of the band, on average for `neighbour_on_slots` slots. The others add their mean power.
- **Fading.** Each subband of 5 MHz and each receive branch has its own Rayleigh process, a sum of eight sinusoids after Clarke. The branches of a layer are combined.
- **Effective SNR.** The SNR of a block is that of a flat channel with the same mean of $\log_2(1+\mathrm{SNR})$ over the subbands.
- **Block errors.** The block error rate is $\frac{1}{1+e^{3(\gamma-\gamma_{50})}}$ with the SNR $\gamma$ in decibels. The point $\gamma_{50}$ is the SNR at which the spectral efficiency of the coding scheme equals 75% of $\log_2(1+\mathrm{SNR})$. Coding schemes come from Table 5.1.3.1-2 of TS 38.214.

## Scheduling and HARQ

- **Channel quality.** A user measures its SNR every `quality_period_slots` slots, and the gNB uses the value `quality_delay_slots` slots later. An outer loop moves a margin until the share `target_error_rate` of the first transmissions fails.
- **Order.** Retransmissions come first, the oldest at the front. New data is ranked by waiting time multiplied by the rate relative to its average (`delay`), the rate relative to its average (`proportional`) or time since the last grant (`round_robin`). A user gets one block per slot and at most `users_per_slot` users share a slot.
- **Timing.** A block is decoded `decode_delay_us` after the end of its slot. The feedback uses the next uplink slot that starts at least `feedback_delay_slots` later, and the gNB reacts after `scheduling_delay_slots`.
- **Combining.** The SNR of a retransmission adds to that of the earlier transmissions of the block.
- **Errors.** A user misses a grant with the probability `missed_grant` and then sends no feedback. The gNB reads the silence as positive feedback with the probability `missed_grant_as_ack` and otherwise as negative. Decoded and failed blocks are misread with `ack_as_nack` and `nack_as_ack`.
- **End of a block.** A process becomes free after positive feedback or `max_transmissions` transmissions. A block that has not been decoded by then is lost.

## Traffic and packets

Video frames arrive at `frames_per_second` with a truncated normal size and jitter, as in TR 38.838. A frame is split into packets of `packet_bytes`. Constant traffic has one packet per frame every `packet_interval_ms`. Every packet or part of a packet in a transport block carries `header_bytes` of headers.

Packets get their PDCP number on arrival at the gNB. A packet that has waited for `discard_ms` is dropped unless a part of it has been sent. The numbers of dropped packets are attached to the next block, which only the drop notice rule reads.

## Receive paths

| Line in a settings file | Receive path |
|---|---|
| `immediate 0` | complete packets go to the application at once |
| `rlc_reordering T` | LTE-type path, TS 36.322 clause 5.1.2.2, one RLC unit per block |
| `pdcp_reordering T` | NR path, TS 38.322 clause 5.2.2.2 and TS 38.323 clause 5.2.2 |
| `pdcp_reordering T numbered_at_transmission` | NR path in which dropped packets never had a number |
| `discard_notice T` | NR path that learns the numbers of dropped packets from the next block |
| `harq_indicator T [wait=W]` | NR path that stops waiting when no process can still fill the hole, at the earliest after `W` |
| `decision_tree T above=S` | NR path that gives up a new hole if the tree estimates a share above `S` of such holes to be permanent |
| `fate_known T` | NR path that knows which packets never arrive |

`T` and `W` are in milliseconds. `decision_tree` needs the setting `release_tree`, a file written by `synnetqos.release_tree.simulator_file`.

## Random numbers

The generator is xoshiro256** seeded through splitmix64. Every user has separate streams for its place, traffic, fading, interference and decoding. The streams depend only on the seed and the number of the user. Adding a user or changing a setting leaves all other draws as they were.

## What the simulator leaves out

There is no handover, no code block group retransmission, no uplink data and no RLC acknowledged mode. Layers do not interfere with each other apart from the loss of one branch. Control channels take a fixed part of the slot. Neighbour cells are independent of the load in the simulated cell.

## Verification

- `tests/reference_receivers.py` is a second implementation of all receive paths, written from the standard texts. It gives the same delivery times as the C++ code on random traces.
- `tests/test_receive_paths.py` also works through short examples by hand.
- `tests/test_experiments.py` checks that receive paths do not change the radio link and that a user keeps its place and traffic when others are added.
- `src/synnetqos/lena_xr.py` replays the LTE-type path over the RLC units of 5G-LENA video cells and compares the deliveries with those of the 5G-LENA receiver.
- The program was built with GCC and Clang, with strict warnings, and with the address and undefined behaviour sanitizers.
