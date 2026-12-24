# Draw the figures of the study from the tables under results/.

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("agg")

from synnetqos.figures import save_all  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Draw the figures of the study from the tables under results/.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    options = parser.parse_args()
    root = options.root.resolve()
    for path in save_all(root, root / "figures"):
        print(path.relative_to(root))


if __name__ == "__main__":
    main()
