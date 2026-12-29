# Is the round-by-round panel right, and does it mean anything? (December 28, 2026)

## The numbers are calculated correctly
`verify.py` rebuilds every figure from Cito's raw files with separate code. All 2,577 fighters match: round counts, round 1
and later pace, pace when wrestled, wrestling share, and each round's pace.

## Some of the stats were mostly noise
`meaning.py` splits each fighter's fights in half and checks whether the stat agrees with itself (986 fighters, 15+ rounds).

| Stat | Agreement between halves (0 noise, 1 perfect) | Decision |
|---|---:|---|
| Strikes thrown per minute | 0.58 | kept |
| Rounds with wrestling | 0.57 | kept, renamed: 24% of those rounds had no takedown |
| Round after wrestling | 0.19 | removed |
| Round 1 to later change | 0.18 | removed |
| Change when opponent wrestles | 0.11 | removed |

The "fell 9% from round one" line compared all round ones with only the fights that went longer. On the same fights,
Oliveira's change is -1%, and the change was clearly different from zero for only 225 of 985 fighters.

## UPSET's round calls against real judges
Compared with real round scores for 3,254 decisions (10,260 rounds):

| | Agreement |
|---|---:|
| UPSET and the judges' majority | 84.3% |
| UPSET, when all three judges agreed | 90.8% |
| UPSET, when the judges split | 61.5% |
| UPSET and one judge | 82.7% |
| Two real judges with each other | 85.4% |

So the estimate is nearly as consistent as another judge, but it misses about 1 round in 6. The model learned from many of
these decisions' winners (not their round scores), so the test is slightly generous.

The round scores came from a public GitHub collection (martindavies-code/ufc-judging-analysis) that has no licence and appears
to come from MMADecisions.com. It was used for this private check only. Nothing from it is in UPSET. For the 30 fights
where UPSET already had the official UFC sheet, all 30 were identical.

## Where 6.0 loses to the market
`gap_by_experience.py`, 2,694 priced fights since 2019: 72% of the gap comes from the 63% of fights where one fighter had
fewer than 6 earlier UFC fights. The gap is widest (+0.034, against +0.015 with every price saved) where a third or more of
the fighters' past prices are missing, but that is only 218 fights.
