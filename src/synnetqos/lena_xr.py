# Replay of the receive paths over the RLC units of video cells simulated with 5G-LENA.
#
# simulators/ns3_lena/run_xr_cells.py stores three tables. xr_frames.parquet has the arrival of every
# frame at the gNB and its delivery by 5G-LENA under each receiver setting, xr_units.parquet the time
# at which HARQ delivered each RLC unit, and xr_drops.parquet the packets dropped by the gNB. Which
# bytes of which packets a unit carries follows from the sizes, since the sender fills the units in
# order (TS 36.322).

from __future__ import annotations

import os
import subprocess
import tempfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from synnetqos.capacity import ON_TIME_SHARE, ratio_interval
from synnetqos.downlink import build
from synnetqos.hold_model import frames_held_per_hole

TABLES = Path("results/ns3_lena")
PACKET_BYTES = 1400
# UDP, IPv4 and PDCP headers in front of every packet.
HEADER_BYTES = 30
ARRIVED, LOST, DROPPED = 0, 1, 4
FRAME_INTERVAL_MS = 1000 / 60
BUDGET_MS = 10.0
# Users up to this share of lost units, where holds rarely overlap.
FEW_LOSSES = 0.01
RECEIVERS = ("immediate 0", "rlc_reordering 100", "rlc_reordering 8", "pdcp_reordering 100", "pdcp_reordering 8")
# Receiver settings of 5G-LENA and the receive path of the simulator that corresponds to each.
SAME_RECEIVER = {"timer_100": "rlc_reordering 100", "timer_8": "rlc_reordering 8"}


def packet_table(frames: pd.DataFrame, drops: pd.DataFrame) -> pd.DataFrame:
    # One row per packet of a user. A frame is cut into packets of 1400 bytes, the last one may be shorter.
    index = np.repeat(np.arange(len(frames)), frames["packets"])
    first = np.cumsum(frames["packets"].to_numpy()) - frames["packets"].to_numpy()
    place = np.arange(len(index)) - first[index]
    left = frames["bytes"].to_numpy()[index] - place * PACKET_BYTES
    dropped = np.zeros(len(index), dtype=bool)
    dropped[drops["packet"].to_numpy(dtype=np.int64)] = True
    return pd.DataFrame({"frame": index, "bytes": np.minimum(left, PACKET_BYTES) + HEADER_BYTES, "dropped": dropped})


def unit_contents(packets: pd.DataFrame, unit_bytes) -> list[list[tuple[int, int, int]]]:
    # Packet number, first byte and length of every part in every RLC unit of one user.
    waiting = deque(
        (number, 0, size)
        for number, (size, dropped) in enumerate(zip(packets["bytes"], packets["dropped"], strict=True))
        if not dropped
    )
    contents = []
    for size in unit_bytes:
        left = size - 2
        parts = []
        while left > 0:
            number, start, remaining = waiting.popleft()
            taken = min(remaining, left)
            parts.append((number, start, taken))
            left -= taken
            if taken < remaining:
                waiting.appendleft((number, start + taken, remaining - taken))
            if left > 0:
                # Each further part needs a length field of 12 bits, padded to whole bytes.
                left -= 2 if len(parts) % 2 else 1
        contents.append(parts)
    return contents


def trace_text(packets: pd.DataFrame, units: pd.DataFrame) -> str:
    # Packets and blocks of one user in the form read by replay_trace.
    sizes = packets["bytes"].tolist()
    received = np.zeros(len(sizes), dtype=np.int64)
    segments: dict[int, int] = {}
    blocks = []
    for decoded, parts in zip(units["decoded_ns"], unit_contents(packets, units["bytes"]), strict=True):
        arrived = decoded >= 0
        words = [f"block {decoded // 1000 if arrived else -1} {ARRIVED if arrived else LOST} 0"]
        for number, start, size in parts:
            words.append(f"{number}:{start}:{size}")
            if size < sizes[number]:
                segments.setdefault(number, len(segments))
            received[number] += size if arrived else 0
        blocks.append(" ".join(words))
    fates = np.where(packets["dropped"], DROPPED, np.where(received == sizes, ARRIVED, LOST))
    lines = [f"packet {size} {fates[number]} {segments.get(number, -1)}" for number, size in enumerate(sizes)]
    return "\n".join(lines + blocks) + "\n"


def replay_user(program: Path, frames: pd.DataFrame, units: pd.DataFrame, drops: pd.DataFrame) -> pd.DataFrame:
    # Frames of one user with the packets delivered and the last delivery under every receive path.
    frames = frames.sort_values("frame").reset_index(drop=True)
    packets = packet_table(frames, drops)
    with tempfile.TemporaryDirectory(prefix="synnetqos_") as folder:
        path = Path(folder) / "trace.txt"
        path.write_text(trace_text(packets, units), encoding="utf-8")
        output = Path(folder) / "deliveries.csv"
        with output.open("w", encoding="utf-8") as file:
            subprocess.run([str(program), str(path), "none", *RECEIVERS], stdout=file, check=True)
        deliveries = pd.read_csv(output)
    for receiver, rows in deliveries.groupby("receiver", sort=False):
        times = rows["delivered_us"].to_numpy()
        delivered = (times >= 0) & (times < np.iinfo(np.int64).max // 8)
        by_frame = pd.Series(times[delivered]).groupby(packets["frame"].to_numpy()[delivered])
        frames[f"{receiver}_packets"] = by_frame.size().reindex(frames.index, fill_value=0)
        frames[f"{receiver}_last_us"] = by_frame.max().reindex(frames.index, fill_value=-1)
    return frames


def permanent_holes(frames: pd.DataFrame, units: pd.DataFrame) -> np.ndarray:
    # Time in ms from the detection of each permanent hole to the first deadline that it can still affect.
    #
    # Lost units in a row form one hole. It is detected when the first later unit is decoded.
    decoded = units["decoded_ns"].to_numpy(dtype=float)
    lost = decoded < 0
    decoded[lost] = np.inf
    later = np.minimum.accumulate(decoded[::-1])[::-1]
    last_of_hole = np.flatnonzero(lost & ~np.append(lost[1:], False))
    last_of_hole = last_of_hole[last_of_hole + 1 < len(units)]
    detected = later[last_of_hole + 1] / 1e6
    done = frames[frames["immediate 0_on_time"]].sort_values("sent_ns")
    finished = done["immediate 0_last_us"].to_numpy() / 1e3
    deadline = done["sent_ns"].to_numpy() / 1e6 + BUDGET_MS
    slack = []
    for time in detected[np.isfinite(detected)]:
        waiting = np.flatnonzero(finished >= time)
        if len(waiting):
            slack.append(deadline[waiting[0]] - time)
    return np.array(slack)


def mark_on_time(frames: pd.DataFrame) -> pd.DataFrame:
    # Add for every receiver whether a frame was complete within the delay budget.
    names = [name.removesuffix("_packets") for name in frames.columns if name.endswith("_packets")]
    marks = {}
    for name in names:
        last = frames[f"{name}_last_us"] / 1e3 if f"{name}_last_us" in frames else frames[f"{name}_last_ns"] / 1e6
        complete = frames[f"{name}_packets"] == frames["packets"]
        marks[f"{name}_on_time"] = complete & (last - frames["sent_ns"] / 1e6 <= BUDGET_MS)
    return frames.assign(**marks)


def replay_all(root: Path, jobs: int | None = None) -> tuple[pd.DataFrame, dict]:
    # Every frame of the stored 5G-LENA cells with the result of the replay, and the units by user.
    program = build(root, "replay_trace")
    keys = ["users", "run", "user"]
    frames, units, drops = (
        pd.read_parquet(root / TABLES / f"{name}.parquet") for name in ("xr_frames", "xr_units", "xr_drops")
    )
    units = dict(list(units.groupby(keys)))
    drops_by_user = dict(list(drops.groupby(keys)))
    people = list(frames.groupby(keys))
    with ThreadPoolExecutor(jobs or os.cpu_count() or 1) as pool:
        parts = pool.map(
            lambda part: replay_user(program, part[1], units[part[0]], drops_by_user.get(part[0], drops.iloc[:0])),
            people,
        )
        return mark_on_time(pd.concat(parts, ignore_index=True)), units


def comparison_tables(root: Path) -> dict[str, pd.DataFrame]:
    # Agreement with 5G-LENA, frames on time per receiver, and frames held per lost unit.
    frames, units = replay_all(root)
    agreement = []
    for setting, receiver in SAME_RECEIVER.items():
        counts = frames[f"{setting}_packets"] != frames[f"{receiver}_packets"]
        times = frames[f"{setting}_last_ns"] // 1000 != frames[f"{receiver}_last_us"]
        verdict = frames[f"{setting}_on_time"] != frames[f"{receiver}_on_time"]
        agreement.append(
            {
                "timer_ms": int(setting.removeprefix("timer_")),
                "frames": len(frames),
                "other_packet_count": int(counts.sum()),
                "one_packet_less": int((frames[f"{receiver}_packets"] - frames[f"{setting}_packets"] == 1).sum()),
                "other_completion_time": int((times & ~counts).sum()),
                "other_on_time": int(verdict.sum()),
                "units": sum(len(table) for table in units.values()),
                "lost_units": sum(int((table["decoded_ns"] < 0).sum()) for table in units.values()),
            }
        )

    names = [name.removesuffix("_on_time") for name in frames.columns if name.endswith("_on_time")]
    receivers = []
    for users, group in frames.groupby("users"):
        by_user = group.groupby(["run", "user"])
        for name in names:
            cells = group.groupby("run")[f"{name}_on_time"].agg(["sum", "size"])
            share, low, high = ratio_interval(cells["sum"], cells["size"])
            receivers.append(
                {
                    "users": users,
                    "receiver": name,
                    "people": by_user.ngroups,
                    "satisfied": int((by_user[f"{name}_on_time"].mean() >= ON_TIME_SHARE).sum()),
                    "on_time": share,
                    "on_time_low": low,
                    "on_time_high": high,
                    "without_loss": sum(int((units[(users, *key)]["decoded_ns"] >= 0).all()) for key in by_user.groups),
                    "missing_packets": 1 - group[f"{name}_packets"].sum() / group["packets"].sum(),
                }
            )

    held = []
    for key, group in frames.groupby(["users", "run", "user"]):
        slack = permanent_holes(group, units[key])
        lost = float((units[key]["decoded_ns"] < 0).mean())
        for timer in (100, 8):
            refused_or_held = (group["immediate 0_on_time"] & ~group[f"rlc_reordering {timer}_on_time"]).sum()
            held.append(
                {
                    "few_losses": lost <= FEW_LOSSES,
                    "timer_ms": timer,
                    "holes": len(slack),
                    "late_frames": int(refused_or_held),
                    "calculated_late_frames": frames_held_per_hole(timer, slack, FRAME_INTERVAL_MS) * len(slack),
                }
            )
    held = pd.DataFrame(held)
    held = held[held["holes"] > 0].groupby(["few_losses", "timer_ms"])
    per_hole = held.sum().assign(people=held.size()).reset_index()
    return {
        "lena_xr_agreement": pd.DataFrame(agreement),
        "lena_xr_receivers": pd.DataFrame(receivers),
        "lena_xr_held_frames": per_hole,
    }
