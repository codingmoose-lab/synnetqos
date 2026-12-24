# A decision tree that tells permanent holes from recoverable ones.
#
# The receiver sees eight quantities when it detects a hole. The tree estimates the share of holes
# with these values that are never filled. Releasing a recoverable hole costs its own frame and
# releasing a permanent one saves the frames that would have been held, which fixes the threshold.

from __future__ import annotations

import tomllib
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.tree import DecisionTreeClassifier

CONFIG = Path("config/release_tree.toml")
# Same order as hole_features() in simulators/nr_downlink/receive_paths.cpp.
FEATURES = (
    "missing_packets",
    "pending_processes",
    "most_grants",
    "oldest_pending_ms",
    "silence_before_ms",
    "recent_holes",
    "quality_offset_db",
    "last_mcs",
)


DEPTHS = (2, 3, 4, 5, 6, 8, 10, 12)


def inputs(holes: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    # Return the feature matrix and whether each hole stayed open.
    return holes[list(FEATURES)].to_numpy(dtype=float), (holes["fate"] != "arrived").to_numpy()


def classifier(depth: int) -> DecisionTreeClassifier:
    # Decision tree with at least 100 holes in every leaf.
    return DecisionTreeClassifier(max_depth=depth, min_samples_leaf=100, random_state=0)


def cross_validated(model, holes: pd.DataFrame, folds: int = 5) -> np.ndarray:
    # Predict every hole with a model fitted to other cells.
    values, lost = inputs(holes)
    cells = holes["seed"].to_numpy()
    share = np.zeros(len(holes))
    for train, test in GroupKFold(folds).split(values, lost, cells):
        share[test] = clone(model).fit(values[train], lost[train]).predict_proba(values[test])[:, 1]
    return share


def choose_depth(holes: pd.DataFrame) -> pd.DataFrame:
    # Cross-validated scores of every tree depth. The smallest log loss wins.
    _, lost = inputs(holes)
    rows = []
    for depth in DEPTHS:
        share = cross_validated(classifier(depth), holes)
        rows.append({"depth": depth, **scores(lost, share)})
    return pd.DataFrame(rows)


def scores(lost: np.ndarray, share: np.ndarray) -> dict[str, float]:
    # Ranking and calibration scores of predicted shares.
    return {
        "area_under_roc": roc_auc_score(lost, share),
        "average_precision": average_precision_score(lost, share),
        "log_loss": log_loss(lost, np.clip(share, 1e-6, 1 - 1e-6)),
    }


def release_threshold(frames_held: float, frames_at_risk: float = 1.0) -> float:
    # Predicted share of permanent holes above which an immediate release loses fewer frames.
    #
    # frames_held is the mean number of frames that a permanent hole makes late under the timer.
    # frames_at_risk is the share of recoverable holes whose own frame would still be on time.
    return frames_at_risk / (frames_at_risk + frames_held)


def nodes(tree: DecisionTreeClassifier) -> list[dict]:
    # Return the nodes in the order used by the simulator.
    inner = tree.tree_
    share = inner.value[:, 0, 1] / inner.value[:, 0, :].sum(axis=1)
    rows = []
    for index in range(inner.node_count):
        leaf = inner.children_left[index] < 0
        rows.append(
            {
                "feature": -1 if leaf else int(inner.feature[index]),
                "threshold": 0.0 if leaf else float(inner.threshold[index]),
                "left": int(inner.children_left[index]),
                "right": int(inner.children_right[index]),
                "lost_share": float(share[index]),
                "holes": int(inner.n_node_samples[index]),
            }
        )
    return rows


def write(root: Path, tree: DecisionTreeClassifier, thresholds: dict[int, float]) -> Path:
    # Store the tree and one release threshold per timer.
    lines = ["# Written by scripts/01_fit_release_tree.py from the training cells.", "", "[release_above]"]
    lines += [f"{timer} = {value:.6f}" for timer, value in thresholds.items()]
    for node in nodes(tree):
        lines += ["", "[[nodes]]"]
        name = "leaf" if node["feature"] < 0 else FEATURES[node["feature"]]
        lines += [
            f'feature = "{name}"',
            f"threshold = {node['threshold']:.6f}",
            f"left = {node['left']}",
            f"right = {node['right']}",
            f"lost_share = {node['lost_share']:.6f}",
            f"holes = {node['holes']}",
        ]
    path = root / CONFIG
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def read(root: Path) -> dict:
    # Read the stored tree.
    with (root / CONFIG).open("rb") as file:
        return tomllib.load(file)


def simulator_file(root: Path) -> Path:
    # Write the stored tree in the text form read by the simulator.
    order = {name: index for index, name in enumerate(FEATURES)} | {"leaf": -1}
    lines = [
        f"{order[node['feature']]} {node['threshold']:.6f} {node['left']} {node['right']} {node['lost_share']:.6f}"
        for node in read(root)["nodes"]
    ]
    path = root / "build" / "release_tree.txt"
    path.parent.mkdir(exist_ok=True)
    path.write_text("# feature threshold left right lost_share\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return path


def predict(stored: dict, holes: pd.DataFrame) -> np.ndarray:
    # Evaluate the stored tree on hole records.
    values = {name: holes[name].to_numpy(dtype=float) for name in FEATURES}
    share = np.zeros(len(holes))
    node = np.zeros(len(holes), dtype=int)
    active = np.ones(len(holes), dtype=bool)
    table = stored["nodes"]
    while active.any():
        for index in np.unique(node[active]):
            here = active & (node == index)
            entry = table[index]
            if entry["feature"] == "leaf":
                share[here] = entry["lost_share"]
                active[here] = False
            else:
                below = values[entry["feature"]] <= entry["threshold"]
                node[here & below] = entry["left"]
                node[here & ~below] = entry["right"]
    return share
