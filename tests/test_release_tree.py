# The decision tree rule against a second implementation and small examples.

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import reference_receivers as reference
from trace_tools import random_trace, replay, replay_holes

from synnetqos import release_tree

MS = 1000
THRESHOLD = 0.2


@pytest.fixture(scope="module")
def tree_file(root) -> str:
    return str(release_tree.simulator_file(root))


@pytest.mark.parametrize("seed", range(60))
def test_holes_and_their_features_agree(replay_program, tmp_path, seed):
    trace = random_trace(seed)
    found = replay_holes(replay_program, trace, tmp_path / "trace.txt")
    expected = reference.holes(trace, reference.rlc_reassembly(trace, 40 * MS))
    assert len(found) == len(expected)
    for ours, theirs in zip(found, expected, strict=True):
        assert ours == pytest.approx(theirs, abs=1e-3)


@pytest.mark.parametrize("seed", range(60))
@pytest.mark.parametrize("timer", [8, 100])
def test_decision_tree_rule_agrees(root, replay_program, tree_file, tmp_path, seed, timer):
    trace = random_trace(seed)
    handed = reference.rlc_reassembly(trace, 40 * MS)
    holes = pd.DataFrame(reference.holes(trace, handed), columns=["detected_us", "first_count", *release_tree.FEATURES])
    lost = release_tree.predict(release_tree.read(root), holes) > THRESHOLD
    given_up = set()
    for first, length in holes.loc[lost, ["first_count", "missing_packets"]].itertuples(index=False):
        given_up.update(range(first, first + length))
    name = f"decision_tree {timer} above={THRESHOLD}"
    result = replay(replay_program, trace, tmp_path / "trace.txt", [name], tree_file)[name]
    assert result["delivered"] == reference.pdcp_reordering(trace, handed, timer * MS, "given_up", given_up=given_up)


def test_stored_tree_gives_the_predictions_of_the_fitted_one(tmp_path):
    rng = np.random.default_rng(5)
    holes = pd.DataFrame({name: rng.integers(0, 40, 4000) / 4 for name in release_tree.FEATURES})
    holes["fate"] = np.where(holes["oldest_pending_ms"] + rng.normal(0, 2, 4000) > 7, "harq_exhausted", "arrived")
    tree = release_tree.classifier(4).fit(*release_tree.inputs(holes))
    (tmp_path / "config").mkdir()
    release_tree.write(tmp_path, tree, {8: 0.5})
    share = release_tree.predict(release_tree.read(tmp_path), holes)
    assert share == pytest.approx(tree.predict_proba(release_tree.inputs(holes)[0])[:, 1], abs=1e-6)


def test_release_threshold_balances_the_two_losses():
    # A permanent hole costs three frames and a recoverable one its own frame.
    assert release_tree.release_threshold(3.0) == 0.25
    assert release_tree.release_threshold(0.0) == 1.0
