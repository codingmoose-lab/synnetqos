# Send the search strings to arXiv and Crossref and write the records found.
#
#     python literature/search_records.py --output build/records_found.csv
#
# Both services add records every day, so a later run can return more than records.csv holds.

from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from pathlib import Path

ARXIV = {
    "A1": 'all:"5G-LENA" OR all:Simu5G',
    "A2": "all:PDCP",
    "A3": 'all:RLC AND (all:5G OR all:LTE OR all:NR OR all:HARQ OR all:"radio link control")',
    "A4": "all:reordering AND (all:HARQ OR all:LTE OR all:5G OR all:NR)",
    "A5": '(all:"extended reality" OR all:XR OR all:"virtual reality" OR all:"cloud gaming") AND (all:5G OR all:NR) '
    'AND (all:capacity OR all:scheduling OR all:HARQ OR all:"delay budget")',
    "A6": 'all:"head-of-line blocking" AND (all:5G OR all:LTE OR all:cellular)',
}
CROSSREF = {
    "C1": "PDCP reordering timer 5G NR",
    "C2": "RLC unacknowledged mode reordering HARQ delay",
    "C3": "stall avoidance HARQ reordering downlink packet access",
    "C4": "extended reality capacity 5G NR frame delay budget simulation",
    "C5": "5G-LENA ns-3 NR simulator RLC PDCP",
    "C6": "PDCP reorder time dual connectivity",
    "C7": "packet reordering delay retransmission video frame deadline cellular receiver",
}
ATOM = "{http://www.w3.org/2005/Atom}"
CROSSREF_ROWS = 60


def fetch(address: str, options: dict[str, str | int], tries: int = 5) -> bytes:
    # Answer of the service. Both limit the request rate, so a refused request is repeated after a pause.
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(f"{address}?{urllib.parse.urlencode(options)}", timeout=60) as answer:
                return answer.read()
        except urllib.error.URLError:
            if attempt == tries - 1:
                raise
            time.sleep(30)
    raise RuntimeError("no answer")


def arxiv_records(name: str, text: str) -> list[tuple[str, ...]]:
    feed = ElementTree.fromstring(
        fetch("https://export.arxiv.org/api/query", {"search_query": text, "max_results": 200})
    )
    return [
        (
            name,
            "arXiv:" + entry.findtext(f"{ATOM}id").split("/abs/")[1].rsplit("v", 1)[0],
            entry.findtext(f"{ATOM}published")[:4],
            entry.findtext(f"{ATOM}author/{ATOM}name"),
            " ".join(entry.findtext(f"{ATOM}title").split()),
        )
        for entry in feed.findall(f"{ATOM}entry")
    ]


def crossref_records(name: str, text: str) -> list[tuple[str, ...]]:
    options = {
        "query.bibliographic": text,
        "rows": CROSSREF_ROWS,
        "filter": "type:journal-article,type:proceedings-article",
    }
    items = json.loads(fetch("https://api.crossref.org/works", options))["message"]["items"]
    return [
        (
            name,
            item["DOI"].lower(),
            str(item["issued"]["date-parts"][0][0] or ""),
            (item.get("author") or [{}])[0].get("family", ""),
            " ".join((item.get("title") or [""])[0].split()),
        )
        for item in items
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Search arXiv and Crossref and write the records found.")
    parser.add_argument("--output", type=Path, default=Path("build/records_found.csv"))
    options = parser.parse_args()
    records = []
    for searches, search in ((ARXIV, arxiv_records), (CROSSREF, crossref_records)):
        for name, text in searches.items():
            found = search(name, text)
            print(f"{name}: {len(found)} records")
            records += found
            time.sleep(12)
    options.output.parent.mkdir(parents=True, exist_ok=True)
    with options.output.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("search", "identifier", "year", "first_author", "title"))
        writer.writerows(records)


if __name__ == "__main__":
    main()
