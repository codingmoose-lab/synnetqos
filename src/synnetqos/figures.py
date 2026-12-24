# Figures of the study, drawn from the tables under results/.

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from synnetqos import hold_model
from synnetqos.results_store import STORE, read_analysis

NAVY = "#16496A"
RUST = "#B34A21"
PEACH = "#FCE6CB"
RED = "#9E3324"
GREY = "#67747A"
STEEL = "#7893A9"
PALE = "#DFE4EB"
WIDTH = 7.1
SETTINGS = {
    "font.family": "DejaVu Sans",
    "font.size": 8,
    "axes.titlesize": 9,
    "axes.labelsize": 8.5,
    "axes.titlelocation": "left",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "xtick.labelsize": 8,
    "ytick.labelsize": 8,
    "legend.fontsize": 7.5,
    "legend.frameon": False,
    "pdf.fonttype": 42,
    "savefig.dpi": 600,
}


def receiver_rows(table: pd.DataFrame, receiver: str, timer: int) -> pd.DataFrame:
    # Rows of one receive path.
    return table[(table["receiver"] == receiver) & (table["timer_ms"] == timer)]


def timeline(root: Path) -> plt.Figure:
    # Deliveries around one lost transport block with a 100 ms and an 8 ms timer.
    packets = pd.read_parquet(root / STORE / "timeline_packets.parquet")
    figure, axes = plt.subplots(2, 1, figsize=(WIDTH, 3.3), sharex=True, layout="constrained")
    for axis, letter, timer in zip(axes, "AB", (100, 8), strict=True):
        chosen = receiver_rows(packets, "rlc_reordering", timer)
        frames = chosen.groupby("frame").agg(
            arrival=("arrival_ms", "first"),
            finished=("delivered_ms", "max"),
            lost=("delivered_ms", lambda x: x.isna().any()),
        )
        late = frames["lost"] | (frames["finished"] - frames["arrival"] > 10.0)
        delivered = chosen.dropna(subset=["delivered_ms"])
        delivered = delivered.assign(late=delivered["frame"].map(late))
        counts = delivered.groupby(["delivered_ms", "late"]).size().reset_index(name="packets")
        axis.axvspan(0, timer, color=PEACH, lw=0)
        axis.axvline(0, color=RED, ls="--", lw=1.4)
        for is_late, colour in ((False, NAVY), (True, RUST)):
            part = counts[counts["late"] == is_late]
            axis.vlines(part["delivered_ms"], 0, part["packets"], color=colour, lw=2)
            axis.scatter(
                part["delivered_ms"], part["packets"], color=colour, s=16, marker="s" if is_late else "o", zorder=3
            )
        later = int(late[late.index > 0].sum())
        number = {0: "no later frame", 1: "1 later frame"}.get(later, f"{later} later frames")
        axis.set_title(f"{letter}    {timer} ms timer, {number} past the 10 ms budget")
        axis.set_ylim(0, 1.18 * counts.groupby("delivered_ms")["packets"].sum().max())
        axis.set_xlim(-42, 142)
        axis.set_ylabel("Packets")
        base = axis.get_xaxis_transform()
        axis.plot(
            frames["arrival"], np.full(len(frames), 0.045), "|", color=GREY, ms=6, mew=1.2, transform=base, clip_on=True
        )
    handles = [
        Line2D([], [], color=NAVY, marker="o", ms=4, lw=2, label="Frame on time"),
        Line2D([], [], color=RUST, marker="s", ms=4, lw=2, label="Frame late or incomplete"),
        Line2D([], [], color=GREY, marker="|", ms=6, mew=1.2, lw=0, label="Frame reaches the gNB"),
        Patch(color=PEACH, label="Timer running"),
    ]
    figure.legend(handles=handles, loc="outside lower center", ncols=4)
    axes[-1].set_xlabel("Time from the detection of the hole (ms)")
    return figure


def constant_flow(root: Path) -> plt.Figure:
    # Closed form against simulated constant flows.
    table = read_analysis(root, "constant_flow")
    rates = sorted(table["losses_per_second"].unique())
    shades = plt.get_cmap("Blues")(np.linspace(0.42, 1.0, len(rates)))
    panels = (
        ("hold_share", "A    Time on hold", "Share of time (%)", 100.0),
        ("late_share", "B    Late packets", "Share of packets (%)", 100.0),
        ("exact_silences_per_second", "C    Silences of one timer", "Per second", 1.0),
    )
    figure, axes = plt.subplots(1, 3, figsize=(WIDTH, 2.9), layout="constrained")
    grid = np.geomspace(5, 200, 240)
    for axis, (name, title, label, scale) in zip(axes, panels, strict=True):
        for rate, colour in zip(rates, shades, strict=True):
            rows = table[table["losses_per_second"] == rate]
            holes = rate * (1.0 - rate * 0.001)
            curve = {
                "hold_share": hold_model.hold_share(holes, grid),
                "late_share": hold_model.late_share(holes, grid, rows["slack_ms"].mean()),
                "exact_silences_per_second": hold_model.back_to_back_per_second(holes, grid),
            }[name]
            visible = curve * scale > 1e-9
            axis.plot(grid[visible], curve[visible] * scale, color=colour, lw=1.3)
            shown = rows[rows[name] > 0]
            axis.scatter(
                shown["timer_ms"], shown[name] * scale, s=13, color=colour, edgecolor="white", linewidth=0.4, zorder=3
            )
        axis.set_xscale("log")
        axis.set_yscale("log")
        axis.set_xticks([5, 10, 20, 50, 100, 200], ["5", "10", "20", "50", "100", "200"])
        axis.minorticks_off()
        axis.set_title(title)
        axis.set_ylabel(label)
        axis.set_xlabel("Timer (ms)")
    axes[0].set_ylim(0.07, 140)
    axes[1].set_ylim(0.02, 140)
    axes[2].set_ylim(0.0003, 40)
    axes[0].set_yticks([0.1, 1, 10, 100], ["0.1", "1", "10", "100"])
    axes[1].set_yticks([0.1, 1, 10, 100], ["0.1", "1", "10", "100"])
    axes[2].set_yticks([0.001, 0.01, 0.1, 1, 10], ["0.001", "0.01", "0.1", "1", "10"])
    handles = [
        Line2D([], [], color=c, marker="o", ms=4, lw=1.3, label=f"{r:g}") for r, c in zip(rates, shades, strict=True)
    ]
    figure.legend(
        handles=handles, title="Lost packets per second", title_fontsize=7.5, loc="outside lower center", ncols=8
    )
    return figure


SERVICES = (("vr", "Virtual reality", 10), ("gaming", "Cloud gaming", 15))


def timer_sweep(root: Path) -> plt.Figure:
    # Frames refused or held for every timer, simulated and calculated.
    table = read_analysis(root, "frame_loss_by_timer")
    choices = read_analysis(root, "timer_choices")
    figure, axes = plt.subplots(1, 2, figsize=(WIDTH, 3.0), sharey=True, layout="constrained")
    floor = 0.0001
    for axis, letter, (service, label, budget) in zip(axes, "AB", SERVICES, strict=True):
        timers = sorted(table["timer_ms"].unique())
        place = {timer: index for index, timer in enumerate(timers)}
        inputs = choices[(choices["service"] == service) & (choices["users"] == 6)].set_index("receiver")
        for name, text, side in (("recovery_ms", "recovery ", "right"), ("slack_ms", " slack", "left")):
            limit = np.interp(inputs.loc["rlc_reordering", name], timers, range(len(timers)))
            axis.axvline(limit, color=GREY, ls=":", lw=1.2)
            axis.text(limit, 18, text, ha=side, va="center", fontsize=7.5, color=GREY)
        for receiver, colour, marker, shift, style in (
            ("pdcp_reordering", NAVY, "o", -0.12, "-"),
            ("rlc_reordering", RUST, "s", 0.12, "--"),
        ):
            rows = table[(table["service"] == service) & (table["receiver"] == receiver)].sort_values("timer_ms")
            x = rows["timer_ms"].map(place).to_numpy(dtype=float)
            calculated = 100 * (rows["refused_calculated"] + rows["held_calculated"]).to_numpy()
            simulated = 100 * (rows["refused"] + rows["held"]).to_numpy()
            low = 100 * (rows["refused_low"] + rows["held_low"]).to_numpy()
            high = 100 * (rows["refused_high"] + rows["held_high"]).to_numpy()
            axis.fill_between(x, np.maximum(low, floor), np.maximum(high, floor), color=colour, alpha=0.13, lw=0)
            axis.plot(x, np.maximum(calculated, floor), color=colour, lw=1.5, ls=style)
            above = simulated > 0
            axis.scatter(x[above] + shift, simulated[above], s=15, color=colour, marker=marker, zorder=3)
            axis.scatter(
                x[~above] + shift,
                np.full((~above).sum(), floor),
                s=15,
                facecolor="white",
                edgecolor=colour,
                marker=marker,
                zorder=3,
            )
        axis.set_yscale("log")
        axis.set_ylim(floor * 0.6, 30)
        axis.set_yticks([floor, 0.001, 0.01, 0.1, 1, 10], ["0", "0.001", "0.01", "0.1", "1", "10"])
        axis.minorticks_off()
        shown = [0, 2, 5, 8, 10, 20, 40, 60, 100, 140, 200]
        axis.set_xticks([place[t] for t in shown], [str(t) for t in shown])
        axis.set_xlim(-0.6, len(timers) - 0.4)
        axis.set_xlabel("Reordering timer (ms)")
        axis.set_title(f"{letter}    {label}, {budget} ms budget")
    axes[0].set_ylabel("Frames lost to the timer (%)")
    none_lost = bool(((table["refused"] + table["held"]) == 0).any())
    handles = [
        Line2D([], [], color=NAVY, lw=1.5, marker="o", ms=4, label="NR path"),
        Line2D([], [], color=RUST, lw=1.5, ls="--", marker="s", ms=4, label="LTE-type path"),
        Line2D([], [], color=GREY, lw=1.5, label="Closed form (line)"),
        Line2D([], [], color=GREY, lw=0, marker="o", ms=4, label="Simulation (marker)"),
    ]
    if none_lost:
        handles.append(Line2D([], [], color=GREY, lw=0, marker="o", ms=4, mfc="white", label="No frame lost"))
    figure.legend(handles=handles, loc="outside lower center", ncols=len(handles), columnspacing=1.4, handletextpad=0.5)
    return figure


def satisfied_users(root: Path) -> plt.Figure:
    # Share of users with 99% of their frames on time against the load.
    table = read_analysis(root, "satisfied_users")
    table = table[table["on_time_criterion"] == 0.99]
    lines = (
        ("immediate", 0, "Immediate delivery", NAVY, "-", "o", 2.0),
        ("pdcp_reordering", 8, "NR path, 8 ms", STEEL, "--", "D", 1.4),
        ("rlc_reordering", 100, "LTE-type path, 100 ms", RUST, "-", "s", 1.6),
        ("pdcp_reordering", 100, "NR path, 100 ms", RED, ":", "^", 1.6),
        ("harq_indicator", 100, "HARQ indicator", GREY, "-.", "v", 1.4),
    )
    figure, axes = plt.subplots(1, 2, figsize=(WIDTH, 3.1), sharey=True, layout="constrained")
    for axis, letter, (service, label, budget) in zip(axes, "AB", SERVICES, strict=True):
        for receiver, timer, text, colour, style, marker, weight in lines:
            rows = receiver_rows(table[table["service"] == service], receiver, timer).sort_values("users")
            if receiver in ("immediate", "rlc_reordering"):
                axis.fill_between(rows["users"], 100 * rows["low"], 100 * rows["high"], color=colour, alpha=0.13, lw=0)
            axis.plot(
                rows["users"],
                100 * rows["satisfied"],
                color=colour,
                ls=style,
                marker=marker,
                ms=3.8,
                lw=weight,
                label=text,
            )
        axis.axhline(90, color=GREY, ls=":", lw=1.1)
        axis.set_xticks(range(1, 13))
        axis.set_xlim(0.6, 12.4)
        axis.set_ylim(0, 104)
        axis.set_xlabel("Users per cell")
        axis.set_title(f"{letter}    {label}, {budget} ms budget")
    axes[0].set_ylabel("Satisfied users (%)")
    handles, labels = axes[0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="outside lower center", ncols=5, columnspacing=1.2, handletextpad=0.5)
    return figure


def hold_causes(root: Path) -> plt.Figure:
    # Hold time with a 100 ms timer by the cause of the hole.
    table = read_analysis(root, "hold_causes")
    table = table[(table["service"] == "vr") & (table["timer_ms"] == 100)]
    loads = [2, 4, 6, 8, 10]
    figure, axes = plt.subplots(1, 2, figsize=(WIDTH, 2.85), sharey=True, layout="constrained")
    for axis, letter, (receiver, label) in zip(
        axes, "AB", (("rlc_reordering", "LTE-type path"), ("pdcp_reordering", "NR path")), strict=True
    ):
        rows = table[table["receiver"] == receiver].set_index("users").loc[loads]
        for name, text, colour, offset in (
            ("radio_loss", "Block lost over the air", NAVY, -0.19),
            ("discard", "Packet dropped by the gNB", RUST, 0.19),
        ):
            bars = axis.bar(
                np.arange(len(loads)) + offset,
                rows[name],
                0.36,
                color=colour,
                label=text,
            )
            axis.bar_label(
                bars, labels=[f"{value:.1f}" if value >= 0.05 else "0" for value in rows[name]], fontsize=7, padding=2
            )
        axis.set_xticks(range(len(loads)), [str(load) for load in loads])
        axis.set_xlabel("Users per cell")
        axis.set_title(f"{letter}    {label}")
        axis.set_ylim(0, 135)
    axes[0].set_ylabel("Time on hold (ms per second)")
    axes[0].legend(loc="upper left")
    return figure


def lena_silences(root: Path) -> plt.Figure:
    # Delivery intervals of the archived 5G-LENA runs for three timers.
    counts = pd.read_csv(root / "results/ns3_lena/delivery_interval_counts.csv")
    counts = counts.groupby(["timer_ms", "interval_ms"], as_index=False)["times"].sum()
    summary = read_analysis(root, "lena_silences").set_index("timer_ms")
    figure, axes = plt.subplots(3, 1, figsize=(WIDTH, 3.6), sharex=True, sharey=True, layout="constrained")
    for axis, letter, timer in zip(axes, "ABC", (100, 70, 35), strict=True):
        rows = counts[(counts["timer_ms"] == timer) & counts["interval_ms"].between(20, 125)]
        at_timer = rows["interval_ms"] == timer
        axis.bar(rows["interval_ms"], rows["times"], width=0.95, color=np.where(at_timer, RUST, NAVY))
        counted = int(summary.loc[timer, "silences_counted"])
        calculated = summary.loc[timer, "silences_calculated"]
        text = f"{counted} last exactly {timer} ms" + ("" if timer == 100 else f"\n{calculated:.0f} calculated")
        side = 1 if timer < 100 else -1
        axis.annotate(
            text,
            (timer, counted),
            xytext=(8 * side, -4),
            textcoords="offset points",
            ha="left" if side > 0 else "right",
            va="top",
            fontsize=7.5,
            color=RUST,
        )
        axis.set_title(f"{letter}    {timer} ms timer")
        axis.set_xlim(19, 126)
        axis.set_ylim(0, 1.08 * counts.loc[counts["interval_ms"].between(20, 125), "times"].max())
    axes[1].set_ylabel("Intervals")
    axes[-1].set_xticks([20, 35, 50, 70, 85, 100, 120])
    axes[-1].set_xlabel("Time between two deliveries to the same receiver (ms)")
    return figure


def draw_all(root: Path) -> dict[str, plt.Figure]:
    # Draw every figure with data under its file name. Figure 2 is a drawing without data.
    with plt.rc_context(plt.rcParamsDefault | SETTINGS):
        return {
            "Figure_1": timeline(root),
            "Figure_3": constant_flow(root),
            "Figure_4": timer_sweep(root),
            "Figure_5": satisfied_users(root),
            "Figure_6": hold_causes(root),
            "Figure_7": lena_silences(root),
        }


def save_all(root: Path, folder: Path) -> list[Path]:
    # Write every figure as PDF for print and as PNG for the screen.
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, figure in draw_all(root).items():
        with plt.rc_context(plt.rcParamsDefault | SETTINGS):
            figure.savefig(folder / f"{name}.pdf", metadata={"CreationDate": None})
            figure.savefig(folder / f"{name}.png")
        plt.close(figure)
        paths += [folder / f"{name}.pdf", folder / f"{name}.png"]
    return paths
