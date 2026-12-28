# Round forecast · November 19, 2026

Open a scheduled card or compare two rated fighters and expand **Round forecast**. The card opens at its scheduled length. The three- and five-round buttons simulate the same matchup at each length. Each row shows the chance the round starts, which fighter is likelier to win it if reached (finish or estimated round score), and how a completed round is likely to play out. The two branches under **After early control** give the chance of repeat control and a return to range after either fighter controls round one. Compare pages default to three rounds.

## Pre-fight replays

* **Thompson–Radtke.** With information available before November 14, the model puts Thompson at 40.3% over three rounds. The 5.3 replay gives him 33.3%; the original 5.2 published lock was 25.6%. Given that Radtke controls R1 and R2 completes, the new model gives him a 64.5% chance to repeat control. It gives R2 a 23.5% chance of playing out at range, where Thompson has a 52.5% chance to take the round in that branch. Across all paths to a range-led R3, Thompson's estimated round-scoring chance is 56.0%.
* **Hooker–Ortega.** For the scheduled three-rounder the round model gives Hooker 52.4% versus 44.6% in the official 5.3 forecast. He is the only different winner pick on the nine-bout schedule loaded on November 19. Over five hypothetical rounds the model gives him 51.4%.
* The complete dated card is in `outputs/round-matchup-preview-2026-11-19/next-card.json`, together with input fingerprints. The Thompson example has a separate replay file. Grade the upcoming predictions against the scheduled length; the alternate length is a counterfactual.

## How the model works

A round can end in a finish by either fighter, or proceed to the scorecard. A completed five-minute round is classified as control by A or B when the net control difference is at least 60 seconds. Otherwise, a majority of significant attempts at distance makes it range-led; the rest are mixed rounds. The range measure refers to recorded striking attempts. Control time includes clinch work. The archive does not measure seconds spent in each mat position or physiological fatigue.

Format, round number and the preceding round state determine the initial frequencies. Both fighters' previous round sequences adjust those frequencies, with small samples pulled toward the population average. This accounts for how often each fighter keeps control or gets back to range. Distance striking uses net distance strikes landed per minute in prior range-led rounds, with separate estimates by phase and preceding state. The existing 5.3 forecast enters the models for who finishes and who wins a scored round.

For each possible path the calculation tracks the previous state and rounds won. A finish settles the fight immediately. Surviving paths go to a majority of simulated round scores. The model represents a typical round score and does not simulate three independent judges, 10–8s, deductions, draws or no contests. Given the previous round, it has no separate variable for lingering injury, fatigue or tactical adaptation.

Only prior dates enter a fighter's history. Fit years are 2010–18; the scoring proxy is also trained solely on decisions in those years. For evaluation we require paired audited stats, a decided outcome, a 5.3 probability and both fighters' prior round history. Historical formats must explicitly specify three or five five-minute rounds. In particular, 387 usable bouts whose format says only “5 min rounds” can inform past fighter tendencies but do not enter format-specific fitting or evaluation. The current round archive runs through November 7. The user can view historical replays from 2019 onward.

## Evaluation

| Since 2019 | Fights | 5.3 winner accuracy | Round model accuracy | 5.3 log loss | Round model log loss | Decision predicted / actual |
|---|---:|---:|---:|---:|---:|---:|
| Three rounds | 2,460 | 63.1% | 62.8% | 0.63563 | 0.64013 | 50.2% / 52.2% |
| Five rounds | 350 | 62.3% | 61.7% | 0.63372 | 0.63845 | 34.6% / 46.9% |

The paired 95% event-date bootstrap intervals for the change in winner log loss are +0.0011 to +0.0079 over three rounds and −0.0034 to +0.0125 over five. For the six round outcomes including finishes, the model improved on a population baseline conditioned on format, round and preceding state: log loss 1.4243 → 1.3829 across 5,799 rounds of three-round fights and 1.2915 → 1.2574 across 1,255 rounds of five-round fights. This is a different prediction task from forecasting the fight winner.

Within 641 three-round fights with R1 control and a completed R2, repeat control happened 56.2% of the time (predicted 58.2%) and R2 was range-led 33.7% of the time (predicted 27.4%). In 86 comparable five-round fights, 62.8% repeated control (predicted 51.9%) and 29.1% returned to range (predicted 41.0%). Five-round predictions carry particular uncertainty about persistence and finishes. These historical windows have also been used in previous 5.3 research. The experimental panel accompanies the existing meter and the published Track Record uses its original locks.

## Reproduction and recovery

From the project root, build into a fresh folder with `.venv/bin/python -m upset.ratings.build_round_matchup --output <new-folder>`. The launcher uses `data/processed/round_matchup_2026_11_19_v1` with the matched default 5.3 adjustment. The server checks the database binding, adjustment manifest and the three model artifact fingerprints. Use `UPSET_ROUND_MODEL=0 "./Start UPSET.command"` to launch without the panel. Pre-change copies of the launcher, viewer and HTML are under `backups/round-matchup-2026-11-19/` using their original relative paths. To reproduce the completed-round transition check, run `.venv/bin/python outputs/round-matchup-preview-2026-11-19/check_transitions.py`.
