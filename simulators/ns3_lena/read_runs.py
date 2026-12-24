# Read the packet and timer records of the 5G-LENA runs into the tables under results/ns3_lena/.
#
#     python simulators/ns3_lena/read_runs.py --records data/simulated/nr_gap/records.zip --check
#
# --records takes the archive of the runs or a folder with the same layout. The interval series
# (runs 33 to 48) lies under timers/ and the timer event series (runs 49 to 64) under raw/, as
# written by run_timer_cases.py. With --check the tables are compared with the stored ones and
# nothing is written.

from __future__ import annotations

import argparse
import hashlib
import io
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

TABLES = Path("results/ns3_lena")
MS = 1_000_000  # nanoseconds
TRAFFIC_START = 400 * MS
TRAFFIC_END = 5000 * MS
COUNTED_FROM = 1200 * MS
COUNTED_UNTIL = 3800 * MS
PACKET_INTERVAL = 2 * MS
SPEEDS_MPS = (0, 12)
UDP_EVENTS = "NrUdpApplicationEvents.csv"
SCHEDULING = "NrDlDciAssignments.csv"
ADDRESSES = "NrUeIpRnti.csv"
TIMER_EVENTS = "um.csv"


class Records:
    # Files of the runs in a folder or in a ZIP archive, with the checksum of every file read.

    def __init__(self, path: Path) -> None:
        self.folder = path if path.is_dir() else None
        self.archive = None if path.is_dir() else ZipFile(path)
        self.files: list[dict] = []

    def read(self, name: str) -> bytes:
        data = (self.folder / name).read_bytes() if self.folder else self.archive.read(name)
        self.files.append({"file": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        return data


def packet_times(data: bytes) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    # Send and receive times in nanoseconds for every user address.
    table = pd.read_csv(io.BytesIO(data), usecols=["event_type", "event_time_ns", "destination_ipv4"])
    times: dict[str, dict[str, np.ndarray]] = {"TX": {}, "RX": {}}
    for (address, kind), part in table.groupby(["destination_ipv4", "event_type"]):
        times[kind][address] = part["event_time_ns"].to_numpy(dtype=np.int64)
    received = {address: times["RX"].get(address, np.zeros(0, dtype=np.int64)) for address in times["TX"]}
    for address, values in received.items():
        if np.any(np.diff(values) < 0):
            raise ValueError(f"Receive times of {address} are not in order")
    return times["TX"], received


def delivery_intervals(received: np.ndarray) -> np.ndarray:
    # Intervals between distinct receive times that end in the counted part of the run.
    distinct = np.unique(received)
    ends = distinct[1:]
    return np.diff(distinct)[(ends >= COUNTED_FROM) & (ends < COUNTED_UNTIL)]


def same_rows(first: bytes, second: bytes) -> int:
    # 1 if two files hold the same rows in any order.
    return int(sorted(first.splitlines()) == sorted(second.splitlines()))


def interval_series(records: Records, runs: Iterable[int] = range(33, 49)) -> tuple[pd.DataFrame, pd.DataFrame]:
    # Delivery intervals per receiver for timers of 100, 70 and 35 ms.
    rows = []
    counts = []
    for run in runs:
        for speed in SPEEDS_MPS:
            schedule = b""
            for timer in (100, 70, 35):
                case = f"timers/{timer}/data/simulated/nr_ue_mobility/run{run:02d}_power20_speed{speed:02d}"
                sent, received = packet_times(records.read(f"{case}/{UDP_EVENTS}"))
                assignments = records.read(f"{case}/{SCHEDULING}")
                schedule = assignments if timer == 100 else schedule
                expected = np.arange(TRAFFIC_START, TRAFFIC_END, PACKET_INTERVAL)
                for address, times in sent.items():
                    if not np.array_equal(times, expected):
                        raise ValueError(f"{case}: unexpected send times for {address}")
                    intervals = delivery_intervals(received[address])
                    key = {"timer_ms": timer, "run": run, "speed_mps": speed, "user_address": address}
                    row = {
                        **key,
                        "packets_received": len(received[address]),
                        "delivery_intervals": len(intervals),
                        "intervals_equal_to_timer": int((intervals == timer * MS).sum()),
                    }
                    for length in (100, 70, 35):
                        row[f"intervals_of_{length}_ms"] = int((intervals == length * MS).sum())
                    row["same_scheduling_records"] = same_rows(schedule, assignments)
                    rows.append(row)
                    lengths = Counter(np.rint(intervals / MS).astype(int).tolist())
                    counts += [{**key, "interval_ms": length, "times": lengths[length]} for length in sorted(lengths)]
    return pd.DataFrame(rows), pd.DataFrame(counts)


def timer_counts(data: bytes, timer: int) -> dict[str, int]:
    # Count timer events and check that every expiry follows its start by exactly one timer.
    running: dict[tuple[str, str], int] = {}
    totals: Counter = Counter()
    for line in data.decode("ascii").splitlines():
        moment, user, channel, kind = line.split(",")
        key = (user, channel)
        totals[kind] += 1
        if kind == "start":
            if key in running:
                raise ValueError(f"Timer of user {user} started twice at {moment} ns")
            running[key] = int(moment)
        elif kind in ("expire", "cancel"):
            elapsed = int(moment) - running.pop(key)
            if elapsed > timer * MS or (kind == "expire" and elapsed != timer * MS):
                raise ValueError(f"Timer of user {user} ran for {elapsed} ns")
        elif kind not in ("delivery", "expiry_delivery"):
            raise ValueError(f"Unknown timer event {kind!r}")
    return {
        "timer_starts": totals["start"],
        "timer_cancels": totals["cancel"],
        "timer_expiries": totals["expire"],
        "timers_running_at_end": len(running),
        "deliveries": totals["delivery"],
        "deliveries_at_expiry": totals["expiry_delivery"],
    }


def event_series(records: Records, runs: Iterable[int] = range(49, 65)) -> pd.DataFrame:
    # Timer events and packet totals per case for timers of 100 and 35 ms.
    rows = []
    for run in runs:
        for speed in SPEEDS_MPS:
            schedules = {}
            for timer in (100, 35):
                for staggered, multiple in ((0, 1), (1, 1), (1, 2)):
                    case = f"raw/{run}_{speed}_{timer}_{staggered}_{multiple}"
                    assignments = records.read(f"{case}/{SCHEDULING}")
                    schedule = schedules.setdefault((staggered, multiple), assignments)
                    addresses = pd.read_csv(io.BytesIO(records.read(f"{case}/{ADDRESSES}")))["ipv4"]
                    sent, received = packet_times(records.read(f"{case}/{UDP_EVENTS}"))
                    if sorted(addresses) != sorted(sent):
                        raise ValueError(f"{case}: addresses differ from the packet records")
                    rows.append(
                        {
                            "run": run,
                            "speed_mps": speed,
                            "timer_ms": timer,
                            "staggered_start": staggered,
                            "packet_interval_ms": 2 * multiple,
                            "same_scheduling_records": same_rows(schedule, assignments),
                            **timer_counts(records.read(f"{case}/{TIMER_EVENTS}"), timer),
                            "packets_sent": sum(len(times) for times in sent.values()),
                            "packets_received": sum(len(times) for times in received.values()),
                            "intervals_equal_to_timer": sum(
                                int((delivery_intervals(times) == timer * MS).sum()) for times in received.values()
                            ),
                        }
                    )
    return pd.DataFrame(rows)


def read_all(path: Path) -> dict[str, pd.DataFrame]:
    # Tables of both series and the list of files they were read from.
    records = Records(path)
    silences, counts = interval_series(records)
    events = event_series(records)
    return {
        "silences_by_receiver": silences,
        "delivery_interval_counts": counts,
        "timer_events_by_case": events,
        "run_files": pd.DataFrame(records.files).sort_values("file", ignore_index=True),
    }


def differing_rows(table: pd.DataFrame, stored: pd.DataFrame) -> int:
    # Rows found in only one of two tables.
    if list(table.columns) != list(stored.columns):
        raise ValueError(f"Columns differ: {list(table.columns)} and {list(stored.columns)}")
    merged = table.merge(stored, how="outer", indicator=True)
    return int((merged["_merge"] != "both").sum())


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read the packet and timer records of the 5G-LENA runs into the tables under results/ns3_lena/."
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--check", action="store_true", help="compare with the stored tables and write nothing")
    options = parser.parse_args()
    folder = options.root.resolve() / TABLES
    failed = 0
    for name, table in read_all(options.records.expanduser()).items():
        path = folder / f"{name}.csv"
        if options.check:
            different = differing_rows(table, pd.read_csv(path))
            failed += different > 0
            print(f"{name}: {len(table)} rows, {different} different")
        else:
            table.to_csv(path, index=False)
            print(f"{name}: {len(table)} rows written")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
