# Check the stored results against the code that produced them.
#
# The comparison tables, the generated LaTeX files and a sample of the simulated cells are computed
# again and compared with the stored files. No stored file is changed.

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from synnetqos import comparisons, lena_runs, lena_xr
from synnetqos.experiments import load_config, simulate_experiment
from synnetqos.latex_tables import LATEX_FOLDER, generated_texts
from synnetqos.results_store import STORE, analysis_text, read_analysis

EXPERIMENTS = ("training", "timers", "variations", "users", "constant_flow")
ARCHIVE = Path("data/simulated/nr_gap/records.zip")
# The simulator prints three decimals. Another mathematics library may round the last one differently.
LAST_DIGIT = 0.0011


def report(name: str, checked: str, problems: int, kind: str = "different") -> int:
    # Print one line and return 1 if there is a problem.
    print(f"{'PASS' if problems == 0 else 'FAIL'}  {name}: {checked}, {problems} {kind}", flush=True)
    return int(problems > 0)


def differing_rows(table: pd.DataFrame, stored: pd.DataFrame, relative: float, absolute: float) -> int:
    # Rows whose text differs or whose numbers are further apart than the tolerances.
    if list(table.columns) != list(stored.columns) or len(table) != len(stored):
        return max(len(table), len(stored))
    different = np.zeros(len(table), dtype=bool)
    for name in table.columns:
        new, old = table[name].to_numpy(), stored[name].to_numpy()
        if pd.api.types.is_numeric_dtype(table[name]) and pd.api.types.is_numeric_dtype(stored[name]):
            new, old = new.astype(float), old.astype(float)
            same = np.isclose(new, old, rtol=relative, atol=absolute, equal_nan=True)
        else:
            same = pd.Series(new).fillna("").to_numpy() == pd.Series(old).fillna("").to_numpy()
        different |= ~same
    return int(different.sum())


def check_tables(root: Path) -> int:
    # Compute every comparison table again.
    tables = {
        **comparisons.comparison_tables(root),
        **lena_runs.comparison_tables(root),
        **lena_xr.comparison_tables(root),
    }
    rows = 0
    different = 0
    for name, table in tables.items():
        printed = pd.read_csv(io.StringIO(analysis_text(table)))
        rows += len(printed)
        different += differing_rows(printed, read_analysis(root, name), relative=1e-6, absolute=1e-12)
    return report("comparison tables", f"{len(tables)} tables with {rows} rows computed again", different)


def check_latex(root: Path) -> int:
    # Write the LaTeX tables and numbers again and look for unused numbers and missing figures.
    folder = root / LATEX_FOLDER
    if not (folder / "SynNetQoS.tex").is_file():
        print("SKIP  LaTeX files: no article source here")
        return 0
    texts = generated_texts(root)
    different = [name for name, text in texts.items() if text != (folder / name).read_text(encoding="utf-8")]
    failed = report("generated LaTeX files", f"{len(texts)} written again", len(different))
    source = (folder / "SynNetQoS.tex").read_text(encoding="utf-8")
    defined = set(re.findall(r"\\newcommand\{\\([A-Za-z]+)\}", texts["numbers.tex"]))
    used = {name for name in re.findall(r"\\([A-Z][A-Za-z]+)", source) if name in defined}
    failed += report("numbers in the text", f"{len(used)} used", len(defined - used), "unused")
    pictures = re.findall(r"\\includegraphics\[[^]]*\]\{([^}]+)\}", source)
    missing = [name for name in pictures if not (root / "figures" / name).is_file()]
    return failed + report("figures in the text", f"{len(pictures)} used", len(missing), "missing")


def check_cells(root: Path, cells: int, jobs: int | None) -> int:
    # Simulate the first cells of every scenario again and compare each output row.
    failed = 0
    for experiment in EXPERIMENTS:
        first = load_config(root)["experiments"][experiment]["first_seed"]
        seeds = range(first, first + cells)
        tables = simulate_experiment(root, experiment, seeds, jobs)
        tables.pop("scenarios")
        rows = 0
        different = 0
        for name, table in tables.items():
            stored = pd.read_parquet(root / STORE / f"{experiment}_{name}.parquet")
            stored = stored[stored["seed"].isin(seeds)].reset_index(drop=True)
            rows += len(table)
            different += differing_rows(table, stored, relative=1e-9, absolute=LAST_DIGIT)
        failed += report(f"cells of {experiment}", f"{rows} rows simulated again", different)
    return failed


def check_archive(root: Path, path: Path) -> int:
    # Read the archived 5G-LENA runs again if they are at hand.
    if not path.exists():
        print(f"SKIP  5G-LENA runs: {path} not found")
        return 0
    reader = root / "simulators/ns3_lena/read_runs.py"
    done = subprocess.run(
        [sys.executable, str(reader), "--root", str(root), "--records", str(path), "--check"], check=False
    )
    return report("5G-LENA runs", "archive read again", done.returncode)


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the stored results against the code that produced them.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--cells", type=int, default=1, help="cells per scenario to simulate again, 0 for none")
    parser.add_argument("--jobs", type=int)
    parser.add_argument("--records", type=Path, help=f"archive of the 5G-LENA runs, default {ARCHIVE}")
    options = parser.parse_args()
    root = options.root.resolve()
    failed = check_tables(root) + check_latex(root)
    failed += check_cells(root, options.cells, options.jobs) if options.cells else 0
    failed += check_archive(root, options.records or root / ARCHIVE)
    print("All checks passed" if failed == 0 else f"{failed} checks failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
