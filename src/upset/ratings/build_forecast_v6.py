"""Build the UPSET 6.0 forecast release (see upset.ratings.forecast_v6 for how it works).

    python -m upset.ratings.build_forecast_v6 --output data/processed/forecast_v6_<date>_v1

Reads the reviewed database, plus any later official-results cards that are not in it yet (with their fight stats
when the card has them). Replays every UFC fight date by date, refits the model for each year on earlier years only,
and saves the walk-forward forecasts, the models and every fighter's state after the last fight.

Update UPSET.command runs this after new results. Paths default to the live release in data/published/current.json.
"""

import argparse
import gzip
import json
import math
from collections import defaultdict
from itertools import groupby
from pathlib import Path

import numpy as np

from upset.ratings import forecast_v6 as V
from upset.ratings.data import _division, load_bouts
from upset.ratings.interim_v5 import method_kind as result_kind
from upset.ratings.v5_research import load_v4, method_kind

STATE = Path("data/published/current.json")
P = Path("data/processed")
DEFAULTS = {"database": P / "research_2026_11_10_reviewed_v3/upset.sqlite",
            "rating_snapshot": P / "overall_rating_v5_1_2026_11_10_reviewed_v3",
            "skills": P / "overall_rating_v4_2026_11_10_reviewed_v3",
            "market_odds": P / "market_odds_2026_11_10_v3",
            "market_archive": Path("data/raw/ufc_market_odds_2026_11_10_v1/kaggle-odds.zip"),
            "careers": Path("outputs/career-longevity-2026-12-12/career-inputs.json.gz"),
            "picks": Path("data/published/picks"),
            "moneylines": Path("src/upset/web/ufc_event_moneylines.json")}
# The published comparison is the one declared before 2019 onward was scored, so its end date never moves.
REPLAY_END = "2026-11-08"
WINDOWS = {"test": ("2019-01-01", REPLAY_END), "recent": ("2025-01-01", REPLAY_END),
           "2019-22": ("2019-01-01", "2023-01-01"), "2023-24": ("2023-01-01", "2025-01-01")}


def late_prices(events, archive, picks_root, moneylines):
    """Pre-fight prices for results-only cards: {fight id: chance of the first fighter}."""
    from upset.data.build_market_odds import normal
    from upset.data.upcoming_market import scheduled_market
    published = json.loads(Path(moneylines).read_text())
    locks = defaultdict(dict)
    for folder in sorted(Path(picks_root).glob("*")):
        if not (folder / "picks.json").exists():
            continue
        picks = json.loads((folder / "picks.json").read_text())
        for pick in picks["picks"]:
            if pick.get("market"):
                ids = [f["id"] for f in pick["fighters"]]
                locks[picks["event"]["slug"]][frozenset(ids)] = (ids[0], pick["market"]["probabilities"][0])
    out = {}
    for event in events:
        # Only snapshots from before fight day, like the reviewed odds history.
        found = scheduled_market(archive, {**event, "starts_at": event["date"] + "T00:00:00+00:00"}) if archive else {}
        lines = {frozenset(map(normal, b["fighters"])): dict(zip(map(normal, b["fighters"]), b["american"]))
                 for b in published.get(event["slug"], {}).get("bouts", [])}
        for bout in event["bouts"]:
            ids, names = [f["id"] for f in bout["fighters"]], [normal(f["name"]) for f in bout["fighters"]]
            quote, line, lock = found.get(frozenset(ids)), lines.get(frozenset(names)), locks[event["slug"]].get(frozenset(ids))
            fresh = quote and V.years(quote["observed"], event["date"]) * 365.25 <= 7
            if quote and (fresh or not (line or lock)):
                p = quote["probabilities"][0]
                out[bout["id"]] = p if quote["fighter_ids"][0] == ids[0] else 1 - p
            elif line:
                out[bout["id"]] = V.fair_pair([line[n] for n in names])
            elif lock:
                out[bout["id"]] = lock[1] if lock[0] == ids[0] else 1 - lock[1]
    return out


def load_fights(args):
    """Every fight in date order, in one format, whichever source it came from."""
    bouts, meta = load_bouts(args.database, "2100-01-01")
    base = {r["fight_id"]: r for r in map(json.loads, (args.rating_snapshot / "forecasts.jsonl").open())}
    odds = json.loads((args.market_odds / "odds.json").read_text())
    fights = []
    for b in bouts:
        ids, entry, market = b["fighter_ids"], odds.get(b["fight_id"]), None
        if entry and set(entry["fighter_ids"]) == set(ids):
            market = entry["probability_a"] if entry["fighter_ids"][0] == ids[0] else 1 - entry["probability_a"]
        v51 = base[b["fight_id"]]
        if v51["fighter_ids"] != ids:
            raise ValueError("Rating forecast lists the fighters in another order: " + b["fight_id"])
        fights.append(dict(id=b["fight_id"], day=b["event_date"], ids=ids, division=b["division"], market=market,
                           y=None if b["winner_id"] is None else int(b["winner_id"] == ids[0]), kind=method_kind(b),
                           method=b["method_group"], stats=b["stats"], seconds=b["duration_seconds"],
                           v51=v51["forecast"], reviewed=True))
    covered = meta["latest_event"]
    events = [] if args.results is None else [
        e for e in json.loads((args.results / "results.json").read_text())["events"] if e["date"] > covered]
    prices = late_prices(events, args.market_archive, args.picks, args.moneylines)
    dated = defaultdict(list)
    for row in map(json.loads, (args.rating_snapshot / "ratings.jsonl").open()):
        dated[row["fighter_id"]].append((row["event_date"], row["forecast"]["strength"], row["forecast"]["variance"]))
    prior_variance = json.loads((args.rating_snapshot / "manifest.json").read_text())["forecast_model"]["v0"]
    known = set(meta["fighter_labels"])
    for event in events:
        for b in event["bouts"]:
            ids, method = [f["id"] for f in b["fighters"]], b["method"]
            if not set(ids) <= known:
                raise ValueError("Results-only fighter is not in the reviewed database: " + b["id"])
            before = [next((s[1:] for s in sorted(dated[u], reverse=True) if s[0] < event["date"]), (0., prior_variance)) for u in ids]
            g = 1 / math.sqrt(1 + 3 * (before[0][1] + before[1][1]) / math.pi ** 2)
            lines = b.get("stat_lines")
            minute, second = map(int, b["time"].split(":"))
            group = {"finish": "ko" if method.startswith("KO") else "sub", "close": "decision",
                     "decision": "decision"}.get(result_kind(method), "other")
            fights.append(dict(id=b["id"], day=event["date"], ids=ids, division=_division(b.get("division")),
                               market=prices.get(b["id"]), y=None if b["winner_id"] is None else int(b["winner_id"] == ids[0]),
                               kind=result_kind(method), method=group, stats=lines and lines["totals"],
                               seconds=(b["round"] - 1) * 300 + minute * 60 + second,
                               v51=V.sigmoid(g * (before[0][0] - before[1][0])), reviewed=False))
    fights.sort(key=lambda f: (f["day"], f["id"]))
    return fights, meta


def load_profiles(database):
    import sqlite3
    from contextlib import closing
    out = {}
    with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as db:
        for uid, body in db.execute("SELECT id, profile FROM fighters"):
            p = json.loads(body)
            out[uid] = {"born": p.get("date_of_birth"), "height": p.get("height_inches"), "reach": p.get("reach_inches"),
                        "stance": p.get("stance")}
    return out


def replay(fights, profiles, outside, skills):
    """Inputs for every fight using earlier dates only, and the engine as it stands after the last one."""
    ids = list(dict.fromkeys(u for f in fights if f["day"] >= V.JOINT_FROM for u in f["ids"]))
    engine = V.Engine(profiles, outside, ids)
    x, context, eligible = [], [], []
    last_division = {}
    for day, batch in groupby(fights, key=lambda f: f["day"]):
        batch = list(batch)
        for f in batch:
            if f["division"] is None and not f["reviewed"]:      # official results without a listed weight class
                f["division"] = next((last_division[u] for u in f["ids"] if last_division.get(u)), None)
            row, extra = engine.features(f["ids"], day, f["division"], f["v51"],
                                         [V.skill_before(skills.get(u, ((), ())), day) for u in f["ids"]])
            x.append(row)
            context.append(extra)
            eligible.append(all(engine.history[u]["w"] + engine.history[u]["l"] >= 1 for u in f["ids"]))
        engine.update_day(day, batch)
        for f in batch:
            last_division.update({u: f["division"] or last_division.get(u) for u in f["ids"]})
    return engine, np.array(x), np.array(context), np.array(eligible)


def score(z, y):
    p = 1 / (1 + np.exp(-z))
    return {"bouts": len(y), "log_loss": round(float((np.logaddexp(0, z) - y * z).mean()), 5),
            "brier": round(float(((p - y) ** 2).mean()), 5),
            "accuracy": round(float(np.where(z == 0, .5, (z > 0) == (y == 1)).mean()), 4)}


def build(args):
    fights, meta = load_fights(args)
    profiles = load_profiles(args.database)
    with gzip.open(args.careers) as stream:
        outside = {u: sorted(d for d, _ in rows) for u, rows in json.load(stream)["outside"].items()}
    skills = {}
    for uid, (days, rows) in load_v4(args.skills / "ratings.jsonl").items():
        skills[uid] = (days, [[r[2].get(k) or 0. for k in ("striking", "wrestling", "grappling")] for r in rows])
    engine, x, context, eligible = replay(fights, profiles, outside, skills)
    day = np.array([f["day"] for f in fights])
    y = np.array([np.nan if f["y"] is None else f["y"] for f in fights], float)
    market = np.array([np.nan if f["market"] is None else f["market"] for f in fights], float)
    decided, priced = eligible & ~np.isnan(y), ~np.isnan(market)
    own, both, models = np.full(len(fights), np.nan), np.full(len(fights), np.nan), {}
    market_logit = np.array([np.nan if np.isnan(p) else V.logit(p) for p in market])
    for year in range(V.FIRST_FORECAST_YEAR, int(day[-1][:4]) + 2):
        earlier = decided & (day >= V.TRAIN_FROM) & (day < str(year))
        model = {"linear": V.fit_linear(x[earlier], y[earlier], market[earlier]),
                 "trees": V.fit_trees(x[earlier], context[earlier], y[earlier], market[earlier])}
        season = eligible & (day >= str(year)) & (day < str(year + 1))
        if season.any():
            own[season] = V.score_rows(model, x[season], context[season])
        # The blend learns only from UPSET's own earlier walk-forward forecasts.
        known = decided & priced & (day >= str(V.FIRST_FORECAST_YEAR)) & (day < str(year))
        if known.sum() >= 500:
            model["blend"] = V.fit_blend(market_logit[known], own[known], y[known])
            use = season & priced
            both[use] = model["blend"][0] * market_logit[use] + model["blend"][1] * own[use]
        if year >= int(day[-1][:4]):
            models[str(year)] = {**model, "trained_on": int(earlier.sum()), "trained_through": day[earlier][-1]}
    metrics = {}
    for name, (start, end) in WINDOWS.items():
        rows = decided & (day >= start) & (day < end)
        quoted = rows & priced
        metrics[name] = {"upset": score(own[rows], y[rows]), "upset_priced": score(own[quoted], y[quoted]),
                         "with_market": score(both[quoted], y[quoted]), "market": score(market_logit[quoted], y[quoted])}
    metrics["market_check"] = {"bouts": metrics["test"]["market"]["bouts"], "market": metrics["test"]["market"],
                               "v5_forecast": metrics["test"]["upset_priced"], "since": "2019"}

    args.output.mkdir(parents=True)
    with (args.output / "forecasts.jsonl").open("w") as stream:
        for f, z, b in zip(fights, own, both):
            if not np.isnan(z):
                row = {"fight_id": f["id"], "date": f["day"], "fighter_ids": f["ids"], "forecast": round(V.sigmoid(z), 6)}
                if not np.isnan(b):
                    row["with_market"] = round(V.sigmoid(b), 6)
                stream.write(json.dumps(row, separators=(",", ":")) + "\n")
    (args.output / "models.json.gz").write_bytes(gzip.compress(json.dumps(models, separators=(",", ":")).encode(), mtime=0))
    V.save_state(args.output, engine, {u: rows[1][-1] for u, rows in skills.items()})
    late = [f for f in fights if not f["reviewed"]]
    inputs = {"database_sha256": meta["database_sha256"],
              "rating_manifest_sha256": V.digest(args.rating_snapshot / "manifest.json"),
              "files": {str(p): V.digest(p) for p in (args.skills / "ratings.jsonl", args.market_odds / "odds.json", args.careers,
                                                      args.moneylines, *([args.results / "results.json"] if args.results else []))}}
    manifest = {"version": V.VERSION, "revision": V.REVISION, "latest_event": day[-1], "metrics": metrics, "inputs": inputs,
                "results_only": {"fights": len(late), "with_stats": sum(bool(f["stats"]) for f in late),
                                 "with_prices": sum(f["market"] is not None for f in late)},
                "models": {k: {n: m.get(n) for n in ("trained_on", "trained_through", "blend")} for k, m in models.items()},
                "evaluation_note": "Settings chosen on 2014-2018; 2019 onward scored once under outputs/model-ceiling-2026-12-23/PROTOCOL.md. "
                                   "The scored window ends November 7, 2026 and does not move.",
                "output_sha256": {n: V.digest(args.output / n) for n in ("forecasts.jsonl", "models.json.gz", "state.json.gz", "strengths.npz")},
                "tool": "src/upset/ratings/build_forecast_v6.py"}
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest


def main():
    current = json.loads(STATE.read_text()) if STATE.exists() else {}
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name, path in DEFAULTS.items():
        parser.add_argument("--" + name.replace("_", "-"), type=Path, default=Path(current.get(name) or path))
    parser.add_argument("--results", type=Path, default=Path(current["historical_results"]) if current.get("historical_results") else None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"{args.output} exists; write a new version instead.")
    manifest = build(args)
    print(json.dumps({k: manifest[k] for k in ("latest_event", "results_only", "models", "metrics")}, indent=1))


if __name__ == "__main__":
    main()
