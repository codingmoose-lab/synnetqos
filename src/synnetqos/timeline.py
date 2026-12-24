# Packet deliveries around one lost transport block, for the timeline figure.

from __future__ import annotations

from pathlib import Path

import pandas as pd

from synnetqos.downlink import simulate
from synnetqos.experiments import load_config
from synnetqos.results_store import write_table

RADIO_LOSSES = ("harq_exhausted", "nack_read_as_ack", "missed_grant_read_as_ack")
BEFORE_MS = 40.0
AFTER_MS = 140.0


def simulate_deliveries(root: Path, seconds: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    # Run the timeline cell and return its packets and holes.
    config = load_config(root)
    plan = config["experiments"]["timeline"]
    service = {key: value for key, value in config["services"][plan["service"]].items() if key != "label"}
    settings = {
        **config["cell"],
        **service,
        "users": plan["users"],
        "measured_s": seconds,
        "scenario": "timeline",
        "seed": plan["first_seed"],
    }
    tables = simulate(root, [(settings, plan["receivers"])], holes=True, deliveries=True)
    return tables["deliveries"], tables["holes"]


def isolated_loss(holes: pd.DataFrame) -> pd.Series:
    # First radio loss that shows up with the next frame and has no other lost hole nearby.
    lost = holes[holes["fate"] != "arrived"].sort_values(["user", "detected_us"])
    for _, hole in lost[lost["fate"].isin(RADIO_LOSSES)].iterrows():
        same_user = lost[lost["user"] == hole["user"]]
        distance_ms = (same_user["detected_us"] - hole["detected_us"]).abs() / 1000.0
        if hole["next_deadline_ms"] < 10.0 and (distance_ms < 200.0).sum() == 1:
            return hole
    raise ValueError("No isolated radio loss in this cell. Simulate a longer interval.")


def write_timeline(root: Path, seconds: float = 20.0) -> pd.DataFrame:
    # Store the packets near the chosen loss with times relative to its detection.
    deliveries, holes = simulate_deliveries(root, seconds)
    hole = isolated_loss(holes)
    packets = deliveries[deliveries["user"] == hole["user"]].copy()
    for name in ("arrival", "decoded", "delivered"):
        known = packets[f"{name}_us"].where(packets[f"{name}_us"] >= 0)
        packets[f"{name}_ms"] = (known - hole["detected_us"]) / 1000.0
    near = packets["arrival_ms"].between(-BEFORE_MS, AFTER_MS)
    columns = ["user", "receiver", "timer_ms", "count", "frame", "fate", "arrival_ms", "decoded_ms", "delivered_ms"]
    table = packets.loc[near, columns].reset_index(drop=True)
    table["count"] -= int(hole["first_count"])
    table["frame"] -= int(hole["frame"])
    write_table(root, "timeline_packets", table)
    return table
