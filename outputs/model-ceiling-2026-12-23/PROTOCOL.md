# Declared before scoring 2019 onward (2026-12-23T23:46:44Z)
Chosen on 2014-2018 walk-forward only (dev.py, tune.py load no fight after 2018).

- Candidate A, independent: average of (1) ridge-60 logistic on the full feature list, target 0.7 market + 0.3 result, and
  (2) 4-leaf, 400-step boosted trees on the market log odds. Refit every January 1 on all eligible fights since 2010.
  Reads past fights' prices. Never reads the price of the fight it predicts.
- Candidate B, market-aware: logit = a*market + b*A, a and b fitted on A's own walk-forward forecasts from earlier years (2014 on).
- Reference: market with a fitted slope only, same fitting years as B.
- Same rows as 5.3: 3,177 eligible decided fights since 2019; market comparisons on the priced subset.
- A replaces 5.3 only if the 95% event-date bootstrap interval for the log-loss change is below zero AND it is better in 2019-22, 2023-24 and 2025-26.
- "Beats the market" only if the same holds against the raw no-vig market. B must also beat the slope-only market to credit UPSET's information.
- One look. No settings change afterwards. 2019+ was used for earlier versions' decisions, so live locked picks remain the clean test.
