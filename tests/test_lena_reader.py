# Reader of the 5G-LENA runs on small traces with known holds.

from __future__ import annotations

import importlib.util
from zipfile import ZipFile

import pytest

MS = 1_000_000
ADDRESSES = [f"7.0.0.{number}" for number in range(2, 6)]
HEADER = (
    "event_type,event_time_ns,source_ipv4,source_port,destination_ipv4,destination_port,"
    "sequence_number,packet_size_bytes,header_send_time_ns"
)


@pytest.fixture(scope="module")
def reader(root):
    path = root / "simulators/ns3_lena/read_runs.py"
    module = importlib.util.module_from_spec(importlib.util.spec_from_file_location("read_runs", path))
    module.__spec__.loader.exec_module(module)
    return module


def packet_events(timer: int, holds_ms: dict[str, list[int]], interval: int = 2) -> str:
    # Every packet arrives 5 ms after it was sent, or at the end of the hold that it falls into.
    lines = [HEADER]
    for port, address in enumerate(ADDRESSES):
        for number, sent in enumerate(range(400, 5000, interval)):
            lines.append(f"TX,{sent * MS},1.0.0.2,9,{address},{port},{number},1000,{sent * MS}")
            arrival = sent + 5
            for start in holds_ms.get(address, []):
                if start < arrival < start + timer:
                    arrival = start + timer
            lines.append(f"RX,{arrival * MS},1.0.0.2,9,{address},{port},{number},1000,{sent * MS}")
    return "\n".join(lines) + "\n"


def write(folder, files: dict[str, str]) -> None:
    folder.mkdir(parents=True)
    for name, text in files.items():
        (folder / name).write_text(text, encoding="ascii")


def test_interval_series_counts_silences_of_the_timer(reader, tmp_path):
    # One hold counts and one lies before the counted part of the run. Packets arrive at odd times.
    holds = {"7.0.0.3": [2001], "7.0.0.4": [601]}
    for timer in (100, 70, 35):
        for speed in (0, 12):
            case = tmp_path / f"timers/{timer}/data/simulated/nr_ue_mobility/run33_power20_speed{speed:02d}"
            rows = ["header", "1", "2"] if timer != 70 else ["header", "2", "1"]
            write(case, {reader.UDP_EVENTS: packet_events(timer, holds), reader.SCHEDULING: "\n".join(rows)})
    silences, counts = reader.interval_series(reader.Records(tmp_path), runs=[33])
    assert len(silences) == 3 * 2 * 4
    equal = silences.set_index(["timer_ms", "speed_mps", "user_address"])["intervals_equal_to_timer"]
    for timer in (100, 70, 35):
        # Packets come at odd milliseconds, so a hold of 35 ms ends between two arrivals.
        assert equal[timer, 0, "7.0.0.3"] == 1
        assert equal[timer, 12, "7.0.0.4"] == 0
        assert equal[timer, 0, "7.0.0.2"] == 0
    assert silences["same_scheduling_records"].eq(1).all()
    assert (silences["packets_received"] == 2300).all()
    regular = counts[(counts["user_address"] == "7.0.0.2") & (counts["timer_ms"] == 100)]
    assert set(regular["interval_ms"]) == {2}
    assert regular["times"].tolist() == [1300, 1300]


def event_case(reader, timer: int, multiple: int) -> dict[str, str]:
    lines = ["1000000,1,4,start", f"{(1 + timer) * MS},1,4,expire", f"{(1 + timer) * MS},1,4,expiry_delivery"]
    lines += ["900000000,2,4,start", "905000000,2,4,cancel", "905000000,2,4,delivery", "4999000000,1,4,start"]
    return {
        reader.UDP_EVENTS: packet_events(timer, {"7.0.0.2": [2001]}, 2 * multiple),
        reader.SCHEDULING: "header\n1\n",
        reader.ADDRESSES: "ipv4,RNTI,destination_port\n" + "".join(f"{a},{i},1\n" for i, a in enumerate(ADDRESSES)),
        reader.TIMER_EVENTS: "\n".join(lines) + "\n",
    }


def test_event_series_reads_an_archive(reader, tmp_path):
    archive = tmp_path / "records.zip"
    with ZipFile(archive, "w") as target:
        for speed in (0, 12):
            for timer in (100, 35):
                for staggered, multiple in ((0, 1), (1, 1), (1, 2)):
                    for name, text in event_case(reader, timer, multiple).items():
                        target.writestr(f"raw/49_{speed}_{timer}_{staggered}_{multiple}/{name}", text)
    records = reader.Records(archive)
    table = reader.event_series(records, runs=[49])
    assert len(table) == 12
    assert len(records.files) == 12 * 4
    assert (table["timer_starts"] == 3).all()
    assert (table["timer_cancels"] == 1).all()
    assert (table["timer_expiries"] == 1).all()
    assert (table["timers_running_at_end"] == 1).all()
    assert (table["deliveries_at_expiry"] == 1).all()
    assert table["packets_sent"].tolist() == [9200, 9200, 4600] * 4
    assert (table["intervals_equal_to_timer"] >= 1).all()


def test_a_wrong_timer_length_is_reported(reader):
    with pytest.raises(ValueError, match="ran for 90000000 ns"):
        reader.timer_counts(b"0,1,4,start\n90000000,1,4,expire\n", 100)
