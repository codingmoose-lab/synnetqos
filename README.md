# SynNetQoS

SynNetQoS simulates the downlink of a 5G NR cell once and replays different receive paths over the same decoded transport blocks. It measures how many video frames are late only because the receiver waited for a missing packet. The repository holds the simulator, the experiments and all results of the study *SynNetQoS: The cost of packet reordering timers for extended reality traffic in 5G NR simulation*.

![Packets delivered around one lost transport block with a 100 ms and an 8 ms timer](figures/Figure_1.png)

## Main results

- With the 100 ms reordering timer of an LTE-type receive path, one lost transport block delays 5.6 further video frames. A user alone in a cell then receives 99% of its frames on time in only 74% (virtual reality, 10 ms budget) or 76% (cloud gaming, 15 ms budget) of the cells.
- With immediate delivery the same cells support 6.2 virtual reality users or 9.4 cloud gaming users.
- A closed-form expression gives the loss from the delay budget, the frame interval and the retransmission times. The timers that it selects, 4 to 10 ms, come close to immediate delivery.
- Releasing packets on HARQ state alone loses more than 1% of the frames through missed grants. A decision tree does no better than the selected timer.
- In the NR path, packets dropped by the gNB also stop the receiver and cause most of the waiting near capacity.
- Archived 5G-LENA runs with timers of 100, 70 and 35 ms contain silences of exactly these lengths.
- In video cells simulated with 5G-LENA the replay agrees with the module in more than 99% of the frames. A timer of 100 ms leaves 5 to 9 percentage points fewer frames on time than 8 ms. The option for delivery out of order of 5G-LENA v5.1 loses packets and is no substitute for a short timer.

## Install

The study needs Python 3.11 or newer and a C++20 compiler. On macOS the compiler comes with `xcode-select --install`.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest
```

## Run

```bash
python run_study.py --cells 6       # short run with few cells, kept apart under build/short_run/
python run_study.py                 # all 4,340 cells, tables and figures
python run_study.py --from-tables   # tables and figures from the stored cells
python scripts/08_check_results.py  # compute the stored results again and compare
```

The full run takes about 20 minutes on two processor cores. `--jobs` sets the number of parallel simulations. A repeated run gives the same results, since every cell has a fixed seed.

## Layout

| Path | Content |
|---|---|
| `simulators/nr_downlink/` | simulator and receive paths in C++, described in [docs/simulator.md](docs/simulator.md) |
| `simulators/ns3_lena/` | scenario and scripts of the 5G-LENA runs, with their own [README](simulators/ns3_lena/README.md) |
| `config/downlink_cells.toml` | settings of all cells, receive paths and experiments |
| `config/release_tree.toml` | fitted decision tree |
| `src/synnetqos/` | closed form, comparisons, decision tree, tables and figures in Python |
| `scripts/` | the steps of the study in order |
| `sql/` | queries on the simulation tables |
| `results/nr_downlink/` | simulation output as Parquet tables, described in [docs/results_tables.md](docs/results_tables.md) |
| `results/analysis/` | tables that compare the receive paths |
| `results/ns3_lena/` | tables read from the 5G-LENA runs |
| `figures/` | figures as PDF and PNG |
| `literature/` | search strings, selection criteria and records of the literature search |
| `tests/` | tests, among them a second implementation of the receive paths |

[docs/hold_model.md](docs/hold_model.md) works out the equations of the closed form step by step.

## Steps of the study

| Script | Result |
|---|---|
| `01_fit_release_tree.py` | training cells and the decision tree |
| `02_simulate_cells.py` | cells of all other experiments |
| `03_record_timeline.py` | packets around one lost block, shown in Figure 1 |
| `04_compare_receivers.py` | comparison of the receive paths, shown in Figures 3 to 6 |
| `05_compare_lena_runs.py` | comparison with the 5G-LENA runs, shown in Figure 7 |
| `06_write_tables.py` | LaTeX tables, only if the folder of the article source is there |
| `07_draw_figures.py` | all figures except Figure 2, which is a drawing |
| `08_check_results.py` | comparison of the stored results with a new calculation |

## Earlier release

Release v0.1.0 was a generator of synthetic 4G and 5G data sets and is archived at <https://doi.org/10.5281/zenodo.20172326>. The name now stands for the simulator in this repository.

## Licence and citation

The code is under the Apache License 2.0, the results and figures under CC BY 4.0 (`LICENSE-DATA`) and the 5G-LENA scenario under GPL-2.0-only. `CITATION.cff` has the citation, `AUTHORS.md` the authors.
