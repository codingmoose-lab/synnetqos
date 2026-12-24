# Second implementation of the receive paths, written from the standard texts.
#
# It works on one received unit at a time and favours short code over speed.
# Times are integer microseconds. Fates use the numbers of downlink_records.hpp.

from __future__ import annotations

ARRIVED, HARQ_EXHAUSTED, NACK_READ_AS_ACK, MISSED_GRANT_AS_ACK, DISCARDED = range(5)
GRANT, DECODED, DECODE_FAILED = range(3)


def decoded_blocks(trace):
    # Blocks that reached the user, in order of decoding time.
    order = [i for i, block in enumerate(trace["blocks"]) if block["decoded"] is not None]
    return sorted(order, key=lambda i: (trace["blocks"][i]["decoded"], i))


def rlc_reordering(trace, timer):
    # TS 36.322 clause 5.1.2.2 with one RLC unit per transport block.
    window = 512
    received = {}
    known = set()
    vr_ur = vr_ux = vr_uh = 0
    expiry = None
    out = {}
    piece = None
    last_unit = None

    def reassemble(units, now):
        nonlocal piece, last_unit
        for unit in sorted(units):
            if last_unit is None or unit != last_unit + 1:
                piece = None
            last_unit = unit
            for count, offset, size in received.pop(unit):
                if offset == 0:
                    piece = [count, 0]
                if piece is None or piece[0] != count or piece[1] != offset:
                    piece = None
                    continue
                piece[1] += size
                if piece[1] == trace["packets"][count]["bytes"]:
                    out[count] = now
                    piece = None

    def first_missing(start):
        while start in known:
            start += 1
        return start

    def on_expiry():
        nonlocal vr_ur, vr_ux, expiry
        now = expiry
        vr_ur = first_missing(vr_ux)
        reassemble([u for u in received if u < vr_ur], now)
        expiry = None
        if vr_uh > vr_ur:
            expiry = now + timer
            vr_ux = vr_uh

    for unit in decoded_blocks(trace):
        now = trace["blocks"][unit]["decoded"]
        while expiry is not None and expiry < now:
            on_expiry()
        if vr_uh - window <= unit < vr_ur or unit < vr_uh - window:
            continue
        received[unit] = trace["blocks"][unit]["segments"]
        known.add(unit)
        if unit >= vr_uh:
            vr_uh = unit + 1
            reassemble([u for u in received if u < vr_uh - window], now)
            vr_ur = max(vr_ur, vr_uh - window)
        if vr_ur in known:
            vr_ur = first_missing(vr_ur)
            reassemble([u for u in received if u < vr_ur], now)
        if expiry is not None and vr_ux <= vr_ur:
            expiry = None
        if expiry is None and vr_uh > vr_ur:
            expiry = now + timer
            vr_ux = vr_uh
    while expiry is not None:
        on_expiry()
    return out


def rlc_reassembly(trace, timer):
    # TS 38.322 clause 5.2.2.2. Returns (time, count) in the order handed to PDCP.
    window = 2048
    handed = []
    parts = {}
    done = set()
    next_reassembly = trigger = next_highest = 0
    expiry = None

    def open_from(number):
        while number in done:
            number += 1
        return number

    def hole_in(number):
        # True if a byte before the last received byte of this packet is missing.
        covered = 0
        for offset, size in sorted(parts.get(number, [])):
            if offset > covered:
                return True
            covered = max(covered, offset + size)
        return False

    def must_wait():
        return next_highest > next_reassembly + 1 or (next_highest == next_reassembly + 1 and hole_in(next_reassembly))

    def on_expiry():
        nonlocal next_reassembly, expiry, trigger
        now = expiry
        next_reassembly = open_from(trigger)
        expiry = None
        if must_wait():
            expiry = now + timer
            trigger = next_highest

    for index in decoded_blocks(trace):
        block = trace["blocks"][index]
        now = block["decoded"]
        while expiry is not None and expiry < now:
            on_expiry()
        for count, offset, size in block["segments"]:
            number = trace["packets"][count]["segment_number"]
            if number is None:
                handed.append((now, count))
                continue
            if number < next_reassembly:
                continue
            parts.setdefault(number, []).append((offset, size))
            if sum(part[1] for part in parts[number]) == trace["packets"][count]["bytes"]:
                done.add(number)
                handed.append((now, count))
                if number == next_reassembly:
                    next_reassembly = open_from(next_reassembly)
            if number >= next_highest:
                next_highest = number + 1
                if next_reassembly < next_highest - window:
                    next_reassembly = open_from(next_highest - window)
            if expiry is not None and (
                trigger <= next_reassembly or (next_highest == next_reassembly + 1 and not hole_in(next_reassembly))
            ):
                expiry = None
            if expiry is None and must_wait():
                expiry = now + timer
                trigger = next_highest
    return handed


class HarqStatus:
    # What the user knows about its HARQ processes.

    def __init__(self):
        self.current = {}

    def apply(self, event):
        _, kind, process, _, new_data = event
        number, decoded = self.current.get(process, (0, True))
        if kind == GRANT and new_data:
            number, decoded = number + 1, False
        elif kind == DECODED:
            decoded = True
        self.current[process] = (number, decoded)

    def undecoded(self):
        return {(p, n) for p, (n, decoded) in self.current.items() if not decoded}


def holes(trace, handed):
    # Runs of missing packets at the time when a later packet shows them, with what the user knows then.
    arrival = {count: time for time, count in handed}
    found = []
    highest = -1
    last_new = 0
    for now, count in handed:
        if count <= highest:
            continue
        missing = [c for c in range(highest + 1, count) if arrival.get(c) != now]
        runs = [c for c in missing if c - 1 not in missing]
        grants = [event for event in trace["events"] if event[1] == GRANT and event[0] <= now]
        open_blocks = undecoded_blocks(trace, now)
        quality = [value for time, value in trace["quality"] if time <= now]
        for first in runs:
            length = 1
            while first + length in missing:
                length += 1
            found.append(
                {
                    "detected_us": now,
                    "first_count": first,
                    "missing_packets": length,
                    "pending_processes": len(open_blocks),
                    "most_grants": max((len(times) for times in open_blocks), default=0),
                    "oldest_pending_ms": max(((now - times[0]) / 1000 for times in open_blocks), default=0.0),
                    "silence_before_ms": (now - last_new) / 1000,
                    "recent_holes": sum(1 for hole in found if hole["detected_us"] >= now - 100000),
                    "quality_offset_db": quality[-1] - sum(quality) / len(quality) if quality else 0.0,
                    "last_mcs": trace["blocks"][grants[-1][3]]["mcs"] if grants else 0,
                }
            )
        highest = count
        last_new = now
    return found


def undecoded_blocks(trace, now):
    # Grant times of the newest block of every process, for blocks that are not decoded yet.
    result = []
    for process in {event[2] for event in trace["events"]}:
        seen = [event for event in trace["events"] if event[2] == process and event[0] <= now]
        starts = [i for i, event in enumerate(seen) if event[1] == GRANT and event[4]]
        if starts and not any(event[1] == DECODED for event in seen[starts[-1] :]):
            result.append([event[0] for event in seen[starts[-1] :] if event[1] == GRANT])
    return result


def pdcp_reordering(trace, handed, timer, rule="timer", numbered_at_transmission=False, indicator_wait=0, given_up=()):
    # TS 38.323 clause 5.2.2 with optional early release.
    #
    # rule: "timer", "discard_notice", "harq_indicator", "fate_known" or "given_up". The last one stops
    # waiting as soon as every missing packet is in given_up.
    arrived = {count for _, count in handed}
    absent = set()
    for count, packet in enumerate(trace["packets"]):
        if rule == "fate_known" and count not in arrived:
            absent.add(count)
        if numbered_at_transmission and packet["fate"] == DISCARDED:
            absent.add(count)

    steps = [(time, 1, order, "packet", count) for order, (time, count) in enumerate(handed)]
    if rule == "discard_notice":
        for order, index in enumerate(decoded_blocks(trace)):
            block = trace["blocks"][index]
            if block["notice"]:
                steps.append((block["decoded"], 0, order, "notice", block["notice"]))
    if rule == "harq_indicator":
        for order, event in enumerate(trace["events"]):
            steps.append((event[0], -1, order, "harq", event))
    steps.sort(key=lambda step: step[:3])

    stored = set()
    out = {}
    rx_next = rx_deliv = rx_reord = 0
    expiry = None
    ready_at = 0
    harq = HarqStatus()
    waiting_for = set()

    def deliver_run(now):
        nonlocal rx_deliv
        while rx_deliv in stored or rx_deliv in absent:
            if rx_deliv in stored:
                stored.discard(rx_deliv)
                out[rx_deliv] = now
            rx_deliv += 1

    def start(now):
        nonlocal rx_reord, expiry, waiting_for, ready_at
        rx_reord = rx_next
        expiry = now + timer
        waiting_for = harq.undecoded()
        ready_at = now + indicator_wait

    def stop_waiting(now):
        nonlocal rx_deliv, expiry
        for count in sorted(c for c in stored if c < rx_reord):
            stored.discard(count)
            out[count] = now
        rx_deliv = rx_reord
        deliver_run(now)
        expiry = None
        if rx_deliv < rx_next:
            start(now)

    def settle(now):
        nonlocal expiry
        deliver_run(now)
        if expiry is not None and rx_deliv >= rx_reord:
            expiry = None
        if expiry is None and rx_deliv < rx_next:
            start(now)

    def may_stop(now):
        if rule == "harq_indicator":
            return now >= ready_at and not (waiting_for & harq.undecoded())
        if rule == "given_up":
            open_counts = set(range(rx_deliv, rx_reord)) - stored - absent
            return open_counts <= set(given_up)
        return False

    def stop_early(now):
        while expiry is not None and may_stop(now):
            stop_waiting(now)

    never = float("inf")
    index = 0
    while index < len(steps) or expiry is not None:
        step_time = steps[index][0] if index < len(steps) else never
        expiry_time = never if expiry is None else expiry
        waiting = rule == "harq_indicator" and expiry is not None and waiting_for is not None
        check_time = ready_at if waiting and not (waiting_for & harq.undecoded()) else never
        now = min(step_time, expiry_time, check_time)
        while index < len(steps) and steps[index][0] == now:
            _, _, _, kind, value = steps[index]
            index += 1
            if kind == "harq":
                harq.apply(value)
                _, event_kind, process, _, new_data = value
                if event_kind == GRANT and new_data and expiry is not None and now <= ready_at:
                    waiting_for.add((process, harq.current[process][0]))
            elif kind == "notice":
                absent.update(c for c in value if c >= rx_deliv and c not in stored)
                settle(now)
            elif value >= rx_deliv and value not in stored:
                stored.add(value)
                rx_next = max(rx_next, value + 1)
                settle(now)
        stop_early(now)
        if expiry is not None and expiry <= now:
            stop_waiting(now)
            stop_early(now)
    return out
