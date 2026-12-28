# When does an advantage at distance matter more?

In 378 eligible fights since 2019, the stronger distance striker won 240 times (63.5%) against an opponent with little historical control time. The frozen 5.3 model averaged 60.3% for that striker. A conditional adjustment fitted on older fights averaged 64.0%. It improved log loss in both 2019–22 and 2023 onward. The uncertainty interval still includes a worse model, so these are trial forecasts for comparison with future results. The nine November 21 model picks remain the 5.3 release.

## Definition available before the fight

Both fighters need at least 30 minutes of prior UFC statistics with distance strikes and control time recorded. Calculate distance strikes landed minus absorbed per minute of total fight time. The range fighter must have a positive margin and a margin at least one strike per minute higher than the opponent's. The opponent must have spent less than 20% of tracked fight time in control. Control includes clinch and ground work. These data cannot tell us time spent holding a specific mat position. The rule applies at any age.

The outcome is a decided UFC fight with both fighters already rated. The replay treats every fight on a date as unknown until the following date, retains 5.3 as the baseline, and fits one coefficient on 2010–18 (148 matching fights out of 2,702). The feature is +1 or −1 according to the corner with the edge. On other matchups the original probability applies. The fitted shift is 0.1692 in log odds, about four percentage points near an even fight.

## Later fights

| Matching sample | Bouts | Range fighter won | 5.3 log loss | Conditional log loss |
|---|---:|---:|---:|---:|
| 2019–22 | 178 | 113 | 0.60023 | 0.59792 |
| 2023 onward | 200 | 127 | 0.60718 | 0.60489 |
| Combined | 378 | 240 | 0.60391 | 0.60161 |

For the matching group, the paired 95% interval for the change in log loss was −0.0099 to +0.0052 (3,000 resamples of event dates). Across the entire 3,177-fight evaluation, log loss moved from 0.63713 to 0.63686. Fitting distance edge and low control as separate effects, then adding their interaction, made little difference within the matching group (0.60200 → 0.60183). We cannot yet say whether opposing control adds predictive value beyond a range advantage by itself. The evaluation period has been used for earlier model research.

## Trial forecasts for November 21

| Fighter | Opponent | Locked 5.3 | Rule applied |
|---|---|---:|---:|
| Navajo Stirling | Jiri Prochazka | 69.2% | 72.7% |
| Dan Hooker | Brian Ortega | 44.6% | 48.8% |
| Ikram Aliskerov | Jared Cannonier | 86.5% | 88.3% |

The other six matchups retain their locked probabilities. No favorite flips. Each trial probability uses the first November 19 local 5.3 lock and reviewed history through November 7.

For comparison, before UFC 334 Thompson had a +1.54-per-minute distance margin and Radtke −0.03. Radtke had controlled 51% of his tracked time, so this rule would have left the Thompson forecast alone. A different question is whether a fighter can repeat that control effort over consecutive rounds against this kind of opponent.

To reproduce, run `.venv/bin/python outputs/range-and-control-2026-11-19/replay.py` from the project root. The JSON includes the prior fighter profiles, both controls for the interaction, uncertainty intervals, next-card scenarios and fingerprints of the inputs.
