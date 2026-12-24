# Expand config/downlink_cells.toml into simulator runs and store their outputs.

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from synnetqos import release_tree
from synnetqos.downlink import simulate
from synnetqos.results_store import write_table

CONFIG = Path("config/downlink_cells.toml")


@dataclass(frozen=True)
class Scenario:
    # One cell configuration that is repeated over several seeds.

    name: str
    experiment: str
    settings: Mapping[str, object]
    receivers: tuple[str, ...]
    description: Mapping[str, object] = field(default_factory=dict)


def load_config(root: Path) -> dict:
    # Read the experiment settings.
    with (root / CONFIG).open("rb") as file:
        return tomllib.load(file)


def receiver_list(config: Mapping, choice: str | list[str]) -> tuple[str, ...]:
    # Return the receiver lines of a named set, or the list itself.
    if isinstance(choice, list):
        return tuple(choice)
    entry = config["receivers"][choice]
    if isinstance(entry, list):
        return tuple(entry)
    timed = [f"{kind} {timer}" for kind in entry["kinds"] for timer in entry["timers_ms"]]
    return tuple(entry["also"] + timed)


def cell_scenarios(config: Mapping, experiment: str) -> list[Scenario]:
    # List the scenarios of one experiment.
    plan = config["experiments"][experiment]
    scenarios = []
    if experiment == "constant_flow":
        base = {**config["cell"], **config["constant_flow"]}
        receivers = ["immediate 0"] + [f"pdcp_reordering {timer}" for timer in plan["timers_ms"]]
        for rate in plan["losses_per_second"]:
            lost_share = rate * base["packet_interval_ms"] / 1000.0
            name = f"constant_{rate:g}_losses_per_second".replace(".", "p")
            scenarios.append(
                Scenario(
                    name,
                    experiment,
                    {**base, "fixed_error": [lost_share]},
                    tuple(receivers),
                    {"service": "constant", "users": 1, "losses_per_second": rate},
                )
            )
        return scenarios

    variations = config["variations"] if experiment == "variations" else {"": {}}
    for service in plan["services"]:
        traffic = {key: value for key, value in config["services"][service].items() if key != "label"}
        for users in plan["users"]:
            for variation, changes in variations.items():
                name = f"{service}_{users:02d}_users" + (f"_{variation}" if variation else "")
                settings = {**config["cell"], **traffic, "users": users}
                settings.update({key: value for key, value in changes.items() if key != "label"})
                scenarios.append(
                    Scenario(
                        name,
                        experiment,
                        settings,
                        receiver_list(config, plan["receivers"]),
                        {"service": service, "users": users, "variation": variation},
                    )
                )
    return scenarios


def with_thresholds(receivers: tuple[str, ...], thresholds: Mapping[str, float]) -> list[str]:
    # Add the release threshold of the stored tree to every decision tree receiver.
    return [
        f"{receiver} above={thresholds[receiver.split()[1]]}" if receiver.startswith("decision_tree") else receiver
        for receiver in receivers
    ]


def plan_runs(
    root: Path, experiment: str, seeds: Sequence[int]
) -> tuple[list[tuple[Mapping[str, object], list[str]]], pd.DataFrame]:
    # Settings and receivers of every cell, and one row per scenario.
    config = load_config(root)
    scenarios = cell_scenarios(config, experiment)
    uses_tree = any(receiver.startswith("decision_tree") for item in scenarios for receiver in item.receivers)
    thresholds = release_tree.read(root)["release_above"] if uses_tree else {}
    tree_file = {"release_tree": str(release_tree.simulator_file(root))} if uses_tree else {}
    runs = []
    rows = []
    for scenario in scenarios:
        row = {"experiment": experiment, "scenario": scenario.name, **scenario.description, "cells": len(seeds)}
        row.update({key: value for key, value in scenario.settings.items() if not isinstance(value, list)})
        rows.append(row)
        receivers = with_thresholds(scenario.receivers, thresholds)
        for seed in seeds:
            runs.append(({**scenario.settings, "scenario": scenario.name, "seed": seed, **tree_file}, receivers))
    return runs, pd.DataFrame(rows)


def simulate_experiment(
    root: Path, experiment: str, seeds: Sequence[int] | None = None, jobs: int | None = None
) -> dict[str, pd.DataFrame]:
    # Simulate the cells of an experiment and return its tables.
    plan = load_config(root)["experiments"][experiment]
    if seeds is None:
        seeds = range(plan["first_seed"], plan["first_seed"] + plan["cells"])
    runs, scenarios = plan_runs(root, experiment, seeds)
    tables = simulate(root, runs, holes=plan.get("holes", False), silences=plan.get("silences", False), jobs=jobs)
    for table in tables.values():
        table.insert(0, "experiment", experiment)
    return {**tables, "scenarios": scenarios}


def run_experiment(root: Path, experiment: str, jobs: int | None = None, cells: int | None = None) -> dict:
    # Simulate an experiment and write its tables under results/nr_downlink/.
    plan = load_config(root)["experiments"][experiment]
    first = plan["first_seed"]
    tables = simulate_experiment(root, experiment, range(first, first + (cells or plan["cells"])), jobs)
    for name, table in tables.items():
        write_table(root, f"{experiment}_{name}", table)
    return tables
