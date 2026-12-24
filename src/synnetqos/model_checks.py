# Compare the closed-form expressions with the simulated cells and choose timers with them.

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd

from synnetqos import hold_model
from synnetqos.capacity import ratio_interval
from synnetqos.results_store import query

RECEIVE_PATHS = ("rlc_reordering", "pdcp_reordering")
# The gNB takes these blocks for delivered ones.
UNSEEN_BY_GNB = ("nack_read_as_ack", "missed_grant_read_as_ack")
RECORDED_CELLS = (1, 2, 5, 10, 20, 40)
RECORD_DRAWS = 200


def constant_flow(connection, root: Path) -> pd.DataFrame:
    # Measured and calculated hold share, holds, late packets and exact-length silences.
    cells = query(connection, root, "constant_flow")
    rows = []
    for (rate, timer), group in cells.groupby(["losses_per_second", "timer_ms"]):
        # A loss is seen only if the next packet arrives, so equal losses in a row form one hole.
        interval_s = 0.001
        holes = rate * (1.0 - rate * interval_s)
        slack = 10.0 - group["radio_delay_ms"].to_numpy()
        row = {"losses_per_second": rate, "timer_ms": timer, "cells": len(group), "slack_ms": slack.mean()}
        calculated = {
            "hold_share": hold_model.hold_share(holes, timer),
            "holds_per_second": hold_model.holds_per_second(holes, timer),
            "late_share": float(np.mean(hold_model.late_share(holes, timer, slack))),
            "exact_silences_per_second": hold_model.back_to_back_per_second(holes, timer),
        }
        for name, value in calculated.items():
            measured = group[name].to_numpy()
            spread = measured.std(ddof=1) / np.sqrt(len(measured)) * 1.96
            row |= {name: measured.mean(), f"{name}_margin": spread, f"{name}_calculated": float(value)}
        rows.append(row)
    return pd.DataFrame(rows)


def hole_inputs(holes: pd.DataFrame, frames: int, frame_interval: float, path: str) -> dict:
    # Quantities that the frame form of the hold model needs, taken from hole records.
    recovered = holes[(holes["fate"] == "arrived") & (holes["frame_decoded_on_time"] == 1)]
    lost = holes[holes["fate"] != "arrived"]
    if path == "rlc_reordering":
        # Packets dropped in the queue never receive an RLC sequence number.
        lost = lost[lost["fate"] != "discarded"]
    return {
        "frames": frames,
        "slack": lost["next_deadline_ms"].dropna().to_numpy(),
        "recovery": recovered.groupby(["seed", "user", "frame"])["recovery_ms"].max().to_numpy(),
        "frame_interval": frame_interval,
    }


def frames_per_scenario(connection, experiment: str, parity: int | None = None) -> pd.Series:
    # Frames that arrived in the measured interval, counted once per user.
    where = "" if parity is None else f"AND r.seed % 2 = {parity}"
    table = connection.execute(
        "SELECT r.scenario, sum(r.frames)::BIGINT AS frames FROM receivers r "
        f"WHERE r.experiment = '{experiment}' AND r.receiver = 'immediate' {where} GROUP BY ALL"
    ).df()
    return table.set_index("scenario")["frames"]


def frame_loss_by_timer(connection, root: Path, config: Mapping) -> pd.DataFrame:
    # Added frame loss for every timer, simulated and calculated.
    #
    # The calculation uses hole records twice: from the training cells, which share no seed with the
    # timer cells, and from the timer cells themselves, which leaves only the error of the expression.
    interval = 1000.0 / config["services"]["vr"]["frames_per_second"]
    sources = {
        suffix: (query(connection, root, "scenario_holes", experiment=name), frames_per_scenario(connection, name))
        for suffix, name in (("calculated", "training"), ("same_cells", "timers"))
    }
    cells = connection.execute(
        "SELECT s.service, s.users, r.receiver, r.timer_ms, r.seed, "
        "sum(r.frames) AS frames, sum(r.given_up) AS given_up, sum(r.held) AS held "
        "FROM receivers r JOIN scenarios s USING (experiment, scenario) "
        "WHERE r.experiment = 'timers' AND r.receiver <> 'immediate' GROUP BY ALL ORDER BY ALL"
    ).df()
    rows = []
    for (service, users, path, timer), group in cells.groupby(["service", "users", "receiver", "timer_ms"]):
        row = {"service": service, "users": users, "receiver": path, "timer_ms": timer, "cells": len(group)}
        for name, column in (("refused", "given_up"), ("held", "held")):
            share, low, high = ratio_interval(group[column], group["frames"])
            row |= {name: share, f"{name}_low": low, f"{name}_high": high}
        for suffix, (records, frames) in sources.items():
            holes = records[(records["service"] == service) & (records["users"] == users)]
            inputs = hole_inputs(holes, int(frames[holes["scenario"].iloc[0]]), interval, path)
            refused, held = hold_model.frame_loss(np.array([timer], dtype=float), **inputs)
            row |= {
                f"refused_{suffix}": float(refused[0]),
                f"held_{suffix}": float(held[0]),
                f"lost_holes_{suffix}": len(inputs["slack"]),
            }
        rows.append(row)
    return pd.DataFrame(rows)


def recovery_quantile(inputs: Mapping, share: float = 0.999) -> float:
    # Time within which the given share of recoverable holes has been filled.
    return float(np.quantile(inputs["recovery"], share)) if len(inputs["recovery"]) else 0.0


def slack_quantile(inputs: Mapping, share: float = 0.05) -> float:
    # Slack that all but the given share of lost holes exceed.
    return float(np.quantile(inputs["slack"], share)) if len(inputs["slack"]) else float("nan")


def added_loss(cells: pd.DataFrame) -> pd.DataFrame:
    # Frames refused or held per receive path and timer, as a share of all frames.
    totals = cells.groupby(["receiver", "timer_ms"])[["frames", "given_up", "held"]].sum()
    return ((totals["given_up"] + totals["held"]) / totals["frames"]).rename("added").reset_index()


def compare_choice(holes: pd.DataFrame, frames: int, cells: pd.DataFrame, path: str) -> dict:
    # Choose a timer from hole records and look up what it and others cost in separate cells.
    interval = 1000.0 / cells["frames_per_second"].iloc[0]
    inputs = hole_inputs(holes, frames, interval, path)
    chosen = hold_model.choose_timer(**inputs)
    seen = holes[~holes["fate"].isin(UNSEEN_BY_GNB)]
    chosen_from_seen = hold_model.choose_timer(**hole_inputs(seen, frames, interval, path))
    refused, held = hold_model.frame_loss(np.array([chosen, 100.0]), **inputs)
    measured = added_loss(cells)
    timers = measured[measured["receiver"] == path].set_index("timer_ms")["added"]
    others = measured.set_index(["receiver", "timer_ms"])["added"]
    return {
        "receiver": path,
        "recovery_ms": recovery_quantile(inputs),
        "slack_ms": slack_quantile(inputs),
        "chosen_ms": chosen,
        "chosen_calculated": float(refused[0] + held[0]),
        "chosen_measured": float(timers.get(chosen, np.nan)),
        "chosen_from_seen_ms": chosen_from_seen,
        "chosen_from_seen_measured": float(timers.get(chosen_from_seen, np.nan)),
        "best_ms": int(timers.idxmin()),
        "best_measured": float(timers.min()),
        "timer_100_calculated": float(refused[1] + held[1]),
        "timer_100_measured": float(timers.loc[100]),
        "harq_indicator": float(others.loc[("harq_indicator", 100)]),
        "harq_indicator_after_wait": float(others.loc[("harq_indicator_after_wait", 100)]),
        "harq_indicator_after_wait_8": float(others.loc[("harq_indicator_after_wait", 8)]),
        "decision_tree_8": float(others.loc[("decision_tree", 8)]),
        "decision_tree_100": float(others.loc[("decision_tree", 100)]),
        "discard_notice_8": float(others.loc[("discard_notice", 8)]),
        "fate_known": float(others.loc[("fate_known", 100)]),
    }


def cell_totals(connection, experiment: str) -> pd.DataFrame:
    # Frame outcomes per cell and receive path.
    return connection.execute(
        "SELECT r.scenario, s.service, s.users, coalesce(s.variation, '') AS variation, "
        "s.frames_per_second, r.seed, r.receiver, r.timer_ms, "
        "sum(r.frames) AS frames, sum(r.on_time) AS on_time, "
        "sum(r.given_up) AS given_up, sum(r.held) AS held "
        "FROM receivers r JOIN scenarios s USING (experiment, scenario) "
        f"WHERE r.experiment = '{experiment}' GROUP BY ALL ORDER BY ALL"
    ).df()


def timer_choices(connection, root: Path) -> pd.DataFrame:
    # Timers chosen from the training cells and tried in the user-count cells.
    holes = query(connection, root, "scenario_holes", experiment="training")
    frames = frames_per_scenario(connection, "training")
    cells = cell_totals(connection, "users")
    rows = []
    for (service, users, scenario), group in holes.groupby(["service", "users", "scenario"], sort=False):
        tried = cells[cells["scenario"] == scenario]
        for path in RECEIVE_PATHS:
            choice = compare_choice(group, int(frames[scenario]), tried, path)
            rows.append({"service": service, "users": users, **choice})
    return pd.DataFrame(rows)


def variation_choices(connection, root: Path) -> pd.DataFrame:
    # Timers chosen from the odd-numbered cells of a variation and tried in the even-numbered ones.
    holes = query(connection, root, "scenario_holes", experiment="variations")
    holes = holes[holes["seed"] % 2 == 1]
    frames = frames_per_scenario(connection, "variations", parity=1)
    cells = cell_totals(connection, "variations")
    cells = cells[cells["seed"] % 2 == 0]
    rows = []
    for (variation, scenario), group in holes.groupby(["variation", "scenario"]):
        tried = cells[cells["scenario"] == scenario]
        choice = compare_choice(group, int(frames[scenario]), tried, "pdcp_reordering")
        rows.append({"variation": variation, **choice})
    return pd.DataFrame(rows)


def choices_from_few_cells(connection, root: Path, users: int = 6) -> pd.DataFrame:
    # Timers chosen from the records of a few training cells and tried in the timer cells.
    #
    # A single cell is taken from each training cell in turn, larger sets are drawn at random.
    holes = query(connection, root, "scenario_holes", experiment="training")
    holes = holes[holes["users"] == users]
    frames = connection.execute(
        "SELECT scenario, seed, sum(frames)::BIGINT AS frames FROM receivers "
        "WHERE experiment = 'training' AND receiver = 'immediate' GROUP BY ALL"
    ).df()
    totals = cell_totals(connection, "timers")
    generator = np.random.default_rng(20261224)
    rows = []
    for (service, scenario), group in holes.groupby(["service", "scenario"], sort=False):
        tried = totals[totals["scenario"] == scenario]
        interval = 1000.0 / tried["frames_per_second"].iloc[0]
        measured = added_loss(tried)
        cell_frames = frames[frames["scenario"] == scenario].set_index("seed")["frames"].sort_index()
        for path in RECEIVE_PATHS:
            loss = measured[measured["receiver"] == path].set_index("timer_ms")["added"]
            records = [
                hole_inputs(group[group["seed"] == seed], count, interval, path) for seed, count in cell_frames.items()
            ]
            for count in RECORDED_CELLS:
                if count > len(records):
                    continue
                if count == 1:
                    sets = np.arange(len(records)).reshape(-1, 1)
                else:
                    sets = [generator.choice(len(records), count, replace=False) for _ in range(RECORD_DRAWS)]
                chosen = [
                    hold_model.choose_timer(
                        frames=sum(records[index]["frames"] for index in chosen_cells),
                        slack=np.concatenate([records[index]["slack"] for index in chosen_cells]),
                        recovery=np.concatenate([records[index]["recovery"] for index in chosen_cells]),
                        frame_interval=interval,
                    )
                    for chosen_cells in sets
                ]
                losses = loss.loc[chosen].to_numpy()
                rows.append(
                    {
                        "service": service,
                        "users": users,
                        "receiver": path,
                        "recorded_cells": count,
                        "sets": len(sets),
                        "lost_holes_per_cell": float(np.mean([len(item["slack"]) for item in records])),
                        "shortest_ms": min(chosen),
                        "longest_ms": max(chosen),
                        "mean_loss": float(losses.mean()),
                        "loss_p95": float(np.quantile(losses, 0.95)),
                        "best_loss": float(loss.min()),
                    }
                )
    return pd.DataFrame(rows)
