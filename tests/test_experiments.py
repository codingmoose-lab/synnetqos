# Experiment plan and properties of the simulated cells that the comparisons rely on.

from __future__ import annotations

import pytest

from synnetqos import hold_model
from synnetqos.downlink import simulate
from synnetqos.experiments import cell_scenarios, load_config, plan_runs

EXPERIMENTS = ("training", "users", "timers", "variations", "constant_flow")
SHORT = {"warmup_s": 0.2, "measured_s": 1, "drain_s": 0.1}


@pytest.fixture(scope="module")
def config(root) -> dict:
    return load_config(root)


@pytest.mark.parametrize("experiment", EXPERIMENTS)
def test_the_simulator_accepts_every_scenario(root, experiment):
    runs, scenarios = plan_runs(root, experiment, [7])
    tables = simulate(root, [({**settings, **SHORT}, receivers) for settings, receivers in runs])
    assert set(tables["receivers"]["scenario"]) == set(scenarios["scenario"])
    assert len(tables["receivers"]) == sum(settings["users"] * len(receivers) for settings, receivers in runs)


def test_training_cells_share_no_seed_with_other_cells(config):
    seeds = {
        name: set(range(plan["first_seed"], plan["first_seed"] + plan["cells"]))
        for name, plan in config["experiments"].items()
        if "cells" in plan
    }
    training = seeds.pop("training")
    assert all(training.isdisjoint(others) for others in seeds.values())


def test_number_of_cells(config):
    cells = sum(len(cell_scenarios(config, name)) * config["experiments"][name]["cells"] for name in EXPERIMENTS)
    assert cells == 4340


def test_timer_sweep_covers_the_configurable_timers(config):
    assert tuple(config["receivers"]["timer_sweep"]["timers_ms"]) == hold_model.RRC_TIMERS_MS


def run(root, receivers: list[str], **changes) -> dict:
    settings = {**plan_runs(root, "users", [31])[0][5][0], "scenario": "cell", **SHORT, **changes}
    return simulate(root, [(settings, receivers)], holes=True)


def test_a_user_keeps_its_place_and_traffic_when_others_are_added(root):
    alone = run(root, ["immediate 0"], users=1)["users"]
    shared = run(root, ["immediate 0"], users=6)["users"]
    columns = ["mean_snr_db", "distance_m", "line_of_sight", "packets"]
    assert alone.loc[0, columns].tolist() == shared.loc[0, columns].tolist()


def test_receive_paths_do_not_change_the_radio_link(root):
    names = ["immediate 0", "rlc_reordering 100", "pdcp_reordering 0", "harq_indicator 100", "discard_notice 8"]
    table = run(root, names, users=9)["receivers"]
    columns = ["frames", "lost_on_radio", "discarded", "late_on_radio"]
    assert (table.groupby("user")[columns].nunique() == 1).all().all()


def test_the_same_seed_gives_the_same_cell(root):
    first = run(root, ["pdcp_reordering 10"])
    second = run(root, ["pdcp_reordering 10"])
    for name, table in first.items():
        assert table.equals(second[name]), name
