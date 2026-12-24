# Run the study from the simulated cells to the figures.
#
#     python run_study.py                 simulate every cell, then compute the tables and draw the figures
#     python run_study.py --from-tables   start from the stored cells
#     python run_study.py --cells 6       short run with few cells, kept apart under build/short_run/

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SIMULATE = ("01_fit_release_tree.py", "02_simulate_cells.py", "03_record_timeline.py")
COMPARE = ("04_compare_receivers.py", "05_compare_lena_runs.py", "06_write_tables.py", "07_draw_figures.py")
INPUTS = ("config", "sql", "simulators/nr_downlink", "results/ns3_lena")


def short_run_folder() -> Path:
    # Set up a separate folder for a short run.
    folder = ROOT / "build/short_run"
    shutil.rmtree(folder, ignore_errors=True)
    for name in INPUTS:
        shutil.copytree(ROOT / name, folder / name)
    return folder


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the study from the simulated cells to the figures.")
    parser.add_argument("--from-tables", action="store_true", help="skip the simulation")
    parser.add_argument("--cells", type=int, help="cells per scenario for a short run, at least 6")
    parser.add_argument("--jobs", type=int, help="parallel simulations, default is the number of processors")
    options = parser.parse_args()
    if options.cells is not None and (options.cells < 6 or options.from_tables):
        parser.error("--cells needs a number of at least 6 and cannot be combined with --from-tables")

    root = short_run_folder() if options.cells else ROOT
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    started = time.perf_counter()
    for name in COMPARE if options.from_tables else SIMULATE + COMPARE:
        command = [sys.executable, str(ROOT / "scripts" / name), "--root", str(root)]
        if name in SIMULATE[:2]:
            command += ["--jobs", str(options.jobs)] if options.jobs else []
            command += ["--cells", str(options.cells)] if options.cells else []
        print(f"\n== {name} after {time.perf_counter() - started:.0f} s", flush=True)
        subprocess.run(command, env=environment, check=True)
    print(f"\nDone in {(time.perf_counter() - started) / 60:.1f} minutes. Outputs are in {root}")


if __name__ == "__main__":
    main()
