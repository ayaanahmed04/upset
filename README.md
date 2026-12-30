# UPSET

A UFC analytics platform: a clean fight database, honest pre-fight forecasts, and a site to explore both.

**Live site: [upsetmma.up.railway.app](https://upsetmma.up.railway.app)**

UPSET covers 8,993 UFC bouts and 2,762 fighters from 1994 to today. You can look up any fighter, compare two of them,
replay a past matchup using only what was known that day, and see how every published pick turned out.

![Homepage](docs/images/home.jpg)

![A matchup page: Islam Makhachev vs Ilia Topuria](docs/images/matchup.jpg)

## How good are the forecasts?

UPSET 6.0 was tested fight by fight on 2019 through November 7, 2026, never using anything from the future.

| | Fights | Log loss (lower is better) | Winners picked |
|---|---:|---:|---:|
| UPSET 5.3 (previous version) | 3,177 | 0.6371 | 63.1% |
| **UPSET 6.0** | 3,177 | 0.6307 | 64.4% |
| Betting market | 2,694 with odds | 0.6164 | 66.2% |
| UPSET 6.0 + market | the same 2,694 | 0.6157 | 66.3% |

UPSET alone is behind the betting market. Combined with the market price, it ties it. It does not beat it.

Picks are also locked before each card and graded in public, misses included. Season 1 finished 10–10 with a log loss of
0.788, which is worse than calling every fight a coin flip. One more card (4–5) was published after it started, so it's
shown but not counted. Those picks stay up. Season 2 starts January 16, 2027, with
its rules written in advance in [`data/published/seasons.json`](data/published/seasons.json).

## How it works

1. **Data.** Results, fighter profiles and round-by-round stats from several sources are matched to one identity per
   fighter. Uncertain matches wait for review instead of being guessed. In 8,931 of 8,939 linked bouts, the rounds add
   up exactly to the fight totals; the other 8 were left out.
2. **Features.** Everything about a fighter is computed from fights before the date in question.
3. **Forecast.** Each fighter has one strength rating, updated by past odds, results and margins, and linked through
   shared opponents. A regression and a small set of boosted trees turn that, plus skills, form, size and age, into a
   chance to win. The model is refit once a year.
4. **Site.** A Python server and plain HTML, CSS and JavaScript. No framework and no build step.

## How future data is kept out

- A whole event date is predicted before the model learns from any of it.
- UPSET never reads the odds of the fight it is predicting. UPSET + market does, and is always labelled separately.
- Corner order is never used, because in older records it gives away the winner.
- Settings are chosen on older years, and the rules are written down before newer years are scored.
- Releases are built into new folders with checksums, so older ones can still be reproduced.

## What didn't work

Style matchups, layoffs, cardio, round-by-round factors, career mileage and stance were each tested and did not improve
the forecast. Removing every raw fight stat costs only 0.0008 log loss; removing past odds costs 0.0149.
The write-ups are in [`docs/`](docs/).

## Project layout

| Folder | What's in it |
|---|---|
| `src/upset/data` | Collecting, matching and checking the data |
| `src/upset/ratings` | Fighter ratings and the 6.0 forecast |
| `src/upset/predictions` | Locking and grading published picks |
| `src/upset/web`, `research_app.py` | The site |
| `data/published` | Locked picks, season rules and the live release |
| `tests` | 915 automated tests |

## Run it

Needs Python 3.12. The fight data isn't in this repository, so a fresh clone can't run the full site. It can run the
tests; the few that need the data skip themselves.

```sh
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

With the data in place, open `Start UPSET.command` and go to http://127.0.0.1:8768.

## Limits

- Fighters making their UFC debut get no forecast.
- Some recent fights have no saved odds or imported stats yet, and some fighters have no birth date on file.
- Judges' scores are available for a small number of fights. Other round scores are model estimates and are labelled that way.

## Data and credits

- UFC results and fight stats, 1994–2026: José Silva's UFC dataset on Kaggle, built from UFC Stats
- Recent cards and round-by-round stats: [Cito API](https://citoapi.com)
- Betting odds: [UFC Betting Odds Daily](https://www.kaggle.com/datasets/jerzyszocik/ufc-betting-odds-daily-dataset) (CC0)
- Fights outside the UFC: [Fight Canon](https://github.com/Jadevit/fight-canon-db)
- Past rankings: [N. Bair, UFC Data](https://github.com/nlbair/ufc-data) (CC BY 4.0)
- Fighter portraits are pixel illustrations made for UPSET.

UPSET is an independent project by [Ayaan Ahmed](https://www.linkedin.com/in/ayaanahmed04/). It is not affiliated with or endorsed by the UFC,
and nothing here is betting advice.
