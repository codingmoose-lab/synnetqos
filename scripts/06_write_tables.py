# Write the LaTeX tables and numbers if the folder with the article source is there.

from __future__ import annotations

import argparse
from pathlib import Path

from synnetqos.latex_tables import write_all


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the LaTeX tables and numbers.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    options = parser.parse_args()
    root = options.root.resolve()
    paths = write_all(root)
    for path in paths:
        print(path.relative_to(root))
    if not paths:
        print("No article source here, nothing written")


if __name__ == "__main__":
    main()
