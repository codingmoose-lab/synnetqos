# LaTeX tables and number macros, written from the result tables.

from __future__ import annotations

from pathlib import Path

import pandas as pd

from synnetqos import hold_model, release_tree
from synnetqos.experiments import load_config
from synnetqos.results_store import STORE, read_analysis

LATEX_FOLDER = Path("manuscript")
ENOUGH_SILENCES = 500

RECEIVERS = (
    ("immediate", 0, "Immediate delivery"),
    ("rlc_reordering", 100, "LTE-type path, 100 ms timer"),
    ("rlc_reordering", 8, "LTE-type path, 8 ms timer"),
    ("pdcp_reordering", 100, "NR path, 100 ms timer"),
    ("pdcp_reordering", 8, "NR path, 8 ms timer"),
    ("harq_indicator", 100, "HARQ indicator, 100 ms timer"),
    ("harq_indicator_after_wait", 100, "HARQ indicator after 3.5 ms, 100 ms timer"),
    ("harq_indicator_after_wait", 8, "HARQ indicator after 3.5 ms, 8 ms timer"),
    ("decision_tree", 100, "Decision tree, 100 ms timer"),
    ("decision_tree", 8, "Decision tree, 8 ms timer"),
    ("discard_notice", 100, "Drop notice, 100 ms timer"),
    ("discard_notice", 8, "Drop notice, 8 ms timer"),
)


def pick(table: pd.DataFrame, **values: object) -> pd.Series:
    # Return the only row with the given values.
    for name, value in values.items():
        table = table[table[name] == value]
    if len(table) != 1:
        raise ValueError(f"Expected one row for {values}, found {len(table)}")
    return table.iloc[0]


def share_text(part: float, whole: float = 1.0, decimals: int = 2) -> str:
    # Share in percent with the given number of decimals.
    return f"{100 * part / whole:.{decimals}f}"


def range_text(values: pd.Series, name: str, decimals: int, factor: float = 1.0) -> dict[str, str]:
    # Smallest and largest value under the names <name>Lowest and <name>Highest.
    return {
        f"{name}Lowest": f"{factor * values.min():.{decimals}f}",
        f"{name}Highest": f"{factor * values.max():.{decimals}f}",
    }


def supported_text(row: pd.Series) -> str:
    # Supported users with the interval, or below one.
    if row["high"] < 1.0:
        return "$<1$"
    if row["supported"] < 1.0:
        return f"$<1$ (0--{row['high']:.1f})"
    return f"{row['supported']:.1f} ({row['low']:.1f}--{row['high']:.1f})"


def supported_table(root: Path) -> str:
    # Supported users and satisfied users of a single-user cell for every receive path.
    supported = read_analysis(root, "supported_users")
    satisfied = read_analysis(root, "satisfied_users")
    lines = []
    for receiver, timer, label in RECEIVERS:
        cells = [label]
        for service in ("vr", "gaming"):
            key = {"service": service, "receiver": receiver, "timer_ms": timer, "on_time_criterion": 0.99}
            alone = pick(satisfied, **key, users=1)
            cells += [f"{100 * alone['satisfied']:.0f}", supported_text(pick(supported, **key))]
        lines.append(" & ".join(cells) + r"\\")
    return "\n".join(lines) + "\n"


def timer_table(root: Path) -> str:
    # Timers chosen by the closed form and frames that each release rule adds to the loss.
    labels = {name: entry["label"] for name, entry in load_config(root)["variations"].items()}
    base = read_analysis(root, "timer_choices")
    first = [
        ("Virtual reality", pick(base, service="vr", users=6, receiver="pdcp_reordering")),
        ("Cloud gaming", pick(base, service="gaming", users=6, receiver="pdcp_reordering")),
    ]
    changed = read_analysis(root, "variation_choices").set_index("variation")
    rows = first + [(label, changed.loc[name]) for name, label in labels.items()]
    lines = []
    for index, (label, row) in enumerate(rows):
        cells = [
            label.replace("%", r"\%"),
            f"{row['recovery_ms']:.1f}",
            f"{row['slack_ms']:.1f}",
            f"{row['chosen_ms']:.0f}",
            share_text(row["chosen_measured"], decimals=3),
            share_text(row["best_measured"], decimals=3),
            share_text(row["timer_100_measured"]),
            share_text(row["harq_indicator"]),
            share_text(row["harq_indicator_after_wait_8"], decimals=3),
            share_text(row["decision_tree_8"], decimals=3),
        ]
        lines.append(" & ".join(cells) + r"\\" + (r"\addlinespace" if index == 1 else ""))
    return "\n".join(lines) + "\n"


def lena_table(root: Path) -> str:
    # Counted and calculated holds of the archived 5G-LENA runs.
    silences = read_analysis(root, "lena_silences").set_index("timer_ms")
    events = read_analysis(root, "lena_timer_events")
    lines = []
    for timer in (100, 70, 35):
        row = silences.loc[timer]
        calculated = "fitted" if timer == 100 else f"{row['silences_calculated']:.0f}"
        lines.append(
            f"33--48 & 2 & {timer} & Silences of one timer & {row['silences_counted']:.0f} & {calculated}" + r"\\"
        )
    ratio = silences.loc[35, "holds_per_second_calculated"] / silences.loc[100, "holds_per_second_calculated"]
    for start, interval in ((0, 2), (1, 2), (1, 4)):
        part = events[(events["staggered_start"] == start) & (events["packet_interval_ms"] == interval)]
        count = part.set_index("timer_ms")["timer_expiries"]
        name = f"{interval}, staggered" if start else f"{interval}"
        lines.append(f"49--64 & {name} & 100 & Timer expiries & {count[100]:,} & reference" + r"\\")
        lines.append(f"49--64 & {name} & 35 & Timer expiries & {count[35]:,} & {ratio * count[100]:,.0f}" + r"\\")
    return "\n".join(lines) + "\n"


XR_RECEIVERS = (
    ("immediate 0", "Immediate delivery", "replay"),
    ("timer_100", "RLC class, 100 ms timer", "module"),
    ("timer_8", "RLC class, 8 ms timer", "module"),
    ("out_of_order", "RLC class, delivery out of order", "module"),
    ("pdcp_reordering 100", "NR path, 100 ms timer", "replay"),
    ("pdcp_reordering 8", "NR path, 8 ms timer", "replay"),
)


def xr_table(root: Path) -> str:
    # Frames on time and satisfied users in the video cells simulated with 5G-LENA.
    table = read_analysis(root, "lena_xr_receivers").set_index(["receiver", "users"])
    lines = []
    for receiver, label, source in XR_RECEIVERS:
        rows = table.loc[receiver]
        shares = " & ".join(f"{100 * share:.1f}" for share in rows["on_time"])
        lines.append(f"{label} & {source} & {shares} & {rows['satisfied'].sum()}" + r"\\")
    return "\n".join(lines) + "\n"


def user_numbers(root: Path) -> dict[str, str]:
    # Supported and satisfied users.
    supported = read_analysis(root, "supported_users")
    satisfied = read_analysis(root, "satisfied_users")
    outcomes = read_analysis(root, "frame_outcomes")
    result = {}
    for service, title in (("vr", "Vr"), ("gaming", "Cg")):
        strict = {"service": service, "on_time_criterion": 0.99}
        row = pick(supported, **strict, receiver="immediate", timer_ms=0)
        result[f"{title}Immediate"] = f"{row['supported']:.1f}"
        result[f"{title}ImmediateRange"] = f"{row['low']:.1f}--{row['high']:.1f}"
        row = pick(supported, **strict, receiver="pdcp_reordering", timer_ms=8)
        result[f"{title}NrEight"] = f"{row['supported']:.1f}"
        row = pick(satisfied, **strict, receiver="rlc_reordering", timer_ms=100, users=1)
        result[f"{title}LteAlone"] = share_text(row["satisfied"], decimals=0)
    rows = satisfied[
        (satisfied["receiver"] == "rlc_reordering")
        & (satisfied["timer_ms"] == 100)
        & (satisfied["on_time_criterion"] == 0.99)
    ]
    result["LteHighest"] = share_text(rows["satisfied"].max(), decimals=0)
    relaxed = {"service": "vr", "on_time_criterion": 0.95}
    for receiver, timer, name in (
        ("immediate", 0, "Immediate"),
        ("rlc_reordering", 100, "LteHundred"),
        ("pdcp_reordering", 100, "NrHundred"),
    ):
        row = pick(supported, **relaxed, receiver=receiver, timer_ms=timer)
        result[f"Vr{name}Relaxed"] = f"{row['supported']:.1f}"
    row = pick(outcomes, experiment="users", service="vr", users=6, receiver="immediate")
    result["VrRadioLossSix"] = share_text(row["lost_on_radio"], row["frames"])
    result["VrOutOfOrder"] = share_text(row["out_of_order_share"], decimals=1)
    return result


def radio_numbers(root: Path) -> dict[str, str]:
    # Radio link and HARQ of the cells with six virtual reality users.
    link = pick(read_analysis(root, "link_records"), experiment="users", service="vr", users=6)
    lost = link["harq_exhausted"] + link["nack_read_as_ack"] + link["missed_grant_read_as_ack"]
    return {
        "MedianSnr": f"{link['median_snr_db']:.0f}",
        "FirstBlockError": share_text(link["first_block_error"], decimals=1),
        "ResourceUseSix": share_text(link["resource_use"], decimals=0),
        "PacketLossSix": share_text(lost, link["packets"], decimals=3),
        "HarqExhaustedShare": share_text(link["harq_exhausted"], lost, decimals=0),
    }


def loss_numbers(root: Path) -> dict[str, str]:
    # Frames lost to the timer with six users.
    loss = read_analysis(root, "frame_loss_by_timer")
    outcomes = read_analysis(root, "frame_outcomes")

    def lost(service: str, receiver: str, timer: int, source: str = "") -> float:
        row = pick(loss, service=service, receiver=receiver, timer_ms=timer)
        return row[f"refused{source}"] + row[f"held{source}"]

    row = pick(loss, service="vr", receiver="rlc_reordering", timer_ms=100)
    frames = {
        service: pick(outcomes, experiment="timers", service=service, users=6, receiver="immediate")["frames"]
        for service in ("vr", "gaming")
    }
    long_timers = loss[(loss["receiver"] == "rlc_reordering") & (loss["timer_ms"] >= 10)]
    largest_gap = (long_timers["held"] - long_timers["held_same_cells"]).abs().max()
    return {
        "LossZeroVr": share_text(lost("vr", "pdcp_reordering", 0), decimals=1),
        "LossFiveVrNr": share_text(lost("vr", "pdcp_reordering", 5), decimals=3),
        "LossEightVrLte": share_text(lost("vr", "rlc_reordering", 8), decimals=3),
        "LossHundredVrLte": share_text(lost("vr", "rlc_reordering", 100)),
        "LossHundredVrLteOther": share_text(lost("vr", "rlc_reordering", 100, "_calculated")),
        "LossHundredVrNr": share_text(lost("vr", "pdcp_reordering", 100)),
        "LossHundredVrNrSame": share_text(lost("vr", "pdcp_reordering", 100, "_same_cells")),
        "LostHolesVr": f"{row['lost_holes_same_cells']:,.0f}",
        "FramesPerHole": f"{row['held'] * frames['vr'] / row['lost_holes_same_cells']:.1f}",
        "LargestGapSame": share_text(largest_gap, decimals=3),
        "CgLostFramesEight": f"{lost('gaming', 'pdcp_reordering', 8) * frames['gaming']:.0f}",
        "CgFramesSix": f"{frames['gaming']:,.0f}",
        "LargestTimer": str(hold_model.RRC_TIMERS_MS[-1]),
    }


def cause_numbers(root: Path) -> dict[str, str]:
    # Hold time by cause with a 100 ms timer.
    causes = read_analysis(root, "hold_causes")
    causes = causes[(causes["service"] == "vr") & (causes["timer_ms"] == 100)]
    outcomes = read_analysis(root, "frame_outcomes")
    result = range_text(causes.loc[causes["receiver"] == "rlc_reordering", "radio_loss"], "RadioWait", 1)
    for users, word in ((6, "Six"), (8, "Eight"), (10, "Ten")):
        row = pick(causes, users=users, receiver="pdcp_reordering")
        result[f"DropWait{word}"] = f"{row['discard']:.1f}"
    for receiver, timer, name in (
        ("immediate", 0, "Immediate"),
        ("rlc_reordering", 100, "Lte"),
        ("pdcp_reordering", 100, "Nr"),
    ):
        row = pick(outcomes, experiment="users", service="vr", users=10, receiver=receiver, timer_ms=timer)
        result[f"OnTime{name}Ten"] = share_text(row["on_time"], row["frames"], decimals=1)
    return result


def flow_numbers(root: Path) -> dict[str, str]:
    # Largest relative errors of the closed form in constant flows.
    flow = read_analysis(root, "constant_flow")
    hold_error = (flow["hold_share_calculated"] / flow["hold_share"] - 1).abs()
    late_error = (flow["late_share_calculated"] / flow["late_share"] - 1).abs()
    seconds = flow["cells"] * load_config(root)["constant_flow"]["measured_s"]
    counted = flow["exact_silences_per_second_calculated"] * seconds > ENOUGH_SILENCES
    silence_error = flow["exact_silences_per_second_calculated"] / flow["exact_silences_per_second"] - 1
    return {
        "FlowSilences": str(ENOUGH_SILENCES),
        "FlowSilenceError": share_text(silence_error[counted & (flow["timer_ms"] >= 20)].abs().max(), decimals=0),
        "FlowSilenceErrorFive": share_text(silence_error[counted & (flow["timer_ms"] == 5)].max(), decimals=0),
        "FlowHoldError": share_text(hold_error.max(), decimals=0),
        "FlowLateError": share_text(late_error[flow["timer_ms"] >= 20].max(), decimals=0),
        "FlowLateErrorTen": share_text(late_error[flow["timer_ms"] == 10].max(), decimals=0),
    }


def timer_numbers(root: Path) -> dict[str, str]:
    # Chosen timers and the other release rules.
    choices = read_analysis(root, "timer_choices")
    changed = read_analysis(root, "variation_choices").set_index("variation")
    nr_path = choices[choices["receiver"] == "pdcp_reordering"]
    six = {
        (service, path): pick(choices, service=service, users=6, receiver=path)
        for service in ("vr", "gaming")
        for path in ("rlc_reordering", "pdcp_reordering")
    }
    vr = six["vr", "pdcp_reordering"]
    rate = changed.loc["rate_45"]
    two_sends = changed.loc["transmissions_2"]
    few = read_analysis(root, "choices_from_few_cells")
    one_cell = few[few["recorded_cells"] == 1]
    one_cell_vr = pick(one_cell, service="vr", receiver="pdcp_reordering")
    every = pd.concat([choices, changed])
    rise = every["chosen_from_seen_measured"] - every["chosen_measured"]
    return {
        "OneCellHoles": f"{one_cell_vr['lost_holes_per_cell']:.0f}",
        "OneCellShortest": str(one_cell["shortest_ms"].min()),
        "OneCellLongest": str(one_cell["longest_ms"].max()),
        "OneCellLossVr": share_text(one_cell_vr["mean_loss"], decimals=3),
        "SeenSameCount": str(int((every["chosen_from_seen_ms"] == every["chosen_ms"]).sum())),
        "SeenCount": str(len(every)),
        "SeenLargestRise": share_text(rise.max(), decimals=3),
        "ChosenShortest": str(choices["chosen_ms"].min()),
        "ChosenLongest": str(choices["chosen_ms"].max()),
        "ChosenLossHighest": share_text(choices["chosen_measured"].max(), decimals=3),
        "HundredLossLowest": share_text(choices["timer_100_measured"].min()),
        "HundredLossHighest": share_text(choices["timer_100_measured"].max(), decimals=1),
        **range_text(nr_path["harq_indicator"], "HarqLoss", 2, factor=100),
        "WaitedLossHighest": share_text(nr_path["harq_indicator_after_wait_8"].max(), decimals=3),
        "RecoverySixVr": f"{vr['recovery_ms']:.1f}",
        "SlackSixVr": f"{six['vr', 'rlc_reordering']['slack_ms']:.1f}",
        "SlackSixCg": f"{six['gaming', 'rlc_reordering']['slack_ms']:.1f}",
        "ChosenLossSixVr": share_text(vr["chosen_measured"], decimals=3),
        "HundredLossSixVr": share_text(vr["timer_100_measured"]),
        "TreeLossSixVr": share_text(vr["decision_tree_8"], decimals=3),
        "TreeHundredLossSixVr": share_text(vr["decision_tree_100"]),
        "ChangedShortest": str(changed["chosen_ms"].min()),
        "ChangedLongest": str(changed["chosen_ms"].max()),
        "ChangedLossHighest": share_text(changed["chosen_measured"].drop(index="rate_45").max(), decimals=3),
        "ChangedBestCount": str(int((changed["chosen_ms"] == changed["best_ms"]).sum())),
        "ChangedCount": str(len(changed)),
        "RateLossChosen": share_text(rate["chosen_measured"]),
        "RateLossBest": share_text(rate["best_measured"]),
        "RateLossHundred": share_text(rate["timer_100_measured"], decimals=1),
        "RateLossHundredCalculated": share_text(rate["timer_100_calculated"], decimals=0),
        "TwoSendsHundredLoss": share_text(two_sends["timer_100_measured"], decimals=1),
        "TwoSendsChosenLoss": share_text(two_sends["chosen_measured"], decimals=3),
        "FewGrantsHarqLoss": share_text(changed.loc["grants_missed_0p1", "harq_indicator"]),
    }


def tree_numbers(root: Path) -> dict[str, str]:
    # Size and scores of the decision tree.
    fates = pd.read_parquet(root / STORE / "training_holes.parquet", columns=["fate"])["fate"]
    depths = pd.read_csv(root / STORE / "release_tree_depth.csv").set_index("depth")
    scores = read_analysis(root, "release_tree_scores").set_index("service")["area_under_roc"]
    thresholds = release_tree.read(root)["release_above"]
    return {
        "TreeHoles": f"{len(fates):,}",
        "TreeLostHoles": f"{(fates != 'arrived').sum():,}",
        "TreeDepth": str(depths["log_loss"].idxmin()),
        "TreeAucVr": f"{scores['vr']:.2f}",
        "TreeAucCg": f"{scores['gaming']:.2f}",
        "TreeThresholdEight": f"{thresholds['8']:.2f}",
        "TreeThresholdHundred": f"{thresholds['100']:.2f}",
    }


def lena_numbers(root: Path) -> dict[str, str]:
    # Holds in the archived 5G-LENA runs.
    silences = read_analysis(root, "lena_silences").set_index("timer_ms")
    events = read_analysis(root, "lena_timer_events")
    result = {}
    for timer, word in ((70, "Seventy"), (35, "ThirtyFive")):
        row = silences.loc[timer]
        result[f"LenaCalculated{word}"] = f"{row['silences_calculated']:.0f}"
        result[f"LenaExcess{word}"] = share_text(row["silences_calculated"] / row["silences_counted"] - 1, decimals=0)
        result[f"LenaCorrelation{word}"] = f"{row['correlation']:.2f}"
    holds = silences["holds_per_second_calculated"]
    result["LenaRatioCalculated"] = f"{holds[35] / holds[100]:.2f}"
    wide = events.pivot(index=["staggered_start", "packet_interval_ms"], columns="timer_ms")
    result |= range_text(wide["timer_expiries"][35] / wide["timer_expiries"][100], "LenaRatio", 2)
    result |= range_text(wide["expired_hold_share"][100], "LenaShareHundred", 0, factor=100)
    result |= range_text(wide["expired_hold_share"][35], "LenaShareThirtyFive", 0, factor=100)
    result |= range_text(events["received_share"], "LenaReceived", 0, factor=100)
    result["LenaSamePairs"] = str(int(events.loc[events["timer_ms"] == 35, "same_scheduling_records"].sum()))
    return result


def xr_numbers(root: Path) -> dict[str, str]:
    # Agreement of the replay with 5G-LENA and frames held per hole in its video cells.
    agreement = read_analysis(root, "lena_xr_agreement").set_index("timer_ms")
    receivers = read_analysis(root, "lena_xr_receivers")
    held = read_analysis(root, "lena_xr_held_frames").set_index(["few_losses", "timer_ms"])
    totals = receivers.groupby("receiver")[["people", "satisfied"]].sum()
    few = held.loc[(True, 100)]
    wide = receivers.pivot(index="users", columns="receiver", values="on_time")
    unordered = receivers[receivers["receiver"] == "out_of_order"]
    other = agreement[["other_packet_count", "other_completion_time"]].sum().sum()
    return {
        "XrPeople": str(totals.loc["timer_100", "people"]),
        "XrFrames": f"{agreement.loc[100, 'frames']:,}",
        "XrUnits": f"{agreement.loc[100, 'units']:,}",
        "XrLostUnits": f"{agreement.loc[100, 'lost_units']:,}",
        "XrOtherShare": f"{100 * other / agreement['frames'].sum():.2f}",
        "XrOneLessShare": f"{100 * agreement['one_packet_less'].sum() / other:.0f}",
        "XrWithoutLoss": str(receivers.loc[receivers["receiver"] == "timer_100", "without_loss"].sum()),
        "XrSatisfiedImmediate": str(totals.loc["immediate 0", "satisfied"]),
        "XrSatisfiedHundred": str(totals.loc["timer_100", "satisfied"]),
        "XrSatisfiedEight": str(totals.loc["timer_8", "satisfied"]),
        "XrSatisfiedUnordered": str(totals.loc["out_of_order", "satisfied"]),
        "XrHoles": f"{few['holes']:.0f}",
        "XrFewPeople": f"{few['people']:.0f}",
        "XrHeldCounted": f"{few['late_frames'] / few['holes']:.1f}",
        "XrHeldCalculated": f"{few['calculated_late_frames'] / few['holes']:.1f}",
        **range_text(unordered["on_time"], "XrUnordered", 0, factor=100),
        **range_text(wide["timer_8"] - wide["timer_100"], "XrGap", 0, factor=100),
    }


def size_numbers(root: Path) -> dict[str, str]:
    # Number of simulated cells.
    paths = sorted((root / STORE).glob("*_scenarios.parquet"))
    cells = pd.concat([pd.read_parquet(path) for path in paths]).groupby("experiment")["cells"].sum()
    return {"CellRuns": f"{cells.sum():,}", "TrainingCells": f"{cells['training']}"}


def numbers(root: Path) -> dict[str, str]:
    # Every number quoted in the text, as macro name and printed value.
    result: dict[str, str] = {}
    for part in (
        user_numbers,
        radio_numbers,
        loss_numbers,
        cause_numbers,
        flow_numbers,
        timer_numbers,
        tree_numbers,
        lena_numbers,
        xr_numbers,
        size_numbers,
    ):
        for name, text in part(root).items():
            if name in result or not name.isalpha():
                raise ValueError(f"Macro name {name} is repeated or not alphabetic")
            result[name] = text
    return result


def generated_texts(root: Path) -> dict[str, str]:
    # Content of every generated LaTeX file.
    # The closing rule stands in the file because it must follow the last row without a gap.
    closing = "\\bottomrule\n"
    macros = "".join(f"\\newcommand{{\\{name}}}{{{text}}}\n" for name, text in numbers(root).items())
    texts = {
        "table_supported.tex": supported_table(root) + closing,
        "table_timers.tex": timer_table(root) + closing,
        "table_lena.tex": lena_table(root) + closing,
        "table_xr.tex": xr_table(root) + closing,
        "numbers.tex": macros,
    }
    note = "% Written by scripts/06_write_tables.py from the files under results/.\n"
    return {name: note + text for name, text in texts.items()}


def write_all(root: Path) -> list[Path]:
    # Write the table bodies and the macros beside the article source, if there is one.
    folder = root / LATEX_FOLDER
    paths = []
    if not folder.is_dir():
        return paths
    for name, text in generated_texts(root).items():
        path = folder / name
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    return paths
