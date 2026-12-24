# Simulate the downlink cells of config/downlink_cells.toml and store their tables.

from __future__ import annotations

import argparse
import time
from pathlib import Path

from synnetqos.experiments import run_experiment

EXPERIMENTS = ("constant_flow", "timers", "variations", "users")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Simulate the downlink cells of config/downlink_cells.toml and store their tables."
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--jobs", type=int)
    parser.add_argument("--cells", type=int, help="cells per scenario, default from the configuration")
    parser.add_argument("--experiment", choices=EXPERIMENTS, action="append")
    options = parser.parse_args()

    for name in options.experiment or EXPERIMENTS:
        started = time.perf_counter()
        tables = run_experiment(options.root.resolve(), name, options.jobs, options.cells)
        rows = ", ".join(f"{len(table)} {table_name}" for table_name, table in tables.items())
        print(f"{name}: {rows} in {time.perf_counter() - started:.0f} s", flush=True)


if __name__ == "__main__":
    main()
