# Updating UPSET after a fight weekend

Double-click **Update UPSET.command** (or run `./Update\ UPSET.command` in the project folder), then restart UPSET.

It needs the Cito key in `.env` (already there). For automatic odds, install the Kaggle tool once:
`.venv/bin/pip install kaggle`, then put your Kaggle API token in `~/.kaggle/kaggle.json`
(Kaggle → Settings → API → Create New Token). Without it the update prints where to download the odds by hand.

What it does: official results for new cards, graded locked picks, the next card on the homepage, the latest
odds archive, and `data/published/current.json`, which Start UPSET.command reads. Details and limits are in
the docstring of `src/upset/data/quick_update.py`. Everything it downloads is kept in `data/raw/quick_update/<date>/`.

What it does not do: fight statistics, round data, ratings and forecasts still come from the reviewed Cito
refresh (`scripts/run_cito_current_refresh.sh`), because new fighters need an identity check first. Run that
every few cards; until then new cards show official results without stats.

Lock picks before the first fight of the next card (with UPSET running):

```
.venv/bin/python -m upset.predictions.published_picks freeze --api http://127.0.0.1:8768 \
  --slug <card slug> --market <odds zip> \
  --rating-snapshot data/processed/overall_rating_v5_1_2026_11_10_reviewed_v3 \
  --forecast-adjustment data/processed/forecast_adjustment_2026_11_12_v1
git add data/published/picks && git commit -m "Lock picks for <card>" && git push
```
