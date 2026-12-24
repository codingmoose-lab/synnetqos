# Run video cells in 5G-LENA with several receiver settings and store frames and RLC units.
#
#     python simulators/ns3_lena/run_xr_cells.py PROGRAM
#
# Finished cells are kept under build/lena_xr/, so an interrupted run continues where it stopped.
# PROGRAM is synnetqos-nr-xr-cell.cc built in the scratch folder of ns-3.48 with 5G-LENA v5.1. Every
# cell is run once per receiver setting. The RLC units must be the same each time.

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

# In a few cells the scheduling of 5G-LENA depends on the memory layout of the process, which the
# command line influences. All settings are therefore written with the same number of characters.
RECEIVERS = {
    "timer_100": ["--timer=100", "--outOfOrder=0"],
    "timer_8": ["--timer=008", "--outOfOrder=0"],
    "out_of_order": ["--timer=100", "--outOfOrder=1"],
}
LOADS = (2, 4, 6)
SECONDS = 10
TABLES = ("xr_frames", "xr_units", "xr_drops")


def run_cell(program: Path, folder: Path, users: int, run: int) -> tuple[pd.DataFrame, ...]:
    # Frames, RLC units and dropped packets of one cell.
    cell = folder / f"{users}_{run}"
    paths = [cell / f"{name}.parquet" for name in TABLES]
    if all(path.exists() for path in paths):
        return tuple(pd.read_parquet(path) for path in paths)
    frames = units = drops = None
    for receiver, options in RECEIVERS.items():
        output = cell / receiver
        output.mkdir(parents=True, exist_ok=True)
        command = [str(program), f"--users={users}", f"--run={run}", f"--seconds={SECONDS}"]
        subprocess.run(command + options, cwd=output, check=True, stdout=subprocess.DEVNULL)
        packets = pd.read_csv(output / "packets.csv")
        records = unit_table(pd.read_csv(output / "units.csv"), packets)
        dropped = pd.read_csv(output / "drops.csv")
        if frames is None:
            by_frame = packets.groupby(["user", "frame"])
            frames = by_frame.agg(sent_ns=("sent_ns", "first"), packets=("bytes", "size"), bytes=("bytes", "sum"))
            units, drops = records, dropped
        elif not (units.equals(records) and drops.equals(dropped)):
            raise RuntimeError(f"The RLC units under {output} differ from those of the first receiver setting")
        delivered = packets[packets["received_ns"] >= 0].groupby(["user", "frame"])["received_ns"]
        frames[f"{receiver}_packets"] = delivered.size().reindex(frames.index, fill_value=0)
        frames[f"{receiver}_last_ns"] = delivered.max().reindex(frames.index, fill_value=-1)
    tables = (frames.reset_index(), units, drops)
    for path, table in zip(paths, tables, strict=True):
        table.insert(0, "run", run)
        table.insert(0, "users", users)
        table.to_parquet(path, index=False)
    for receiver in RECEIVERS:
        shutil.rmtree(cell / receiver)
    return tables


def unit_table(records: pd.DataFrame, packets: pd.DataFrame) -> pd.DataFrame:
    # One row per RLC unit with the time of its delivery by HARQ, or -1 if it was lost.
    keys = ["cell", "rnti", "lcid", "sent_ns"]
    sent = records[records["kind"] == "sent"]
    received = records[records["kind"] == "received"].rename(columns={"time_ns": "decoded_ns"})
    table = sent[[*keys, "bytes"]].merge(received[[*keys, "decoded_ns"]], on=keys, how="left", validate="1:1")
    table["decoded_ns"] = table["decoded_ns"].fillna(-1).astype("int64")
    people = packets[["user", "rnti", "cell"]].drop_duplicates()
    table = table.merge(people, on=["cell", "rnti"], how="inner").sort_values(["user", "sent_ns"])
    return table[["user", "sent_ns", "bytes", "decoded_ns"]].reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run video cells in 5G-LENA and store frames and RLC units.")
    parser.add_argument("program", type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--cells", type=int, default=20, help="cells per number of users")
    parser.add_argument("--jobs", type=int, default=os.cpu_count())
    options = parser.parse_args()
    cases = [(users, run) for users in LOADS for run in range(1, options.cells + 1)]
    with ThreadPoolExecutor(options.jobs) as pool:
        parts = list(
            pool.map(lambda case: run_cell(options.program.resolve(), options.root / "build/lena_xr", *case), cases)
        )
    folder = options.root / "results/ns3_lena"
    for name, tables in zip(TABLES, zip(*parts, strict=True), strict=True):
        table = pd.concat(tables, ignore_index=True)
        table.to_parquet(folder / f"{name}.parquet", index=False, compression="zstd")
        print(f"{name}: {len(table)} rows")


if __name__ == "__main__":
    main()
