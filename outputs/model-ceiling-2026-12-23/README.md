# Why UPSET stopped improving, and what moves it (December 23, 2026)

Research only. The live forecast is still 5.3. Nothing here is served or locked.

## State
- No UFC card since December 12. Results are current; next card January 16, 2027 (Dallas, 13 bouts).
- 5.3 rebuilt from source: per-fight forecasts byte-identical. Test suite: 893 passed (Python 3.12).
- Stale: fight statistics end November 7 (four cards pending); odds archive ends November 10. Both need the Mac (Cito key, Kaggle).
- Fixed: January 16 start time was saved as 2026-11-18 16:00 UTC (the ticket presale), which would have made the lock tool refuse the card.
  Now 2027-01-16 22:00 UTC. Backup: `backups/start-time-fix-2026-12-23/`.

## Missed picks (15 of 29 locked)
- UPSET's own chances implied 19 right; it got 14 (chance of 14 or fewer: 4%). Log loss 0.742; always saying 50% scores 0.693.
- 3 misses the market had right: Gane, Harrison, Borralho. 6 both missed: Hasan, Johnson, Pereira, Green, Wellmaker, Dyer.
  6 had no price saved: Radtke, Ortega, Almabayev, Gaziev, Costa, Matthews.
- Bouts with a provisional fighter: 7 of 16. Others: 7 of 13.
- On the 20 priced bouts UPSET gave its picks 66%, the market gave the same fighters 61%, and 55% won.

## Where the gap to the market is (2,694 priced fights since 2019)
- 5.3 0.6377, market 0.6164. 5.3 captures 72% of the market's improvement over a coin flip.
- The 25% of fights where they differ by 0.6+ log odds hold 78% of the gap. When they pick different fighters UPSET is right 42%.
- Learning curve on 2023+: 2,000 training fights 0.6176, 4,257 fights 0.6175. More of the same data does not help.
- Worth of each input in model A (log loss lost when removed, 2019+): past prices 0.0149, age 0.0023, raw fight stats 0.0008,
  record/form/layoff 0.0008, size/stance 0.0005, skill ratings 0.0003, pre-UFC mileage and division moves about 0.

## New models (settings chosen on 2014-2018, rules in PROTOCOL.md, then one look at 2019+)
**A, independent.** One joint strength rating updated by every past price, result and margin, which also moves fighters linked by shared
opponents; then a logistic + boosted-tree average trained mostly on past market chances instead of raw results; refit each January.
It never reads the price of the fight it predicts.

**B, market-aware.** The current price plus A, weights fitted on earlier years.

| 2019 onward | Fights | Log loss | Winners | Change, 95% interval |
|---|---:|---:|---:|---|
| 5.3 | 3,177 | 0.6371 | 63.1% | |
| A | 3,177 | 0.6307 | 64.4% | -0.0065 (-0.0116 to -0.0011) vs 5.3; better in all three periods: PASS |
| Market (priced) | 2,694 | 0.6164 | 66.3% | |
| A (priced) | 2,694 | 0.6334 | 64.0% | +0.0170 vs market (+0.0098 to +0.0244): still behind |
| B (priced) | 2,694 | 0.6157 | 66.2% | -0.0007 vs market (-0.0035 to +0.0021): a tie |

Leak tests: cutting history at 2023 changes no earlier feature; flipping a fight's own price, result and stats changes its forecast by 0 (12 fights).
On the 29 locked fights A would have scored 0.686 with 18 right (lock: 0.742, 14 right). A was built after those fights; not evidence.

## Line movement (370 fights, Aug 2025 - Nov 2026, exploratory)
Same sportsbook, about 8 days out vs the last pre-fight-day price. With the early line controlled for, the line moved toward A with weight 0.20
(0.15 to 0.26); for 5.3, 0.15 (0.12 to 0.18). Both models therefore know something early prices miss. Mixing A into the early line
did not measurably improve picking winners (-0.0007, -0.011 to +0.010). Not evidence of profit after the bookmaker's margin.

## Fights needed to prove things live (80% power)
A better than 5.3: about 4,900. B 0.010 better than the market: about 370. B 0.005 better: about 1,500.

## Limits
2019+ was used in earlier versions' decisions. Lines from 2010-2024 have no capture time. The line-movement test was not pre-declared.

## Reproduce
`table.py` -> `strength.py`, `joint.py`, `tune.py` (settings) -> `dev.py` (2014-18) -> `final.py` (2019+) -> `gap.py`, `checks.py`, `line_moves.py`, `replay_cards.py`.
