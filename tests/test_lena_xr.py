# Replay over 5G-LENA units: contents of the units, holes and the stored cells.

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from synnetqos import lena_xr
from synnetqos.results_store import read_analysis


def packets(sizes, dropped=()):
    return pd.DataFrame({"bytes": sizes, "dropped": [number in dropped for number in range(len(sizes))]})


def test_units_are_filled_in_order():
    # Two whole packets and the start of a third need length fields of 2 and 1 bytes.
    contents = lena_xr.unit_contents(packets([100, 100, 100]), [2 + 100 + 2 + 100 + 1 + 30, 2 + 70])
    assert contents == [[(0, 0, 100), (1, 0, 100), (2, 0, 30)], [(2, 30, 70)]]


def test_dropped_packets_are_never_sent():
    assert lena_xr.unit_contents(packets([50, 60, 70], dropped={1}), [2 + 50 + 2 + 70]) == [[(0, 0, 50), (2, 0, 70)]]


def test_frames_are_cut_into_packets():
    frames = pd.DataFrame({"packets": [2, 1], "bytes": [1500, 900]})
    table = lena_xr.packet_table(frames, pd.DataFrame({"packet": [2]}))
    assert table["bytes"].tolist() == [1430, 130, 930]
    assert table["frame"].tolist() == [0, 0, 1]
    assert table["dropped"].tolist() == [False, False, True]


def test_lost_units_in_a_row_are_one_hole():
    ms = 1_000_000
    units = pd.DataFrame({"decoded_ns": [1 * ms, -1, -1, 6 * ms, 5 * ms, -1]})
    frames = pd.DataFrame(
        {"sent_ns": [0, 4 * ms], "immediate 0_last_us": [1000, 6000], "immediate 0_on_time": [True, True]}
    )
    # Detected at 5 ms by the unit that overtakes, and the next deadline is at 14 ms.
    assert lena_xr.permanent_holes(frames, units) == pytest.approx([9.0])


def test_stored_cells(root):
    frames = pd.read_parquet(root / lena_xr.TABLES / "xr_frames.parquet")
    receivers = read_analysis(root, "lena_xr_receivers").set_index(["receiver", "users"])
    for name in ("timer_100", "timer_8"):
        assert (frames[f"{name}_packets"] <= frames["packets"]).all()
        assert (receivers.loc["immediate 0", "on_time"] >= receivers.loc[name, "on_time"]).all()
    assert np.all(frames["packets"] == np.ceil(frames["bytes"] / lena_xr.PACKET_BYTES))
