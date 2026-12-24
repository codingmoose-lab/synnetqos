# Compare the closed form and the replay with the 5G-LENA runs.

from __future__ import annotations

import argparse
from pathlib import Path

from synnetqos import lena_runs, lena_xr
from synnetqos.results_store import write_analysis


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare the closed form and the replay with the 5G-LENA runs.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    options = parser.parse_args()
    root = options.root.resolve()
    tables = {**lena_runs.comparison_tables(root), **lena_xr.comparison_tables(root)}
    for name, table in tables.items():
        write_analysis(root, name, table)
    print(tables["lena_silences"].round(3).to_string(index=False))
    print(tables["lena_timer_events"].round(3).to_string(index=False))
    for name in ("lena_xr_agreement", "lena_xr_receivers", "lena_xr_held_frames"):
        print(tables[name].round(4).to_string(index=False))


if __name__ == "__main__":
    main()
