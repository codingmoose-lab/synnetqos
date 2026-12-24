# Random and hand-written packet traces for the receive path tests.

from __future__ import annotations

import csv
import io
import subprocess
from pathlib import Path

import numpy as np
from reference_receivers import (
    ARRIVED,
    DECODE_FAILED,
    DECODED,
    DISCARDED,
    GRANT,
    HARQ_EXHAUSTED,
    MISSED_GRANT_AS_ACK,
    NACK_READ_AS_ACK,
)

SLOT = 500
DECODE_DELAY = 860
ROUND_TRIP = 3000


def random_trace(seed: int, packets: int = 400) -> dict:
    # Queue, segment, discard and transmit packets with random HARQ outcomes.
    rng = np.random.default_rng(seed)
    loss = rng.choice([0.0, 0.05, 0.3])
    failure = rng.choice([0.1, 0.4])
    miss = rng.choice([0.0, 0.05])
    discard = rng.choice([0.0, 0.02, 0.2])
    sizes = rng.integers(60, 1400, packets)
    trace = {
        "packets": [{"bytes": int(size), "fate": None, "segment_number": None} for size in sizes],
        "blocks": [],
        "events": [],
    }
    queue: list[list[int]] = []
    created = 0
    numbered = 0
    notice: list[int] = []
    free_from = [0] * 16
    slot = 0
    while created < packets or queue:
        slot += 1
        now = slot * SLOT
        for _ in range(int(rng.integers(0, 5))):
            if created < packets:
                queue.append([created, 0])
                created += 1
        kept = []
        for count, sent in queue:
            if sent == 0 and rng.random() < discard:
                trace["packets"][count]["fate"] = DISCARDED
                notice.append(count)
            else:
                kept.append([count, sent])
        queue = kept
        free = [p for p in range(16) if free_from[p] <= now]
        if not queue or not free or rng.random() < 0.2:
            continue
        process = free[0]
        room = int(rng.integers(100, 5000))
        segments = []
        while queue and room > 0:
            count, sent = queue[0]
            size = trace["packets"][count]["bytes"]
            taken = min(size - sent, room)
            segments.append((count, sent, taken))
            room -= taken
            if taken < size and trace["packets"][count]["segment_number"] is None:
                trace["packets"][count]["segment_number"] = numbered
                numbered += 1
            queue[0][1] += taken
            if queue[0][1] == size:
                queue.pop(0)
        block = {"decoded": None, "fate": None, "segments": segments, "notice": notice}
        notice = []
        index = len(trace["blocks"])
        trace["blocks"].append(block)
        lost = rng.random() < loss
        sent_at = now
        first_grant = True
        for attempt in range(4):
            last = attempt == 3
            if rng.random() >= miss:
                trace["events"].append((sent_at, GRANT, process, index, first_grant))
                first_grant = False
                good = not lost and (last or rng.random() >= failure)
                kind = DECODED if good else DECODE_FAILED
                trace["events"].append((sent_at + DECODE_DELAY, kind, process, index, False))
                if good:
                    block["decoded"] = sent_at + DECODE_DELAY
                    block["fate"] = ARRIVED
                    break
            sent_at += ROUND_TRIP
        if block["fate"] is None:
            block["fate"] = int(rng.choice([HARQ_EXHAUSTED, NACK_READ_AS_ACK, MISSED_GRANT_AS_ACK]))
        free_from[process] = sent_at + ROUND_TRIP
    link = np.random.default_rng([seed, 1])
    for block in trace["blocks"]:
        block["mcs"] = int(link.integers(0, 28))
    trace["quality"] = [(time, float(link.integers(-20, 120)) / 4) for time in range(0, slot * SLOT, 5000)]
    finish_trace(trace)
    return trace


def finish_trace(trace: dict) -> None:
    # Set the fate of every packet, sort the events by time and fill in what a trace leaves out.
    trace.setdefault("quality", [])
    for block in trace["blocks"]:
        block.setdefault("mcs", 0)
    received = [0] * len(trace["packets"])
    for block in trace["blocks"]:
        for count, _, size in block["segments"]:
            if block["fate"] == ARRIVED:
                received[count] += size
            elif trace["packets"][count]["fate"] is None:
                trace["packets"][count]["fate"] = block["fate"]
    for packet, size in zip(trace["packets"], received, strict=True):
        if size == packet["bytes"]:
            packet["fate"] = ARRIVED
    trace["events"].sort(key=lambda event: event[0])


def write_trace(trace: dict, path: Path) -> None:
    # Write a trace in the text form read by replay_trace.
    lines = []
    for packet in trace["packets"]:
        number = -1 if packet["segment_number"] is None else packet["segment_number"]
        lines.append(f"packet {packet['bytes']} {packet['fate']} {number}")
    for block in trace["blocks"]:
        decoded = -1 if block["decoded"] is None else block["decoded"]
        words = [f"block {decoded} {block['fate']} {block['mcs']}"]
        words += [f"{count}:{offset}:{size}" for count, offset, size in block["segments"]]
        if block["notice"]:
            words += ["notice"] + [str(count) for count in block["notice"]]
        lines.append(" ".join(words))
    for time, kind, process, block, new_data in trace["events"]:
        lines.append(f"event {time} {kind} {process} {block} {int(new_data)}")
    lines += [f"quality {time} {value}" for time, value in trace["quality"]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def replay(program: Path, trace: dict, path: Path, receivers: list[str], tree: str = "none") -> dict:
    # Run the C++ receive paths and return the delivery time of every packet.
    write_trace(trace, path)
    text = subprocess.run(
        [str(program), str(path), tree, *receivers], check=True, capture_output=True, text=True
    ).stdout
    result: dict = {name: {"delivered": {}, "held": None} for name in receivers}
    for row in csv.DictReader(io.StringIO(text)):
        entry = result[row["receiver"]]
        entry["holds"] = int(row["holds"])
        entry["expiries"] = int(row["expiries"])
        entry["held"] = tuple(int(row[name]) for name in ("recovery_wait_us", "radio_loss_wait_us", "discard_wait_us"))
        if int(row["delivered_us"]) >= 0:
            entry["delivered"][int(row["count"])] = int(row["delivered_us"])
    return result


def replay_holes(program: Path, trace: dict, path: Path) -> list[dict]:
    # Holes with their features as found by the C++ code.
    write_trace(trace, path)
    text = subprocess.run([str(program), str(path), "holes"], check=True, capture_output=True, text=True).stdout
    return [{name: float(value) for name, value in row.items()} for row in csv.DictReader(io.StringIO(text))]
