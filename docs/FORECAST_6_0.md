# Forecast 6.0 (December 28, 2026)

6.0 replaces 5.3 for upcoming fights and for real UFC fights from 2014 on. The 60-99 rating is unchanged.

## How it works
1. **One joint strength per fighter.** Each past fight updates it with that fight's odds, its result and how one-sided it was. The full
   covariance is kept, so news about one fighter also moves everyone linked through shared opponents.
2. **Two small models on top.** A ridge logistic regression and shallow boosted trees use that strength, the v5.1 rating forecast, skill
   ratings, fight stats, age, form and size. Their average is the forecast. They learn mostly from past market chances (70/30 with results for
   the regression, market log odds for the trees), which are less noisy than single results.
3. **Refit each January 1** on all earlier fights since 2010. A fight in 2027 uses the model trained through December 12, 2026.

UPSET never reads the price of the fight it predicts. **UPSET + market** is a second forecast that does.

## Tested record
Settings were chosen on 2014-2018, the rules were written down, and 2019 through November 7, 2026 was scored once
(`outputs/model-ceiling-2026-12-23/`). The production build gives:

| | Fights | Log loss | Winners |
|---|---:|---:|---:|
| 5.3 | 3,177 | 0.6371 | 63.1% |
| 6.0 UPSET | 3,177 | 0.6307 | 64.4% |
| 6.0 UPSET, priced fights | 2,694 | 0.6335 | 63.9% |
| Market, same fights | 2,694 | 0.6164 | 66.2% |
| 6.0 UPSET + market, same fights | 2,694 | 0.6157 | 66.3% |

UPSET is still behind the market. UPSET + market ties it (difference -0.0007, 95% interval -0.0035 to +0.0021 in the research run).

## Files
- `src/upset/ratings/forecast_v6.py`: inputs, models, serving. `Engine.features` builds inputs for history and for upcoming fights.
- `src/upset/ratings/build_forecast_v6.py`: builds a release folder. Models are saved as plain JSON, so serving needs no scikit-learn.
- `data/processed/forecast_v6_2026_12_28_v1/`: the live release, named in `data/published/current.json` as `forecast_v6`.
- `tests/test_forecast_v6.py`: no future data, own price never used, corner symmetry, saved state, seasons and locks.

The build matches the research inputs to 15 decimals. Forecasts differ by 0.2 points on average because scikit-learn is newer.

## Limits
- Made-up matchups at past dates still use 5.3, and the panel says so.
- 24 of the 49 fights since November 7 have no imported fight stats, and 23 have no saved price.
- 69 of 729 fighters active since June 2025 have no birth date. The model assumes 30, and the panel says so.
- Both fighters need an earlier decisive UFC fight. UFC debuts get no forecast.
- The experimental round forecast now starts from the 6.0 chance. It was tested with 5.3 only.

## Go back to 5.3
`UPSET_FORECAST_VERSION=5.3 "./Start UPSET.command"`. Earlier copies of the changed files are in `backups/forecast-6-2026-12-28/`.
