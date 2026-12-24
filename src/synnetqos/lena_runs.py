# Expired holds in archived 5G-LENA runs, compared with the closed form.
#
# Two series of ns-3.48 / 5G-LENA v5.1 runs differ only in the NrRlcUm reordering timer. The first
# (runs 33 to 48) holds delivery intervals per receiver for timers of 100, 70 and 35 ms. The second
# (runs 49 to 64) holds the starts, cancels and expiries of the timer itself for 100 and 35 ms.

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from synnetqos import hold_model

FOLDER = Path("results/ns3_lena")
INTERVAL_WINDOW_S = 2.6  # delivery intervals were counted from 1.2 to 3.8 s
TRAFFIC_TIME_S = 4.6  # packets were sent from 0.4 to 5.0 s
USERS_PER_CASE = 4
HIGHEST_RATE = 5000.0


def rate_from_silences(silences: float, timer: float, seconds: float) -> float:
    # Rate of permanent holes that gives the counted number of timer-length silences.
    if silences == 0:
        return 0.0

    def excess(rate: float) -> float:
        return float(hold_model.back_to_back_per_second(rate, timer)) * seconds - silences

    return brentq(excess, 1e-6, HIGHEST_RATE) if excess(HIGHEST_RATE) > 0 else HIGHEST_RATE


def silence_prediction(root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    # Predict the 70 and 35 ms runs of every receiver from its 100 ms run.
    table = pd.read_csv(root / FOLDER / "silences_by_receiver.csv")
    keys = ["run", "speed_mps", "user_address"]
    wide = table.pivot(index=keys, columns="timer_ms", values="intervals_equal_to_timer").reset_index()
    rates = np.array([rate_from_silences(count, 100, INTERVAL_WINDOW_S) for count in wide[100]])
    receivers = wide[keys].assign(holes_per_second=rates)
    rows = []
    for timer in (100, 70, 35):
        counted = wide[timer].to_numpy(dtype=float)
        calculated = hold_model.back_to_back_per_second(rates, timer) * INTERVAL_WINDOW_S
        receivers[f"counted_{timer}"] = counted
        receivers[f"calculated_{timer}"] = calculated
        rows.append(
            {
                "timer_ms": timer,
                "receivers": len(wide),
                "silences_counted": int(counted.sum()),
                "silences_calculated": float(calculated.sum()),
                "correlation": float(np.corrcoef(counted, calculated)[0, 1]),
                "holds_per_second_calculated": float(np.mean(hold_model.holds_per_second(rates, timer))),
                "hold_share_calculated": float(np.mean(hold_model.hold_share(rates, timer))),
            }
        )
    return pd.DataFrame(rows), receivers


def timer_events(root: Path) -> pd.DataFrame:
    # Timer starts, cancels and expiries with the share of time spent in holds that expired.
    cases = pd.read_csv(root / FOLDER / "timer_events_by_case.csv")
    keys = ["staggered_start", "packet_interval_ms", "timer_ms"]
    totals = (
        cases.groupby(keys)
        .agg(
            cases=("run", "size"),
            timer_starts=("timer_starts", "sum"),
            timer_cancels=("timer_cancels", "sum"),
            timer_expiries=("timer_expiries", "sum"),
            packets_sent=("packets_sent", "sum"),
            packets_received=("packets_received", "sum"),
            same_scheduling_records=("same_scheduling_records", "sum"),
        )
        .reset_index()
    )
    seconds = totals["cases"] * USERS_PER_CASE * TRAFFIC_TIME_S
    totals["expiries_per_second"] = totals["timer_expiries"] / seconds
    totals["expired_hold_share"] = totals["expiries_per_second"] * totals["timer_ms"] / 1000.0
    totals["received_share"] = totals["packets_received"] / totals["packets_sent"]
    return totals


def comparison_tables(root: Path) -> dict[str, pd.DataFrame]:
    # Every table under results/analysis/ that comes from the 5G-LENA runs.
    silences, receivers = silence_prediction(root)
    return {
        "lena_silences": silences,
        "lena_silences_by_receiver": receivers,
        "lena_timer_events": timer_events(root),
    }
