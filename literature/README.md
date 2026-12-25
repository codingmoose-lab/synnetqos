# Literature search

The search looks for earlier work on three questions:

1. What does waiting for missing packets cost a receiver in LTE, HSDPA or NR?
2. How are reordering and discard timers chosen?
3. How is the performance of extended reality traffic over NR evaluated, and does a study name the receive path as a cause of late frames?

It was run on 25 December 2026, after the simulations, to check and extend the references collected during the study. The article is not a systematic review, so there is no PRISMA flow chart, no registered protocol and no second independent selection.

## Search strings

arXiv was searched in all metadata fields with Boolean strings. Every record found was kept.

| Name | String | Records |
|---|---|---|
| A1 | `"5G-LENA" OR Simu5G` | 32 |
| A2 | `PDCP` | 16 |
| A3 | `RLC AND (5G OR LTE OR NR OR HARQ OR "radio link control")` | 18 |
| A4 | `reordering AND (HARQ OR LTE OR 5G OR NR)` | 9 |
| A5 | `("extended reality" OR XR OR "virtual reality" OR "cloud gaming") AND (5G OR NR) AND (capacity OR scheduling OR HARQ OR "delay budget")` | 30 |
| A6 | `"head-of-line blocking" AND (5G OR LTE OR cellular)` | 1 |

Crossref has no Boolean search. It ranks journal and proceedings articles by their match with the words given, and the first 60 records of each search were kept.

| Name | Words | Records |
|---|---|---|
| C1 | PDCP reordering timer 5G NR | 60 |
| C2 | RLC unacknowledged mode reordering HARQ delay | 60 |
| C3 | stall avoidance HARQ reordering downlink packet access | 60 |
| C4 | extended reality capacity 5G NR frame delay budget simulation | 60 |
| C5 | 5G-LENA ns-3 NR simulator RLC PDCP | 60 |
| C6 | PDCP reorder time dual connectivity | 60 |
| C7 | packet reordering delay retransmission video frame deadline cellular receiver | 60 |

`python literature/search_records.py` sends the same searches again.

## Selection

Records were selected by title. A record is relevant if it deals with

- reordering, discard or delay in RLC, PDCP or HARQ, or
- extended reality or cloud gaming traffic over NR.

A record is excluded if it belongs to another field, or if it treats cellular or packet networks without either subject.

| Step | Records |
|---|---|
| Found | 526 |
| Different titles | 482 |
| Excluded, other field | 104 |
| Excluded, neither subject | 329 |
| Relevant | 49 |
| Cited in the article | 11 |

`records.csv` lists all 482 titles with the searches that found them, the decision and the reason. For cited records it gives the reference key.

## References found in other ways

The article has 47 references. The other 36 are standards, simulator documentation, patents and method papers, or came from earlier web searches and from the reference lists of papers already read.

## Papers close to this study

| Paper | What it covers | What was read |
|---|---|---|
| Tavassoli et al. 2026, doi 10.1109/MobiWac71698.2026.11833492 | measurement of packets dropped after PDCP numbering, with OpenAirInterface and commercial devices | full text |
| Kim and Kim 2021, doi 10.7840/kics.2021.46.11.1796 | PDCP reordering time for throughput in dual connectivity | abstract |
| Sunkada Gopinath et al. 2024, doi 10.1109/WCNC57260.2024.10570592 | separate handling of TCP flows in PDCP reordering | abstract |
| Zugno et al. 2020, arXiv 2005.10148 | RLC reordering timer in ns-3 for links between vehicles without HARQ | full text |
| Ohta et al. 2024, US 12,108,279 B2 | notice of dropped packets to the receiver | description, in part |

None of them reports the number of late video frames, the capacity for extended reality users or a rule that chooses the timer from HARQ recovery times and frame deadlines. For the papers of which only the abstract was read, this statement rests on the abstract.
