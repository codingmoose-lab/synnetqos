# Consistency of the stored simulation tables.

from __future__ import annotations

import pytest

from synnetqos.results_store import connect


@pytest.fixture(scope="module")
def store(root):
    return connect(root)


def count(store, statement: str) -> int:
    return store.execute(f"SELECT count(*) FROM {statement}").fetchone()[0]


@pytest.mark.parametrize("table", ["users", "receivers", "holes", "silences"])
def test_every_row_belongs_to_a_scenario(store, table):
    assert count(store, f"{table} ANTI JOIN scenarios USING (experiment, scenario)") == 0


def test_every_cell_is_complete(store):
    assert (
        count(
            store,
            "(SELECT s.scenario FROM scenarios s LEFT JOIN users u USING (experiment, scenario) "
            "GROUP BY s.experiment, s.scenario, s.cells, s.users HAVING count(*) <> s.cells * s.users)",
        )
        == 0
    )


def test_frame_outcomes_add_up(store):
    assert (
        count(store, "receivers WHERE frames <> on_time + lost_on_radio + discarded + late_on_radio + given_up + held")
        == 0
    )


def test_no_receive_path_beats_immediate_delivery(store):
    assert (
        count(
            store,
            'receivers r JOIN receivers i USING (experiment, scenario, seed, "user") '
            "WHERE i.receiver = 'immediate' AND r.on_time > i.on_time",
        )
        == 0
    )


def test_immediate_delivery_holds_and_refuses_nothing(store):
    assert count(store, "receivers WHERE receiver = 'immediate' AND held + given_up + holds <> 0") == 0
