# Compare the receive paths over the simulated cells and write the tables under results/analysis/.

from __future__ import annotations

import argparse
from pathlib import Path

from synnetqos.comparisons import comparison_tables
from synnetqos.results_store import write_analysis


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare the receive paths over the simulated cells and write the tables under results/analysis/."
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    options = parser.parse_args()
    root = options.root.resolve()
    for name, table in comparison_tables(root).items():
        write_analysis(root, name, table)
        print(f"{name}: {len(table)} rows")


if __name__ == "__main__":
    main()
