# Closed-form expressions against direct counting.

from __future__ import annotations

import numpy as np
import pytest

from synnetqos import hold_model as model


def simulate_holds(rate: float, timer: float, seconds: float, seed: int) -> tuple[float, float]:
    # Replay permanent holes that arrive at random and return hold share and holds per second.
    rng = np.random.default_rng(seed)
    detections = np.cumsum(rng.exponential(1000.0 / rate, int(2 * rate * seconds) + 50))
    end = seconds * 1000.0
    detections = detections[detections < end]
    held = 0.0
    holds = 0
    index = 0
    while index < len(detections):
        start = detections[index]
        while True:
            holds += 1
            held += timer
            expiry = start + timer
            # Holes detected during the hold start the next one at the expiry.
            later = np.searchsorted(detections, expiry, side="right")
            index += 1
            if later <= index:
                break
            index = later - 1
            start = expiry
    return held / end, holds / seconds


@pytest.mark.parametrize(("rate", "timer"), [(0.5, 100.0), (5.0, 100.0), (5.0, 20.0), (20.0, 50.0)])
def test_hold_share_and_count_match_direct_simulation(rate, timer):
    share, count = simulate_holds(rate, timer, 20000.0, seed=3)
    assert model.hold_share(rate, timer) == pytest.approx(share, rel=0.03)
    assert model.holds_per_second(rate, timer) == pytest.approx(count, rel=0.03)


def test_rare_holes_give_one_hold_each():
    assert model.holds_per_second(0.01, 10.0) == pytest.approx(0.01, rel=1e-3)
    assert model.hold_share(0.01, 100.0) == pytest.approx(0.001, rel=2e-3)


def waiting_times(rate: float, timer: float, packets: int, seed: int) -> np.ndarray:
    # Waiting time of packets that arrive every millisecond while holes appear at random.
    rng = np.random.default_rng(seed)
    holes = np.cumsum(rng.exponential(1000.0 / rate, int(2 * rate * packets / 1000) + 50))
    waits = np.zeros(packets)
    expiry = -1.0
    seen_before_start = 0
    for packet in range(packets):
        now = float(packet)
        while expiry >= 0 and expiry <= now:
            # Holes detected while the timer ran keep the receiver waiting for another timer.
            covered = np.searchsorted(holes, expiry, side="right")
            if covered > seen_before_start:
                seen_before_start = covered
                expiry += timer
            else:
                expiry = -1.0
        detected = np.searchsorted(holes, now, side="right")
        if expiry < 0 and detected > seen_before_start:
            expiry = holes[seen_before_start] + timer
            seen_before_start += 1
            if expiry <= now:
                expiry = -1.0
                continue
        if expiry >= 0:
            waits[packet] = expiry - now + (timer if detected > seen_before_start else 0.0)
    return waits


@pytest.mark.parametrize(("rate", "timer"), [(5.0, 100.0), (20.0, 50.0), (40.0, 8.0)])
def test_late_share_matches_packet_by_packet_counting(rate, timer):
    waits = waiting_times(rate, timer, 400000, seed=11)
    for slack in (2.5, 9.5, 30.5):
        counted = float(np.mean(waits > slack))
        assert model.late_share(rate, timer, slack) == pytest.approx(counted, rel=0.06, abs=3e-3)


def test_no_packet_waits_longer_than_two_timers():
    assert model.late_share(5.0, 8.0, 16.5) == 0.0
    assert 0.0 < model.late_share(5.0, 8.0, 9.0) < 1e-3
    assert 0.0 < model.late_share(5.0, 20.0, 9.0) < model.hold_share(5.0, 20.0)


def test_late_share_for_rare_holes_is_rate_times_excess():
    assert model.late_share(0.01, 100.0, 9.0) == pytest.approx(0.01 * 0.091, rel=2e-3)


def test_frames_held_per_hole_counts_deadlines_inside_the_hold():
    # Deadlines 8, 24.7, 41.3, ... ms after the hole is seen.
    held = model.frames_held_per_hole(np.array([5, 8, 10, 30, 100]), [8.0], 1000 / 60)
    assert held.tolist() == [0, 0, 1, 2, 6]
    assert model.frames_held_per_hole(100, [8.0, 20.0], 1000 / 60) == pytest.approx(5.5)


def test_share_refused_counts_recoveries_after_the_expiry():
    recovery = [1.0, 2.0, 2.0, 5.0]
    assert model.share_refused(np.array([0, 1, 2, 5, 8]), recovery).tolist() == [1.0, 0.75, 0.25, 0.0, 0.0]


def test_choose_timer_lies_between_recovery_and_slack():
    chosen = model.choose_timer(frames=10000, slack=[8.5, 24.0], recovery=[2.0, 5.5, 7.0], frame_interval=1000 / 60)
    assert chosen == 8


def test_choose_timer_prefers_the_shorter_of_equal_timers():
    assert model.choose_timer(frames=100, slack=[], recovery=[2.0], frame_interval=16.7) == 2


def test_timer_list_matches_the_rrc_enumeration():
    assert model.RRC_TIMERS_MS[:11] == (0, 1, 2, 4, 5, 8, 10, 15, 20, 30, 40)
    assert list(model.RRC_TIMERS_MS) == sorted(model.RRC_TIMERS_MS)
