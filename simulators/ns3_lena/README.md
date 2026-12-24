# 5G-LENA runs with different reordering timers

All runs use ns-3.48 with the 5G-LENA module v5.1. The first scenario shows how long the receiver of a second simulator stops delivery after a lost transport block, and how often.

| Component | Version | Git revision |
|---|---|---|
| ns-3 | 3.48 | `d2add90b452d600cfb4859baed8e9ea633519447` |
| 5G-LENA (`contrib/nr`) | 5.1 | `cedceadda17392c90587fb9400eb9b1f8c236713` |

## Constant packet flows

`synnetqos-nr-ue-mobility.cc` places one gNB at 4 GHz with 5 MHz and four users in a square of 100 m. Each user receives one constant UDP flow from 0.4 to 5.0 s, with a packet of 3000 or 1252 bytes every 2 ms (4 ms in some cases). The offered load exceeds the capacity, so many packets are dropped. The runs say nothing about delay or capacity. They are used only to look for holds.

| Series | Runs | Speeds in m s⁻¹ | Timers in ms | Packet schedules | Cases |
|---|---|---|---|---|---|
| Delivery intervals | 33 to 48 | 0, 12 | 100, 70, 35 | common start | 96 |
| Timer events | 49 to 64 | 0, 12 | 100, 35 | common start, staggered start, staggered start with 4 ms | 192 |

The timer is the attribute `ns3::NrRlcUm::ReorderingTimer`, whose default is 100 ms. Shadowing is off.

## Video cells

`synnetqos-nr-xr-cell.cc` places one gNB at 3.5 GHz with 100 MHz and 2, 4 or 6 users within 115 m. Each user receives video frames of 30 Mbit/s at 60 frames per second with the frame sizes and jitter of TR 38.838. The gNB drops packets once the oldest one has waited for more than 10 ms. Twenty cells per load last 10 s and are run with a timer of 100 ms, with a timer of 8 ms and with the attribute `ns3::NrRlcUm::OutOfOrderDelivery`. The RLC units are the same each time. In a few cells the scheduling of 5G-LENA depends on the memory layout of the process, so a repeated run on another computer can give other units there. `run_xr_cells.py` starts all settings of a cell in the same way and stops if their units differ.

| Table in `results/ns3_lena/` | Content |
|---|---|
| `xr_frames.parquet` | arrival, packets and bytes of every frame, and for each receiver setting the packets delivered and the time of the last one, or -1 |
| `xr_units.parquet` | RLC units with the time of transmission, the size and the time of arrival, or -1 for a lost unit |
| `xr_drops.parquet` | packets dropped by the gNB, counted per user from 0 |

The columns `users`, `run` and `user` name the load, the cell and the user. Times are in nanoseconds. `src/synnetqos/lena_xr.py` replays the receive paths over the units.

## Files

| File | Purpose |
|---|---|
| `synnetqos-nr-ue-mobility.cc` | scenario, built from the `scratch` folder of the ns-3 tree |
| `synnetqos-nr-xr-cell.cc` | video cells, built from the `scratch` folder of the ns-3 tree |
| `run_xr_cells.py` | runs the video cells and writes their tables |
| `build_timer_trace.py` | builds the scenario with a record of every start, stop and expiry of the timer |
| `run_timer_cases.py` | runs all cases of a series |
| `read_runs.py` | reads the runs into the tables under `results/ns3_lena/` |
| `run_receiver_tests.sh` | runs the receiver test suite that comes with 5G-LENA |

## Repeat the runs

The commands start from the repository root and expect ns-3.48 with 5G-LENA v5.1 in `~/simulators/ns-3.48`, built with Ninja and Clang on macOS.

```bash
cp simulators/ns3_lena/synnetqos-nr-*.cc ~/simulators/ns-3.48/scratch/
(cd ~/simulators/ns-3.48 && ./ns3 build)
python simulators/ns3_lena/build_timer_trace.py build/lena
python simulators/ns3_lena/run_timer_cases.py intervals build/lena_runs/timers \
    --program ~/simulators/ns-3.48/build/scratch/ns3.48-synnetqos-nr-ue-mobility
python simulators/ns3_lena/run_timer_cases.py events build/lena_runs/raw \
    --program build/lena/ns3.48-synnetqos-nr-ue-mobility
python simulators/ns3_lena/read_runs.py --records build/lena_runs --check
python simulators/ns3_lena/run_xr_cells.py ~/simulators/ns-3.48/build/scratch/ns3.48-synnetqos-nr-xr-cell
```

The script `read_runs.py` compares the new runs with the stored tables. The list `run_files.csv` can differ, because rows of `NrDlDciAssignments.csv` with equal times may change places.

## Read the stored runs

The packet records of the stored runs take about 450 MB and are not part of the repository. `results/ns3_lena/run_files.csv` lists the 960 files behind the tables with their sizes and SHA-256 checksums. With the archive at hand, this command repeats the reading and compares every table:

```bash
python simulators/ns3_lena/read_runs.py --records data/simulated/nr_gap/records.zip --check
```

## Licence

The scenario with constant flows is derived from an example of 5G-LENA, copyright 2022 Centre Tecnologic de Telecomunicacions de Catalunya, and both scenarios are licensed under GPL-2.0-only (`LICENSE` in this folder). The Python files in this folder are under the Apache License 2.0 of the repository.
