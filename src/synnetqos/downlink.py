# Build and run the NR downlink simulator.

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

SIMULATOR = Path("simulators/nr_downlink")
LIBRARY = ("run_settings.cpp", "receive_paths.cpp")
PROGRAMS = {
    "nr_downlink": ("nr_downlink.cpp", "run_report.cpp", "downlink_cell.cpp", "radio_link.cpp", *LIBRARY),
    "replay_trace": ("tests/replay_trace.cpp", *LIBRARY),
}
# Contraction would let processors with fused multiply-add round differently.
FLAGS = ("-std=c++20", "-O3", "-ffp-contract=off")


def find_compiler() -> str:
    # Return the C++ compiler named by CXX or the first one on the path.
    for name in (os.environ.get("CXX"), "c++", "clang++", "g++"):
        if name and shutil.which(name):
            return name
    raise RuntimeError("No C++ compiler found. On macOS install one with: xcode-select --install")


def build(root: Path, program: str = "nr_downlink") -> Path:
    # Compile a program into build/ if a source file is newer than it.
    folder = root / SIMULATOR
    target = root / "build" / program
    newest = max(path.stat().st_mtime for path in folder.rglob("*.[ch]pp"))
    if target.exists() and target.stat().st_mtime > newest:
        return target
    target.parent.mkdir(exist_ok=True)
    sources = [str(folder / name) for name in PROGRAMS[program]]
    done = subprocess.run(
        [find_compiler(), *FLAGS, *sources, "-o", str(target)], capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise RuntimeError(f"Compiling {program} failed:\n{done.stderr}")
    return target


def settings_text(settings: Mapping[str, object], receivers: Iterable[str]) -> str:
    # Write settings in the form read by run_settings.cpp.
    lines = []
    for key, value in settings.items():
        if isinstance(value, (list, tuple)):
            value = " ".join(f"{item:.12g}" for item in value)
        elif isinstance(value, float):
            value = f"{value:.12g}"
        lines.append(f"{key} = {value}")
    lines += [f"receiver = {receiver}" for receiver in receivers]
    return "\n".join(lines) + "\n"


def simulate(
    root: Path,
    runs: list[tuple[Mapping[str, object], list[str]]],
    *,
    holes: bool = False,
    deliveries: bool = False,
    silences: bool = False,
    jobs: int | None = None,
) -> dict[str, pd.DataFrame]:
    # Run every (settings, receivers) pair and return the output tables in the order of the runs.
    program = build(root)
    options = [
        option
        for option, wanted in (("--holes", holes), ("--deliveries", deliveries), ("--silences", silences))
        if wanted
    ]
    names = ["users", "receivers"] + [option.removeprefix("--") for option in options]
    jobs = jobs or os.cpu_count() or 1

    with tempfile.TemporaryDirectory(prefix="synnetqos_") as scratch:

        def execute(numbered: tuple[int, tuple[Mapping[str, object], list[str]]]) -> dict[str, pd.DataFrame]:
            number, (settings, receivers) = numbered
            folder = Path(scratch) / f"{number:06d}"
            folder.mkdir()
            path = folder / "settings.txt"
            path.write_text(settings_text(settings, receivers), encoding="utf-8")
            done = subprocess.run(
                [str(program), str(folder), *options, str(path)], capture_output=True, text=True, check=False
            )
            if done.returncode != 0:
                raise RuntimeError(f"{done.stderr.strip()}\nSettings:\n{path.read_text(encoding='utf-8')}")
            tables = {name: pd.read_csv(folder / f"{name}.csv") for name in names}
            shutil.rmtree(folder)
            return tables

        with ThreadPoolExecutor(jobs) as pool:
            parts = list(pool.map(execute, enumerate(runs)))
    return {name: pd.concat([part[name] for part in parts], ignore_index=True) for name in names}
