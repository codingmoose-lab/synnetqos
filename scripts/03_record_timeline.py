# Store the packet deliveries around one lost transport block.

from __future__ import annotations

import argparse
from pathlib import Path

from synnetqos.timeline import write_timeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Store the packet deliveries around one lost transport block.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    options = parser.parse_args()
    table = write_timeline(options.root.resolve())
    receivers = table.groupby(["receiver", "timer_ms"]).ngroups
    print(f"{len(table)} packet records, {receivers} receive paths, {table['frame'].nunique()} frames")


if __name__ == "__main__":
    main()
