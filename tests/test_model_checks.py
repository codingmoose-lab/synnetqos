# Selection of hole records for the closed form.

from __future__ import annotations

import pandas as pd
import pytest

from synnetqos.model_checks import UNSEEN_BY_GNB, added_loss, hole_inputs


@pytest.fixture
def holes() -> pd.DataFrame:
    rows = [
        # seed, user, frame, fate, frame decoded on time, time to the next deadline, recovery
        (1, 0, 5, "arrived", 1, 8.0, 2.0),
        (1, 0, 5, "arrived", 1, 7.0, 4.5),
        (1, 1, 5, "arrived", 0, 8.0, 9.0),
        (1, 0, 9, "harq_exhausted", 0, 7.5, None),
        (1, 1, 9, "discarded", 0, 6.5, None),
        (2, 0, 5, "nack_read_as_ack", 0, 8.5, None),
        (2, 0, 7, "arrived", 1, 9.0, 1.0),
    ]
    names = ["seed", "user", "frame", "fate", "frame_decoded_on_time", "next_deadline_ms", "recovery_ms"]
    return pd.DataFrame(rows, columns=names)


def test_a_frame_with_two_recoverable_holes_counts_once(holes):
    inputs = hole_inputs(holes, 100, 16.7, "pdcp_reordering")
    # The frame of user 1 was late in any case, so its recovery does not matter.
    assert sorted(inputs["recovery"]) == [1.0, 4.5]


def test_dropped_packets_leave_holes_only_in_the_nr_path(holes):
    assert sorted(hole_inputs(holes, 100, 16.7, "pdcp_reordering")["slack"]) == [6.5, 7.5, 8.5]
    assert sorted(hole_inputs(holes, 100, 16.7, "rlc_reordering")["slack"]) == [7.5, 8.5]


def test_losses_that_the_gnb_cannot_see(holes):
    seen = holes[~holes["fate"].isin(UNSEEN_BY_GNB)]
    assert sorted(hole_inputs(seen, 100, 16.7, "rlc_reordering")["slack"]) == [7.5]


def test_added_loss_sums_over_cells():
    cells = pd.DataFrame(
        {
            "receiver": "pdcp_reordering",
            "timer_ms": [5, 5, 100, 100],
            "frames": [100, 300, 100, 300],
            "given_up": [1, 1, 0, 0],
            "held": [0, 2, 4, 8],
        }
    )
    assert added_loss(cells)["added"].tolist() == [0.01, 0.03]
