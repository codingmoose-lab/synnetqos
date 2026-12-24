# Satisfied and supported users in the sense of 3GPP TR 38.838, with cell bootstrap intervals.
#
# A user is satisfied if at least 99% of its frames arrive within the delay budget. The number of
# supported users is the largest load at which at least 90% of the users are satisfied, with linear
# interpolation between whole numbers of users.

from __future__ import annotations

import numpy as np
import pandas as pd

ON_TIME_SHARE = 0.99
SATISFIED_SHARE = 0.9
DRAWS = 2000


def satisfied_counts(table: pd.DataFrame, on_time_share: float = ON_TIME_SHARE) -> dict:
    # Count satisfied users per receive path, cell and load.
    #
    # table needs the columns receiver, timer_ms, seed, users, frames and on_time.
    marked = table.assign(satisfied=table["on_time"] >= on_time_share * table["frames"])
    grouped = marked.groupby(["receiver", "timer_ms", "seed", "users"], sort=True)["satisfied"].sum()
    wide = grouped.unstack("users")
    loads = wide.columns.to_numpy(dtype=int)
    return {
        "loads": loads,
        "counts": {key: part.to_numpy(dtype=float) for key, part in wide.groupby(level=["receiver", "timer_ms"])},
    }


def share_by_load(counts: np.ndarray, loads: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    # Share of satisfied users at every load, for all cells or for weighted cells (draws x cells).
    if weights is None:
        weights = np.ones((1, counts.shape[0]))
    totals = weights @ counts
    return totals / (weights.sum(axis=1, keepdims=True) * loads)


def supported_users(share: np.ndarray, loads: np.ndarray, target: float = SATISFIED_SHARE) -> np.ndarray:
    # Load at which the satisfied share first falls to the target. An empty cell counts as satisfied.
    share = np.atleast_2d(share)
    grid = np.concatenate([[0.0], loads.astype(float)])
    values = np.hstack([np.ones((share.shape[0], 1)), share])
    below = values < target
    first = np.where(below.any(axis=1), below.argmax(axis=1), len(grid) - 1)
    row = np.arange(share.shape[0])
    upper, lower = values[row, first - 1], values[row, first]
    step = np.where(upper > lower, (upper - target) / np.where(upper > lower, upper - lower, 1.0), 1.0)
    crossing = grid[first - 1] + np.clip(step, 0.0, 1.0) * (grid[first] - grid[first - 1])
    return np.where(below.any(axis=1), crossing, grid[-1])


def cell_weights(cells: int, draws: int = DRAWS, seed: int = 20260612) -> np.ndarray:
    # Bootstrap weights that resample whole cells.
    return np.random.default_rng(seed).multinomial(cells, np.full(cells, 1.0 / cells), size=draws).astype(float)


def interval(values: np.ndarray, level: float = 0.95) -> tuple[float, float]:
    # Percentile interval of bootstrap draws.
    tail = (1.0 - level) / 2.0
    low, high = np.quantile(values, [tail, 1.0 - tail])
    return float(low), float(high)


def ratio_interval(numerator: np.ndarray, denominator: np.ndarray, draws: int = DRAWS) -> tuple[float, float, float]:
    # Ratio of sums over cells with a cell bootstrap interval.
    numerator = np.asarray(numerator, dtype=float)
    denominator = np.asarray(denominator, dtype=float)
    weights = cell_weights(len(numerator), draws)
    low, high = interval((weights @ numerator) / (weights @ denominator))
    return float(numerator.sum() / denominator.sum()), low, high
