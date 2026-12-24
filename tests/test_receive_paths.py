# Receive paths against worked examples and against a second implementation.

from __future__ import annotations

import pytest
import reference_receivers as reference
from reference_receivers import ARRIVED, DECODED, DISCARDED, GRANT, HARQ_EXHAUSTED
from trace_tools import finish_trace, random_trace, replay

MS = 1000


def simple_trace(times_ms: list[float | None], notices: dict[int, list[int]] | None = None) -> dict:
    # One packet per block. None marks a packet that never arrives.
    trace: dict = {"packets": [], "blocks": [], "events": []}
    for index, time in enumerate(times_ms):
        decoded = None if time is None else int(time * MS)
        trace["packets"].append({"bytes": 100, "fate": None, "segment_number": None})
        trace["blocks"].append(
            {
                "decoded": decoded,
                "fate": HARQ_EXHAUSTED if decoded is None else ARRIVED,
                "segments": [(index, 0, 100)],
                "notice": (notices or {}).get(index, []),
            }
        )
    finish_trace(trace)
    return trace


@pytest.mark.parametrize("receiver", ["rlc_reordering 100", "pdcp_reordering 100"])
def test_lost_unit_holds_later_packets_for_the_timer(replay_program, tmp_path, receiver):
    trace = simple_trace([1, None, 3, 4, 50, 102.5, 103.5])
    result = replay(replay_program, trace, tmp_path / "trace.txt", [receiver])[receiver]
    # The hole is seen at 3 ms, so the timer runs until 103 ms.
    assert result["delivered"] == {0: 1 * MS, 2: 103 * MS, 3: 103 * MS, 4: 103 * MS, 5: 103 * MS, 6: 103500}
    assert result["holds"] == 1
    assert result["expiries"] == 1
    assert result["held"] == (0, 100 * MS, 0)


@pytest.mark.parametrize("receiver", ["rlc_reordering 10", "pdcp_reordering 10"])
def test_recovered_unit_ends_the_hold(replay_program, tmp_path, receiver):
    trace = simple_trace([1, 6, 3, 4])
    result = replay(replay_program, trace, tmp_path / "trace.txt", [receiver])[receiver]
    assert result["delivered"] == {0: 1 * MS, 1: 6 * MS, 2: 6 * MS, 3: 6 * MS}
    assert result["expiries"] == 0
    assert result["held"] == (3 * MS, 0, 0)


@pytest.mark.parametrize("receiver", ["rlc_reordering 2", "pdcp_reordering 2"])
def test_early_expiry_gives_up_a_recoverable_packet(replay_program, tmp_path, receiver):
    trace = simple_trace([1, 6, 3, 4])
    result = replay(replay_program, trace, tmp_path / "trace.txt", [receiver])[receiver]
    assert result["delivered"] == {0: 1 * MS, 2: 5 * MS, 3: 5 * MS}


def test_arrival_at_the_expiry_time_is_accepted(replay_program, tmp_path):
    trace = simple_trace([1, 13, 3])
    result = replay(replay_program, trace, tmp_path / "trace.txt", ["pdcp_reordering 10"])
    assert result["pdcp_reordering 10"]["delivered"] == {0: 1 * MS, 1: 13 * MS, 2: 13 * MS}


def test_second_hole_starts_a_second_hold(replay_program, tmp_path):
    trace = simple_trace([1, None, 3, 50, None, 60])
    result = replay(replay_program, trace, tmp_path / "trace.txt", ["pdcp_reordering 100"])
    # Packet 5 stays behind the hole found at 60 ms, whose hold starts when the first one ends.
    assert result["pdcp_reordering 100"]["delivered"] == {0: 1 * MS, 2: 103 * MS, 3: 103 * MS, 5: 203 * MS}
    assert result["pdcp_reordering 100"]["expiries"] == 2


def test_immediate_delivery_ignores_holes(replay_program, tmp_path):
    trace = simple_trace([1, 6, 3, None, 7])
    result = replay(replay_program, trace, tmp_path / "trace.txt", ["immediate 0", "fate_known 100"])
    assert result["immediate 0"]["delivered"] == {0: 1 * MS, 1: 6 * MS, 2: 3 * MS, 4: 7 * MS}
    assert result["fate_known 100"]["delivered"] == {0: 1 * MS, 1: 6 * MS, 2: 6 * MS, 4: 7 * MS}


def discarded_packet_trace() -> dict:
    # Packet 1 is dropped in the queue, so no block ever carries it.
    trace = {
        "packets": [{"bytes": 100, "fate": None, "segment_number": None} for _ in range(4)],
        "blocks": [
            {"decoded": time * MS, "fate": ARRIVED, "segments": [(count, 0, 100)], "notice": notice}
            for time, count, notice in ((1, 0, []), (3, 2, [1]), (4, 3, []))
        ],
        "events": [],
    }
    trace["packets"][1]["fate"] = DISCARDED
    finish_trace(trace)
    return trace


def test_a_discard_delays_pdcp_but_not_rlc_reordering(replay_program, tmp_path):
    names = [
        "rlc_reordering 100",
        "pdcp_reordering 100",
        "pdcp_reordering 100 numbered_at_transmission",
        "discard_notice 100",
    ]
    result = replay(replay_program, discarded_packet_trace(), tmp_path / "trace.txt", names)
    at_once = {0: 1 * MS, 2: 3 * MS, 3: 4 * MS}
    assert result["rlc_reordering 100"]["delivered"] == at_once
    assert result["pdcp_reordering 100"]["delivered"] == {0: 1 * MS, 2: 103 * MS, 3: 103 * MS}
    assert result["pdcp_reordering 100"]["held"] == (0, 0, 100 * MS)
    assert result["pdcp_reordering 100 numbered_at_transmission"]["delivered"] == at_once
    assert result["discard_notice 100"]["delivered"] == at_once


def missed_grant_trace() -> dict:
    # The user misses the first grant of block 1 and receives its retransmission.
    trace = simple_trace([1, 6, 3, 4])
    trace["events"] = [
        (100, GRANT, 0, 0, True),
        (1 * MS, DECODED, 0, 0, False),
        (2100, GRANT, 2, 2, True),
        (3 * MS, DECODED, 2, 2, False),
        (3100, GRANT, 3, 3, True),
        (4 * MS, DECODED, 3, 3, False),
        (5100, GRANT, 1, 1, True),
        (6 * MS, DECODED, 1, 1, False),
    ]
    return trace


def test_harq_indicator_gives_up_packets_after_a_missed_grant(replay_program, tmp_path):
    names = ["harq_indicator 100", "harq_indicator 100 wait=3.5"]
    result = replay(replay_program, missed_grant_trace(), tmp_path / "trace.txt", names)
    # No process looks unfinished at 3 ms, so the plain indicator stops waiting at once.
    assert result["harq_indicator 100"]["delivered"] == {0: 1 * MS, 2: 3 * MS, 3: 4 * MS}
    assert result["harq_indicator 100 wait=3.5"]["delivered"] == {0: 1 * MS, 1: 6 * MS, 2: 6 * MS, 3: 6 * MS}


def test_rlc_reassembly_drops_incomplete_packets_without_delaying_others(replay_program, tmp_path):
    trace = {
        "packets": [
            {"bytes": 100, "fate": None, "segment_number": None},
            {"bytes": 200, "fate": None, "segment_number": 0},
            {"bytes": 100, "fate": None, "segment_number": None},
        ],
        "blocks": [
            {"decoded": 1 * MS, "fate": ARRIVED, "segments": [(0, 0, 100), (1, 0, 80)], "notice": []},
            {"decoded": None, "fate": HARQ_EXHAUSTED, "segments": [(1, 80, 120), (2, 0, 60)], "notice": []},
            {"decoded": 2 * MS, "fate": ARRIVED, "segments": [(2, 60, 40)], "notice": []},
        ],
        "events": [],
    }
    trace["packets"][2]["segment_number"] = 1
    finish_trace(trace)
    result = replay(replay_program, trace, tmp_path / "trace.txt", ["immediate 0", "rlc_reordering 10"])
    assert result["immediate 0"]["delivered"] == {0: 1 * MS}
    assert result["rlc_reordering 10"]["delivered"] == {0: 1 * MS}


RECEIVERS = {
    "rlc_reordering 4": lambda t, handed: reference.rlc_reordering(t, 4 * MS),
    "rlc_reordering 100": lambda t, handed: reference.rlc_reordering(t, 100 * MS),
    "immediate 0": lambda t, handed: {count: time for time, count in handed},
    "pdcp_reordering 0": lambda t, handed: reference.pdcp_reordering(t, handed, 0),
    "pdcp_reordering 5": lambda t, handed: reference.pdcp_reordering(t, handed, 5 * MS),
    "pdcp_reordering 100": lambda t, handed: reference.pdcp_reordering(t, handed, 100 * MS),
    "pdcp_reordering 10 numbered_at_transmission": lambda t, handed: reference.pdcp_reordering(
        t, handed, 10 * MS, numbered_at_transmission=True
    ),
    "discard_notice 10": lambda t, handed: reference.pdcp_reordering(t, handed, 10 * MS, "discard_notice"),
    "harq_indicator 100": lambda t, handed: reference.pdcp_reordering(t, handed, 100 * MS, "harq_indicator"),
    "harq_indicator 10 wait=3.5": lambda t, handed: reference.pdcp_reordering(
        t, handed, 10 * MS, "harq_indicator", indicator_wait=3500
    ),
    "fate_known 100": lambda t, handed: reference.pdcp_reordering(t, handed, 100 * MS, "fate_known"),
}


@pytest.mark.parametrize("seed", range(60))
def test_both_implementations_agree_on_random_traces(replay_program, tmp_path, seed):
    trace = random_trace(seed)
    result = replay(replay_program, trace, tmp_path / "trace.txt", list(RECEIVERS))
    handed = reference.rlc_reassembly(trace, 40 * MS)
    for name, run in RECEIVERS.items():
        assert result[name]["delivered"] == run(trace, handed), name


@pytest.mark.parametrize("seed", range(20))
def test_in_order_receivers_keep_the_order(replay_program, tmp_path, seed):
    names = [name for name in RECEIVERS if not name.startswith("immediate")]
    result = replay(replay_program, random_trace(seed), tmp_path / "trace.txt", names)
    for name in names:
        times = [time for _, time in sorted(result[name]["delivered"].items())]
        assert times == sorted(times), name
