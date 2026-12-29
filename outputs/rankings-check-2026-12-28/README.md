# Are UPSET's numbers good enough for division rankings? (December 28, 2026)

Research only. Nothing on the site changed. Run from the project root with Python 3.12:
`PYTHONPATH=src python outputs/rankings-check-2026-12-28/rank2.py outputs/rankings-check-2026-12-28/official-lists-check-only.json`

How often the higher-ranked fighter won, 2019 through November 7, 2026:

| Ranked by | All 3,177 fights | 565 fights between two top-15 fighters |
|---|---:|---:|
| Site's 60-99 rating | 58.6% | 59.5% |
| 6.0 strength with age | 62.6% | 61.2% |
| 6.0 strength minus one uncertainty unit | 62.7% | 61.8% |
| Betting market (priced fights only) | 66.2% (2,694) | 63.0% (497) |

The last 6.0 version was the best on all 2014-2018 fights (62.4%), so it is the one to use. The differences between top-15 columns are
small for 565 fights.

Overlap with the official champion-plus-15 lists of December 15, 2026: 128 of 176 names for the rating, 125 for the 6.0 version. This is
agreement, not accuracy. The official lists were used for this check only and must not be republished.

## Problems to fix before publishing
- Division is taken from the last fight: Zhang Weili lands at flyweight, Max Holloway at welterweight, Marcus McGhee at featherweight.
- Fighters who may have retired still rank, such as Dustin Poirier and Henry Cejudo. There is no retired list.
- Fighters with one or two UFC wins reach a top 15 (Anthony Wint 2-0, Delphine Benouaich 1-0).
- A single number hides how close neighbours are. Show a likely range or tiers.
