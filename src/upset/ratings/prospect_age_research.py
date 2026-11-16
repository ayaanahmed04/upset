"""Prospects against veterans, and a closer look at age (after UFC 334).

Questions from the UFC 334 review:
  * Young, unbeaten fighters early in their UFC run (Bilal Hasan, Ateba Gautier, Payton Talbott) were
    priced as near-certainties against experienced, middling UFC fighters and lost. Does the market,
    or UPSET, overrate that kind of favorite?
  * Age: the 5.2 forecast takes a straight-line amount off every year past 32. Is that too blunt for
    older fighters who are still winning and active (Stephen Thompson at 43)?

Part 1 is descriptive: actual win rates against the market and the 5.2 forecast in the spots described.
Part 2 is the usual test: each candidate is added to forecast 5.2, fit on 2010-2018 and scored once on
the 3,177-fight record set since 2019; it must have a 95% interval below zero and improve both halves.
"""

import argparse
import json
import math
import random
import sqlite3
from bisect import bisect_left
from collections import defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path

from upset.ratings import v5_adjustments_research as R
from upset.ratings.situational_research import HALVES, TEST_FROM, TRAIN, bootstrap, score

PROSPECT_MAX_FIGHTS = 2      # at most two earlier UFC fights
PROSPECT_MAX_AGE = 29
VETERAN_MIN_FIGHTS = 6


def load(database):
    births, history = {}, defaultdict(list)          # uid -> [(day, result)] result 1 win, 0 loss, None other
    with closing(sqlite3.connect(database)) as db:
        for uid, profile in db.execute("SELECT id,profile FROM fighters"):
            dob = (json.loads(profile or "{}") or {}).get("date_of_birth")
            try:
                births[uid] = date.fromisoformat(dob) if dob else None
            except ValueError:
                births[uid] = None
        for fid, day, payload in db.execute("SELECT id,event_date,payload FROM fights ORDER BY event_date,id"):
            p = json.loads(payload)
            res = p.get("reviewed_result") or p
            names = [p["fighter_1_name"], p["fighter_2_name"]]
            winner = res.get("winner_name")
            for i, key in enumerate(("upset_fighter_1_id", "upset_fighter_2_id")):
                uid = p.get(key)
                if uid:
                    out = None if winner not in names else (1 if names.index(winner) == i else 0)
                    history[uid].append((day, out))
    return births, history


def side(uid, day, births, history):
    rows = history.get(uid, [])
    prior = rows[:bisect_left(rows, (day, -1))]
    prior = [r for r in prior if r[0] < day]
    wins = sum(r[1] == 1 for r in prior)
    losses = sum(r[1] == 0 for r in prior)
    born = births.get(uid)
    last = prior[-1] if prior else None
    return {"fights": len(prior), "wins": wins, "losses": losses,
            "age": (date.fromisoformat(day) - born).days / 365.25 if born else None,
            "won_last": bool(last and last[1] == 1), "last_two_won": len(prior) >= 2 and prior[-1][1] == 1 and prior[-2][1] == 1,
            "layoff": (date.fromisoformat(day) - date.fromisoformat(last[0])).days / 365.25 if last else None}


def prospect(s):
    return s["fights"] <= PROSPECT_MAX_FIGHTS and s["losses"] == 0 and s["age"] is not None and s["age"] <= PROSPECT_MAX_AGE


def veteran(s):
    return s["fights"] >= VETERAN_MIN_FIGHTS


def build(database, rating, adjustment, odds_path):
    births, history = load(database)
    forecasts = {json.loads(l)["fight_id"]: json.loads(l) for l in open(Path(rating) / "forecasts.jsonl")}
    adjusted = {json.loads(l)["fight_id"]: json.loads(l)["forecast"] for l in open(Path(adjustment) / "forecasts.jsonl")}
    odds = json.loads(Path(odds_path).read_text())
    records = []
    for fid, item in forecasts.items():
        if item["y"] is None or fid not in adjusted or item["event_date"] < TRAIN[0]:
            continue
        ids, day = item["fighter_ids"], item["event_date"]
        m = odds.get(fid)
        market = None
        if m and set(m["fighter_ids"]) == set(ids):
            market = m["probability_a"] if m["fighter_ids"][0] == ids[0] else 1 - m["probability_a"]
        records.append({"fid": fid, "day": day, "y": item["y"], "p": adjusted[fid], "m": market,
                        "eligible": min(item["prior_decisive_bouts"]) >= 1,
                        "sides": [side(u, day, births, history) for u in ids]})
    records.sort(key=lambda r: (r["day"], r["fid"]))
    return records


def oriented(records, chooser):
    """Rows seen from the side picked by chooser(a, b) -> 0, 1 or None: (won, market chance, 5.2 chance, record)."""
    out = []
    for r in records:
        k = chooser(*r["sides"])
        if k is None:
            continue
        won = r["y"] if k == 0 else 1 - r["y"]
        flip = lambda q: None if q is None else (q if k == 0 else 1 - q)
        out.append((won, flip(r["m"]), flip(r["p"]), r))
    return out


def interval(rows, value, draws=1000, seed=5):
    rng = random.Random(seed)
    means = sorted(sum(value(rng.choice(rows)) for _ in rows) / len(rows) for _ in range(draws))
    return [round(means[int(.025 * draws)], 3), round(means[int(.975 * draws)], 3)]


def describe(rows):
    priced = [x for x in rows if x[1] is not None]
    out = {"bouts": len(rows), "won": round(sum(x[0] for x in rows) / max(len(rows), 1), 3),
           "upset_52_said": round(sum(x[2] for x in rows) / max(len(rows), 1), 3)}
    if priced:
        out.update(priced_bouts=len(priced), won_when_priced=round(sum(x[0] for x in priced) / len(priced), 3),
                   market_said=round(sum(x[1] for x in priced) / len(priced), 3),
                   won_minus_market_95pct=interval(priced, lambda x: x[0] - x[1]))
    return out


def features(r, spec):
    a, b = r["sides"]
    x = [R.logit(r["p"])]
    over = lambda s: max((s["age"] or 32) - 32, 0)
    if "prospect_vs_vet" in spec:
        x.append(float(prospect(a) and veteran(b)) - float(prospect(b) and veteran(a)))
    if "experience" in spec:
        x.append(math.log1p(a["fights"]) - math.log1p(b["fights"]))
    if "age_squared" in spec:
        x.append(over(a) ** 2 / 10 - over(b) ** 2 / 10)
    if "age_on_a_roll" in spec:            # a different age slope for fighters coming off two wins
        x.append(over(a) * a["last_two_won"] - over(b) * b["last_two_won"])
    if "age_inactive" in spec:             # age hurts more after a long layoff
        g = lambda s: over(s) * min(max((s["layoff"] or 0) - 1, 0), 3)
        x.append(g(a) - g(b))
    if "age_gap_15" in spec:               # big age gaps only (five-plus years)
        g = (a["age"] or 30) - (b["age"] or 30)
        x.append(math.copysign(max(abs(g) - 5, 0), g))
    return x


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--rating-snapshot", type=Path, required=True)
    parser.add_argument("--forecast-adjustment", type=Path, required=True)
    parser.add_argument("--market-odds", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit(f"{args.output} exists; write a new version instead.")
    records = build(args.database, args.rating_snapshot, args.forecast_adjustment, args.market_odds / "odds.json")
    since = [r for r in records if r["day"] >= "2015-01-01"]

    def pv(a, b):
        return 0 if prospect(a) and veteran(b) else 1 if prospect(b) and veteran(a) else None

    report = {"definitions": {"prospect": f"{PROSPECT_MAX_FIGHTS} or fewer earlier UFC fights, no UFC losses, age {PROSPECT_MAX_AGE} or under",
                              "veteran": f"{VETERAN_MIN_FIGHTS}+ earlier UFC fights"},
              "part1": {}}
    rows = oriented(since, pv)
    report["part1"]["prospect_vs_veteran_since_2015"] = describe(rows)
    report["part1"]["prospect_favored_75pct_plus_by_market"] = describe([x for x in rows if x[1] is not None and x[1] >= .75])
    report["part1"]["prospect_favored_60_75pct_by_market"] = describe([x for x in rows if x[1] is not None and .6 <= x[1] < .75])
    heavy = oriented(since, lambda a, b: None)  # placeholder to keep the shape obvious
    fav = []
    for r in since:
        if r["m"] is None:
            continue
        k = 0 if r["m"] >= .5 else 1
        fav.append(((r["y"] if k == 0 else 1 - r["y"]), (r["m"] if k == 0 else 1 - r["m"]), (r["p"] if k == 0 else 1 - r["p"]), r))
    report["part1"]["every_market_favorite_75pct_plus"] = describe([x for x in fav if x[1] >= .75])
    report["part1"]["every_market_favorite_85pct_plus"] = describe([x for x in fav if x[1] >= .85])
    older = lambda lo, hi: oriented(since, lambda a, b: 0 if (a["age"] or 0) >= lo and (a["age"] or 0) < hi and (b["age"] or 99) < lo else
                                    1 if (b["age"] or 0) >= lo and (b["age"] or 0) < hi and (a["age"] or 99) < lo else None)
    report["part1"]["older_fighter_35_to_38"] = describe(older(35, 38))
    report["part1"]["older_fighter_38_plus"] = describe(older(38, 60))
    old_roll = [x for x in older(35, 60) if x[3]["sides"][0 if x[3]["sides"][0]["age"] and x[3]["sides"][0]["age"] >= 35 else 1]["last_two_won"]]
    report["part1"]["older_fighter_35_plus_coming_off_two_wins"] = describe(old_roll)

    train = [r for r in records if TRAIN[0] <= r["day"] <= TRAIN[1] and r["eligible"]]
    test = [r for r in records if r["day"] >= TEST_FROM and r["eligible"]]

    def fit_predict(spec):
        w = R.fit(R.symmetric([(features(r, spec), r["y"]) for r in train]))
        return w, [R.sigmoid(sum(a * b for a, b in zip(w, features(r, spec)))) for r in test]
    _, base = fit_predict({})
    halves = {name: [i for i, r in enumerate(test) if lo <= r["day"] <= hi] for name, lo, hi in HALVES}
    report["part2"] = {"base": score(test, base)}
    for name in ("prospect_vs_vet", "experience", "age_squared", "age_on_a_roll", "age_inactive", "age_gap_15"):
        w, probs = fit_predict({name: 1})
        entry = {"weights": [round(v, 4) for v in w], **score(test, probs), "change_95pct": bootstrap(test, base, probs),
                 "change_by_half": {h: round(score([test[i] for i in idx], [probs[i] for i in idx])["log_loss"]
                                             - score([test[i] for i in idx], [base[i] for i in idx])["log_loss"], 4)
                                    for h, idx in halves.items()}}
        entry["passes"] = entry["change_95pct"][1] < 0 and all(v < 0 for v in entry["change_by_half"].values())
        report["part2"][name] = entry
    args.output.mkdir(parents=True)
    (args.output / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
