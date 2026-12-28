# Should an older fighter take a smaller age penalty?

Keep forecast 5.3 for the November 21 card. All six gentler rules gave worse probabilities on the 3,177 decided fights since 2019 for which both fighters had a rated UFC history. The rating, prior odds and all other inputs were identical for each comparison. The current rule charges 0.116 log odds per year above age 32 for most divisions and 0.050 for heavyweight and light heavyweight. Each fighter contributes their own term. The percentage-point effect depends on the matchup.

| Direct age rule | Log loss (lower is better) | Picks correct |
|---|---:|---:|
| Current 5.3 | 0.63713 | 63.08% |
| Reduce penalty by 25% | 0.63834 | 62.73% |
| Reduce penalty by half | 0.64106 | 62.73% |
| Half the usual slope beyond age 38 | 0.63768 | 63.14% |
| Stop adding a penalty beyond age 40 | 0.63766 | 63.14% |
| Halve penalty for sustained second-round pace | 0.63840 | 63.05% |
| Halve penalty for matching the fighter's own earlier pace | 0.63894 | 62.89% |
| Remove the direct age term (benchmark) | 0.65129 | 60.65% |

Among the six candidates, tapering after age 38 had the lowest loss in 2019–22, still slightly worse than 5.3. On the subsequent 1,622 fights from 2023 onward its loss was 0.62509 versus 0.62430. The 95% interval for the difference was −0.0001 to +0.0017, from 3,000 paired resamples of event dates. More severe tapering could occasionally change a winner pick in the right direction while giving worse probabilities across the cohort. These years were used in earlier model research. The next-card comparisons below were saved before results.

## What the data say about veterans

Each fight counts once, from the older fighter's side, where both birth dates are known. The subgroups overlap.

| Older fighter | Wins / bouts | Won | Mean 5.3 chance | Half-strength age |
|---|---:|---:|---:|---:|
| Age 38+ | 127 / 400 | 31.8% | 34.0% | 40.6% |
| Age 40+ | 45 / 161 | 28.0% | 33.4% | 41.1% |
| Age 38+ and sustained second-round pace | 43 / 122 | 35.2% | 34.6% | 41.3% |
| Age 38+ and matched own earlier second-round pace | 19 / 67 | 28.4% | 31.8% | 39.6% |

The pace rules use audited, complete first and second rounds from at least two of the last three reviewed fights in the preceding two years. The sustained-pace rule requires at least six significant strike attempts per minute in round two and at least as many per minute as in round one, averaged across qualifying fights. The personal-pace rule compares the same recent round-two output with round two in at least two of the three preceding fights. Unobserved or incomplete rounds provide no evidence. The discount applies only when the older fighter qualifies and the opponent's age is known. Tactics, opponent, injuries, and wrestling time can all affect the measured output. Current camp conditioning is unobserved.

## Two matchups

* **Thompson–Radtke.** Before their fight, the 5.3 replay gives Thompson 33.3%. Half-strength age gives 43.4%, tapering after 38 gives 41.1%, and removing only the direct age term gives 54.2%. That last comparison is a 20.9 percentage-point change in the *final* estimate. The previously shown 19.2 points measures the age step before later adjustments. Thompson had only one qualifying recent fight for the pace rules. The original pre-fight 5.2 lock gave him 25.6%.
* **November 21 preview.** Horiguchi goes from 46.1% to 50.8% against Almabayev under half-strength age. That is the sole favorite change across the nine frozen matchups. Cannonier moves from 13.5% to 20.6% against Aliskerov. These are research scenarios. The nine 5.3 picks retain their November 19 lock.

The accompanying report contains both probabilities for the calibration study and every scenario for each upcoming bout, oriented to the first fighter named. To reproduce from the project root, run `.venv/bin/python -m upset.ratings.age_sensitivity --output <new-directory>`. The script verifies the source fingerprints, reproduces all nine 5.3 probabilities to their frozen precision, and writes to a new directory.
