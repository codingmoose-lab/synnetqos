# Satisfied and supported users on small examples.

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from synnetqos import capacity


def test_supported_users_interpolates_between_loads():
    loads = np.array([1, 2, 3, 4])
    share = np.array([1.0, 0.95, 0.85, 0.5])
    assert capacity.supported_users(share, loads)[0] == pytest.approx(2.5)


def test_supported_users_below_one_and_above_the_grid():
    loads = np.array([1, 2])
    assert capacity.supported_users(np.array([0.8, 0.5]), loads)[0] == pytest.approx(0.5)
    assert capacity.supported_users(np.array([1.0, 0.95]), loads)[0] == 2.0


def test_satisfied_counts_use_the_on_time_threshold():
    table = pd.DataFrame(
        {
            "receiver": "immediate",
            "timer_ms": 0,
            "seed": [1, 1, 1, 2, 2, 2],
            "users": [1, 2, 2, 1, 2, 2],
            "frames": 1000,
            "on_time": [990, 989, 1000, 1000, 995, 995],
        }
    )
    result = capacity.satisfied_counts(table)
    counts = result["counts"][("immediate", 0)]
    assert counts.tolist() == [[1.0, 1.0], [1.0, 2.0]]
    assert capacity.share_by_load(counts, result["loads"])[0].tolist() == [1.0, 0.75]


def test_ratio_interval_contains_the_ratio():
    value, low, high = capacity.ratio_interval(np.arange(1, 51), np.full(50, 100.0))
    assert value == pytest.approx(0.255)
    assert low < value < high
