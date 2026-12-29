# Updating UPSET after a fight weekend

Double-click **Update UPSET.command** (or run `./Update\ UPSET.command` in the project folder), then restart UPSET.

It needs the Cito key in `.env` (already there). For automatic odds, install the Kaggle tool once:
`.venv/bin/pip install kaggle`, then put your Kaggle API token in `~/.kaggle/kaggle.json`
(Kaggle → Settings → API → Create New Token). Without it the update prints where to download the odds by hand.

What it does: official results for new cards, graded locked picks, the next card on the homepage, the latest
odds archive, and `data/published/current.json`, which Start UPSET.command reads. Details and limits are in
the docstring of `src/upset/data/quick_update.py`. Everything it downloads is kept in `data/raw/quick_update/<date>/`.

It also saves Cito's full stats for each recent card in `data/raw/cito_cards/`. Cito's Free plan forgets a card after 30
days, so run the update within a month of every card.

**Missing stats.** If a card's results file says `"stats": "pending"`, double-click **Get missing stats.command**. It fills
the gap from UFCalendar's free API (100 requests a month, key in `.env` as `UFCALENDAR_API_KEY`; it asks for the key the first
time). It first compares two UFC 335 fights with the reviewed numbers and stops under 97% agreement. The result is a new
folder, `data/processed/ufcalendar_stats_<date>_vN/`, to review before it replaces anything in `data/mappings/`.

What it does not do: fight statistics, round data, ratings and forecasts still come from the reviewed Cito
refresh (`scripts/run_cito_current_refresh.sh`), because new fighters need an identity check first. Run that
every few cards; until then new cards show official results without stats.

It also rebuilds forecast 6.0 on the new results and odds (`upset.ratings.build_forecast_v6`, about 20 seconds). If that
step fails the site falls back to 5.3 and the report says so. Don't lock picks until it is fixed.

Lock picks before the first fight. Restart UPSET with the normal launcher, confirm the comparison panel shows
UPSET FORECAST 6.0, then:

```
.venv/bin/python -m upset.predictions.published_picks freeze --slug <card slug>
git add data/published && git commit -m "Lock picks for <card>" && git push
```

After the card, add `--closing-market <newest odds zip>` when grading by hand to record which way each line moved.
