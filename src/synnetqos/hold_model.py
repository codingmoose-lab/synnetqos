# Closed-form effect of a reordering timer on delivery.
#
# A hole is a run of missing sequence numbers. A permanent hole is never filled, so everything
# behind it waits until the timer expires. A recoverable hole is filled by a HARQ retransmission,
# unless the timer expires first and the late packets are refused.
#
# Rates are per second and all times are in milliseconds.

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

# t-Reordering values of TS 38.331 up to 200 ms.
RRC_TIMERS_MS = (0, 1, 2, 4, 5, 8, 10, 15, 20, 30, 40, 50, 60, 80, 100, 120, 140, 160, 180, 200)


def holds_per_second(rate, timer):
    # Timer runs that end by expiry, for permanent holes that form a Poisson process.
    #
    # A hole detected during a hold starts the next hold at the expiry, so holds come in rows whose
    # length is geometric with success probability exp(-rate * timer).
    rate = np.asarray(rate, dtype=float)
    timer_s = np.asarray(timer, dtype=float) / 1000.0
    return rate / (np.exp(-rate * timer_s) + rate * timer_s)


def hold_share(rate, timer):
    # Share of time during which delivery is stopped by permanent holes.
    return holds_per_second(rate, timer) * np.asarray(timer, dtype=float) / 1000.0


def back_to_back_per_second(rate, timer):
    # Holds that start at the expiry of another one. Nothing is delivered in between, so each
    # leaves a delivery silence that is exactly as long as the timer.
    chained = -np.expm1(-np.asarray(rate, dtype=float) * np.asarray(timer, dtype=float) / 1000.0)
    return holds_per_second(rate, timer) * chained


def late_share(rate, timer, slack):
    # Share of packets of a steady flow that miss their deadline because of a hold.
    #
    # slack is the delay budget left when a packet has been decoded. A packet that arrives with
    # r left on the timer waits r if no further hole has been detected since the timer started, and
    # r + timer otherwise. No packet waits longer than two timers.
    rate, timer, slack = np.broadcast_arrays(*(np.asarray(x, dtype=float) for x in (rate, timer, slack)))
    per_ms = rate / 1000.0
    released_late = np.clip(timer - slack, 0.0, None)
    low = np.clip(slack - timer, 0.0, None)
    high = np.minimum(slack, timer)
    chained = np.where(
        high > low,
        (high - low) - (np.exp(-per_ms * (timer - high)) - np.exp(-per_ms * (timer - low))) / per_ms,
        0.0,
    )
    return hold_share(rate, timer) * (released_late + chained) / timer


def frames_held_per_hole(timer, slack: Sequence[float], frame_interval: float):
    # Mean number of video frames that one permanent hole makes late.
    #
    # slack holds, for each observed hole, the time from its detection to the deadline of the first
    # frame that it can still delay. Later deadlines follow at the frame interval.
    ordered = np.sort(np.asarray(slack, dtype=float))
    if ordered.size == 0:
        return np.zeros_like(np.asarray(timer, dtype=float))
    timers = np.atleast_1d(np.asarray(timer, dtype=float))
    held = np.zeros_like(timers)
    remaining = timers.copy()
    while np.any(remaining > ordered[0]):
        held += np.searchsorted(ordered, remaining, side="left") / ordered.size
        remaining = remaining - frame_interval
    return held if np.ndim(timer) else float(held[0])


def share_refused(timer, recovery: Sequence[float]):
    # Share of recoverable holes that are filled only after the timer has expired.
    ordered = np.sort(np.asarray(recovery, dtype=float))
    if ordered.size == 0:
        return np.zeros_like(np.asarray(timer, dtype=float))
    return 1.0 - np.searchsorted(ordered, np.asarray(timer, dtype=float), side="right") / ordered.size


def frame_loss(timer, *, frames: int, slack, recovery, frame_interval: float):
    # Frames that a timer adds to the loss under immediate delivery, as a share of all frames.
    #
    # Returns the share refused after an early expiry and the share held past the deadline.
    refused = share_refused(timer, recovery) * len(recovery) / frames
    held = np.asarray(frames_held_per_hole(timer, slack, frame_interval)) * len(slack) / frames
    return refused, held


def choose_timer(*, frames: int, slack, recovery, frame_interval: float, timers=RRC_TIMERS_MS) -> int:
    # Configurable timer with the smallest added frame loss. Ties go to the shorter timer.
    refused, held = frame_loss(
        np.asarray(timers, dtype=float), frames=frames, slack=slack, recovery=recovery, frame_interval=frame_interval
    )
    return int(timers[int(np.argmin(np.round(refused + held, 12)))])
