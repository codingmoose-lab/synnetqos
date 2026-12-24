# Run the 5G-LENA cases that differ only in the reordering timer of the RLC class.
#
#     python simulators/ns3_lena/run_timer_cases.py intervals FOLDER --program PROGRAM
#     python simulators/ns3_lena/run_timer_cases.py events FOLDER --program PROGRAM
#
# intervals: runs 33 to 48 with timers of 100, 70 and 35 ms. PROGRAM is the scenario as built by ns-3.
# events: runs 49 to 64 with timers of 100 and 35 ms and three packet schedules. PROGRAM comes from
# build_timer_trace.py and writes the timer events to um.csv.

from __future__ import annotations

import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SPEEDS_MPS = (0, 12)


def scenario_options(run: int, speed: int, timer: int, folder: Path, name: str) -> list[str]:
    # Options shared by both series: one gNB, four users, 5 MHz, 20 dBm, five seconds.
    return [
        "--gNbNum=1",
        "--ueNumPergNb=4",
        f"--synnetqosRunIndex={run}",
        "--totalTxPower=20",
        f"--synnetqosUeSpeedMps={speed}",
        "--synnetqosUeAreaSideM=100",
        "--synnetqosGnbHeightM=10",
        "--priorityTrafficScenario=1",
        "--enableOfdma=1",
        "--bandwidth=5000000",
        "--simTime=5s",
        f"--ns3::NrRlcUm::ReorderingTimer={timer}ms",
        f"--outputDir={folder}",
        f"--simTag={name}",
    ]


def interval_cases(folder: Path) -> list[tuple[Path, list[str]]]:
    # Cases of runs 33 to 48.
    cases = []
    for run in range(33, 49):
        for timer in (100, 70, 35):
            for speed in SPEEDS_MPS:
                name = f"run{run:02d}_power20_speed{speed:02d}"
                case = folder / str(timer) / "data/simulated/nr_ue_mobility" / name
                cases.append((case, scenario_options(run, speed, timer, case, name)))
    return cases


def event_cases(folder: Path) -> list[tuple[Path, list[str]]]:
    # Cases of runs 49 to 64: common starts, staggered starts, and staggered starts at half the rate.
    cases = []
    for run in range(49, 65):
        for speed in SPEEDS_MPS:
            for timer in (100, 35):
                for staggered, multiple in ((0, 1), (1, 1), (1, 2)):
                    case = folder / f"{run}_{speed}_{timer}_{staggered}_{multiple}"
                    options = scenario_options(run, speed, timer, case, "summary")
                    options.append(f"--phase={1 + (run - 49) % 4 if staggered else 0}")
                    options.append(f"--periodScale={multiple}")
                    cases.append((case, options))
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the 5G-LENA cases that differ only in the reordering timer of the RLC class."
    )
    parser.add_argument("series", choices=("intervals", "events"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--program", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    options = parser.parse_args()
    program = options.program.expanduser().resolve()
    cases = (interval_cases if options.series == "intervals" else event_cases)(options.folder.resolve())

    def execute(case: tuple[Path, list[str]]) -> None:
        folder, arguments = case
        folder.mkdir(parents=True, exist_ok=False)
        with (folder / "stdout.log").open("w", encoding="utf-8") as log:
            subprocess.run([str(program), *arguments], cwd=folder, stdout=log, check=True)
        print(folder.relative_to(options.folder.resolve()), flush=True)

    with ThreadPoolExecutor(options.jobs) as pool:
        list(pool.map(execute, cases))


if __name__ == "__main__":
    main()
