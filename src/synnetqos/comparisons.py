# Tables that compare the receive paths over the same simulated cells.

from __future__ import annotations

from pathlib import Path

import pandas as pd

from synnetqos import capacity, model_checks, release_tree
from synnetqos.experiments import load_config
from synnetqos.results_store import connect, query

CRITERIA = (0.99, 0.95)


def user_tables(connection, root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    # Satisfied share at every load and supported users, with 95% cell bootstrap intervals.
    users = query(connection, root, "users_on_time")
    share_rows = []
    supported_rows = []
    for service, table in users.groupby("service", sort=False):
        for criterion in CRITERIA:
            counted = capacity.satisfied_counts(table, criterion)
            loads = counted["loads"]
            for (receiver, timer), counts in counted["counts"].items():
                weights = capacity.cell_weights(counts.shape[0])
                share = capacity.share_by_load(counts, loads)
                draws = capacity.share_by_load(counts, loads, weights)
                low, high = capacity.interval(capacity.supported_users(draws, loads))
                key = {"service": service, "receiver": receiver, "timer_ms": timer, "on_time_criterion": criterion}
                supported_rows.append(
                    {**key, "supported": capacity.supported_users(share, loads)[0], "low": low, "high": high}
                )
                for index, load in enumerate(loads):
                    low, high = capacity.interval(draws[:, index])
                    share_rows.append({**key, "users": load, "satisfied": share[0, index], "low": low, "high": high})
    return pd.DataFrame(share_rows), pd.DataFrame(supported_rows)


def tree_scores(connection, root: Path) -> pd.DataFrame:
    # Scores of the stored decision tree on cells that were not used to fit it.
    stored = release_tree.read(root)
    holes = query(connection, root, "scenario_holes", experiment="timers")
    rows = []
    for service, table in holes.groupby("service"):
        lost = (table["fate"] != "arrived").to_numpy()
        share = release_tree.predict(stored, table)
        row = {"service": service, "holes": len(table), "lost": int(lost.sum())}
        row |= release_tree.scores(lost, share)
        for timer, threshold in stored["release_above"].items():
            released = share > threshold
            row[f"released_with_{timer}_ms"] = int(released.sum())
            row[f"released_and_lost_with_{timer}_ms"] = int((released & lost).sum())
        rows.append(row)
    return pd.DataFrame(rows)


def comparison_tables(root: Path) -> dict[str, pd.DataFrame]:
    # Every table under results/analysis/ that comes from the simulated cells.
    connection = connect(root)
    satisfied, supported = user_tables(connection, root)
    return {
        "satisfied_users": satisfied,
        "supported_users": supported,
        "frame_outcomes": query(connection, root, "frame_outcomes"),
        "hold_causes": query(connection, root, "hold_causes"),
        "lost_holes": query(connection, root, "lost_holes"),
        "link_records": query(connection, root, "link_records"),
        "constant_flow": model_checks.constant_flow(connection, root),
        "frame_loss_by_timer": model_checks.frame_loss_by_timer(connection, root, load_config(root)),
        "timer_choices": model_checks.timer_choices(connection, root),
        "variation_choices": model_checks.variation_choices(connection, root),
        "choices_from_few_cells": model_checks.choices_from_few_cells(connection, root),
        "release_tree_scores": tree_scores(connection, root),
    }
