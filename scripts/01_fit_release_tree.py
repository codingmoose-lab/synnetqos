# Simulate the training cells and fit the decision tree of the decision tree rule.

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from synnetqos import hold_model, release_tree
from synnetqos.experiments import load_config, run_experiment

TIMERS_MS = (8, 100)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Simulate the training cells and fit the decision tree of the decision tree rule."
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--jobs", type=int)
    parser.add_argument("--cells", type=int, help="cells per scenario, default from the configuration")
    options = parser.parse_args()
    root = options.root.resolve()

    holes = run_experiment(root, "training", options.jobs, options.cells)["holes"]
    lost = holes["fate"] != "arrived"
    print(f"{len(holes)} holes, {int(lost.sum())} never filled")

    table = release_tree.choose_depth(holes)
    table.to_csv(root / "results/nr_downlink/release_tree_depth.csv", index=False, float_format="%.6f")
    depth = int(table.loc[table["log_loss"].idxmin(), "depth"])
    values, target = release_tree.inputs(holes)
    tree = release_tree.classifier(depth).fit(values, target)

    interval = 1000.0 / load_config(root)["services"]["vr"]["frames_per_second"]
    slack = holes.loc[lost, "next_deadline_ms"].dropna()
    at_risk = float(np.mean(holes.loc[~lost, "frame_decoded_on_time"]))
    thresholds = {
        timer: release_tree.release_threshold(hold_model.frames_held_per_hole(timer, slack, interval), at_risk)
        for timer in TIMERS_MS
    }
    path = release_tree.write(root, tree, thresholds)
    print(table.round(4).to_string(index=False))
    print(f"Depth {depth}, {tree.get_n_leaves()} leaves, release thresholds {thresholds}")
    print(f"Wrote {path.relative_to(root)}")


if __name__ == "__main__":
    main()
