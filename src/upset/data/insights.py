"""Insights pages: Judges' corner, Prospect watch and Age curves.

Judges' corner. For every UFC decision with round data, the learned round scoring
(upset.ratings.round_scoring) gives each round's chance of going to each fighter. Combining the rounds
gives the "robbery meter": how often the stats would hand the decision to the fighter who lost. The
judges' own totals are shown wherever they are known (Cito scorecards, and official results files).

Prospect watch. Unbeaten UFC fighters early in their run (1-3 UFC fights, 30 or younger, fought in the
last 15 months), with their latest UPSET rating, and how fighters like them have done against the market.

Age curves. Win rate by age in every division since 2005, and how often the older fighter wins by age gap.
Fighters still competing at 38 are the ones good enough to stay, so the old end flatters age.

    python -m upset.data.insights --database ... --bridge ... --current ... --archive data/raw/cito_archive/cards \
        --scoring data/processed/round_scoring_2026_11_14_v1 --rating-snapshot ... --forecast-adjustment ... \
        --market-odds ... --event-names ... --output data/published/insights/insights_<date>_vN
"""

import argparse
import glob
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from upset.ratings import round_research as RR
from upset.ratings import round_scoring

VERSION = "insights_v1"
LIST = 30
DIVISIONS = ["Flyweight", "Bantamweight", "Featherweight", "Lightweight", "Welterweight", "Middleweight",
             "Light Heavyweight", "Heavyweight"]
AGE_BUCKETS = [(0, 24, "Under 24"), (24, 26, "24-25"), (26, 28, "26-27"), (28, 30, "28-29"), (30, 32, "30-31"),
               (32, 34, "32-33"), (34, 36, "34-35"), (36, 38, "36-37"), (38, 99, "38+")]
GAP_BUCKETS = [(0, 2, "0-1 years"), (2, 4, "2-3 years"), (4, 6, "4-5 years"), (6, 8, "6-7 years"), (8, 99, "8+ years")]


def division_group(weight_class):
    text = (weight_class or "").lower()
    if "women" in text:
        return "Women"
    if "light heavyweight" in text:
        return "Light Heavyweight"
    return next((d for d in DIVISIONS if d.lower() in text), None)


def majority(chances):
    """P(the fighter wins more rounds than the opponent), rounds independent."""
    dist = [1.0]
    for p in chances:
        dist = [a * (1 - p) + b * p for a, b in zip(dist + [0.0], [0.0] + dist)]
    n = len(chances)
    more = sum(q for k, q in enumerate(dist) if 2 * k > n)
    tie = sum(q for k, q in enumerate(dist) if 2 * k == n)
    return more, tie


def load_fights(database):
    with closing(sqlite3.connect(database)) as db:
        names = dict(db.execute("SELECT id,name FROM fighters"))
        births = {}
        for uid, profile in db.execute("SELECT id,profile FROM fighters"):
            dob = (json.loads(profile or "{}") or {}).get("date_of_birth")
            try:
                births[uid] = date.fromisoformat(dob) if dob else None
            except ValueError:
                births[uid] = None
        fights = []
        for fid, day, payload in db.execute("SELECT id,event_date,payload FROM fights ORDER BY event_date,id"):
            p = json.loads(payload)
            res = p.get("reviewed_result") or p
            pair = [p["fighter_1_name"], p["fighter_2_name"]]
            win = res.get("winner_name")
            fights.append({"id": fid, "day": day, "ids": [p.get("upset_fighter_1_id"), p.get("upset_fighter_2_id")],
                           "winner": pair.index(win) if win in pair else None, "method": res.get("result_method") or "",
                           "weight_class": p.get("weight_class") or ""})
    return names, births, fights


def judge_cards(bridge, archive, good, fights_by_id):
    """fight id -> list of [corner A score, corner B score] from Cito's archived scorecards."""
    link = {}
    for line in open(Path(bridge) / "round_stats_staged.jsonl"):
        r = json.loads(line)
        fid = RR.KAGGLE + (r.get("candidate_historical_bout_id") or "")
        if fid not in good:
            continue
        uid = r.get("reviewed_upset_fighter_id") or r.get("proposed_upset_fighter_id")
        if uid in fights_by_id[fid]["ids"]:
            link.setdefault(r["source_bout_id"], (fid, {}))[1][r["source_fighter_slug"]] = uid
    cards = {}
    for path in glob.glob(str(Path(archive) / "*" / "bouts.json")):
        for bout in json.load(open(path))["response"]["data"]:
            if not bout.get("scorecards") or bout["id"] not in link:
                continue
            fid, slugs = link[bout["id"]]
            for card in bout["scorecards"]:
                score = {slugs.get(x["fighterSlug"]): x["score"] for x in card["scores"]}
                if set(score) == set(fights_by_id[fid]["ids"]):
                    cards.setdefault(fid, []).append([score[u] for u in fights_by_id[fid]["ids"]])
    return cards


def judges_corner(database, bridge, current, archive, scoring, names, fights, event_names, official_files):
    weights, model = round_scoring.load(scoring)
    rf, stats = RR.load_fights(database)
    rounds, _, conflicts = RR.load_rounds(Path(bridge), Path(current), rf)
    good, _ = RR.audit(rounds, stats, rf, conflicts)
    by_id = {f["id"]: f for f in fights}
    cards = judge_cards(bridge, archive, good, by_id)
    items = []
    for fid, by in good.items():
        f = by_id.get(fid)
        if f is None or f["winner"] is None or not f["method"].startswith("Decision") or f["day"] < "2005-01-01":
            continue
        lines = RR.round_lines(rf[fid], by)
        if len(lines) < 3 or not all(l["full"] for l in lines):
            continue
        w = f["winner"]
        chances = [round_scoring.probability(l["rows"][w], l["rows"][1 - w], weights) for l in lines]
        more, tie = majority(chances)
        loser_more = max(0.0, 1 - more - tie)
        event = event_names.get(fid) or {}
        items.append({"id": fid, "date": f["day"], "event": event.get("title"), "event_slug": event.get("slug"),
                      "winner": {"id": f["ids"][w], "name": names.get(f["ids"][w])},
                      "loser": {"id": f["ids"][1 - w], "name": names.get(f["ids"][1 - w])},
                      "method": f["method"].replace("Decision - ", ""),
                      "cards": ["{}-{}".format(c[w], c[1 - w]) for c in cards.get(fid, [])],
                      "rounds": [round(100 * p) for p in chances],
                      "expected_rounds": round(sum(chances), 1), "robbery": round(100 * loser_more)})
    # Cards known only from official results (statistics not imported yet): judges' totals, no meter.
    for path in official_files:
        for event in json.loads(Path(path).read_text())["events"]:
            for bout in event["bouts"]:
                if not bout["method"].startswith("Decision") or not bout.get("scorecards") or bout.get("winner_id") is None:
                    continue
                w = [f["id"] for f in bout["fighters"]].index(bout["winner_id"])
                cards_ = []
                for c in bout["scorecards"]:
                    a, b = (int(x) for x in c.split("-"))
                    cards_.append(f"{a}-{b}" if w == 0 else f"{b}-{a}")      # winner's score first
                items.append({"id": bout["id"], "date": event["date"], "event": event.get("name") + (": " + event["headline"] if event.get("headline") else ""),
                              "event_slug": event["slug"], "winner": {"id": bout["winner_id"], "name": bout["fighters"][w]["name"]},
                              "loser": {"id": bout["fighters"][1 - w]["id"], "name": bout["fighters"][1 - w]["name"]},
                              "method": bout["method"].replace("Decision - ", ""), "cards": cards_, "rounds": None,
                              "expected_rounds": None, "robbery": None, "stats_pending": True})
                if bout.get("scoring_estimate"):
                    chances = bout["scoring_estimate"]["probabilities"]
                    more, tie = majority(chances)
                    items[-1].update(rounds=[round(100 * p) for p in chances],
                                     expected_rounds=round(sum(chances), 1),
                                     robbery=round(100 * max(0, 1 - more - tie)), stats_pending=False)
    metered = [i for i in items if i["robbery"] is not None]
    since = [i for i in metered if i["date"] >= "2015-01-01"]
    split = [i for i in metered if i["method"] == "Split"]
    return {"decisions": len(metered), "stats_favored_loser": sum(i["robbery"] > 50 for i in metered),
            "split_decisions": len(split), "split_stats_favored_loser": sum(i["robbery"] > 50 for i in split),
            "disputed": sorted(since, key=lambda i: (-i["robbery"], i["date"]))[:LIST],
            "latest": sorted((i for i in items if i["cards"]), key=lambda i: (i["date"], i["id"]), reverse=True)[:LIST],
            "model": {k: model[k] for k in ("trained_on", "two_real_judges_same_count")} |
                     {"same_count_as_judge": model["out_of_sample"]["learned_score"]["all"]["same_round_count_as_judge"],
                      "picks_official_winner": model["out_of_sample"]["learned_score"]["all"]["picks_official_winner"]}}


def official_history(official_files):
    """uid -> [(date, outcome)] from results-only cards (recent cards whose stats are not imported yet)."""
    out = defaultdict(list)
    for path in official_files:
        for event in json.loads(Path(path).read_text())["events"]:
            for bout in event["bouts"]:
                for f in bout["fighters"]:
                    other = next(x for x in bout["fighters"] if x["id"] != f["id"])
                    outcome = bout.get("result", "draw") if bout.get("winner_id") is None else "win" if bout["winner_id"] == f["id"] else "loss"
                    out[f["id"]].append((event["date"], outcome, other["id"]))
    return out


def prospects(names, births, fights, ratings, official, schedule, today, history_stats):
    record = defaultdict(list)            # uid -> [(date, outcome, opponent)]
    division = {}
    for f in fights:
        for i, uid in enumerate(f["ids"]):
            if not uid:
                continue
            outcome = "nc" if f["winner"] is None else "win" if f["winner"] == i else "loss"
            record[uid].append((f["day"], outcome, f["ids"][1 - i]))
            if division_group(f["weight_class"]):
                division[uid] = division_group(f["weight_class"]).replace("Women", "Women's")
    for uid, rows in official.items():
        record[uid].extend(rows)
    booked = {}
    for bout in schedule.get("bouts", []):
        for i, name in enumerate(bout["fighters"]):
            booked[name] = {"opponent": bout["fighters"][1 - i], "card": schedule.get("headline"), "date": schedule.get("date"),
                            "slug": schedule.get("slug")}
    recent = (date.fromisoformat(today) - timedelta(days=455)).isoformat()
    out = []
    for uid, rows in record.items():
        rows.sort()
        wins = sum(o == "win" for _, o, _ in rows)
        losses = sum(o == "loss" for _, o, _ in rows)
        born = births.get(uid)
        if not 1 <= len(rows) <= 3 or losses or not wins or born is None or rows[-1][0] < recent:
            continue
        age = (date.fromisoformat(today) - born).days / 365.25
        if age >= 31:
            continue
        rating = ratings.get(uid) or {}
        out.append({"id": uid, "name": names.get(uid), "division": division.get(uid), "age": int(age),
                    "ufc_record": f"{wins}-0" + (f" ({len(rows) - wins} NC/draw)" if len(rows) > wins else ""),
                    "beat": [names.get(o) for _, r, o in rows if r == "win"][::-1], "last_fight": rows[-1][0],
                    "rating": rating.get("score"), "tier": rating.get("tier"), "provisional": rating.get("provisional"),
                    "next": booked.get(names.get(uid))})
    out.sort(key=lambda p: (-(p["rating"] or 0), p["name"] or ""))
    return {"fighters": out, "history": history_stats,
            "definition": "Unbeaten in the UFC with 1-3 UFC fights, 30 or younger, and fought in the last 15 months."}


def age_curves(births, fights):
    table = defaultdict(lambda: [[0, 0] for _ in AGE_BUCKETS])
    gaps = defaultdict(lambda: [[0, 0] for _ in GAP_BUCKETS])
    for f in fights:
        if f["day"] < "2005-01-01" or f["winner"] is None or not all(f["ids"]):
            continue
        group = division_group(f["weight_class"])
        ages = []
        for uid in f["ids"]:
            born = births.get(uid)
            ages.append(None if born is None else (date.fromisoformat(f["day"]) - born).days / 365.25)
        if None in ages:
            continue
        for i, age in enumerate(ages):
            k = next(j for j, (lo, hi, _) in enumerate(AGE_BUCKETS) if lo <= age < hi)
            for key in ("All", group):
                if key:
                    table[key][k][0] += f["winner"] == i
                    table[key][k][1] += 1
        gap = abs(ages[0] - ages[1])
        older = 0 if ages[0] > ages[1] else 1
        k = next(j for j, (lo, hi, _) in enumerate(GAP_BUCKETS) if lo <= gap < hi)
        for key in ("All", group):
            if key:
                gaps[key][k][0] += f["winner"] == older
                gaps[key][k][1] += 1
    order = ["All"] + DIVISIONS + ["Women"]
    return {"buckets": [b[2] for b in AGE_BUCKETS], "gap_buckets": [b[2] for b in GAP_BUCKETS],
            "divisions": [{"name": d, "win_rate": [round(w / n, 4) if n else None for w, n in table[d]], "fights": [n for _, n in table[d]],
                           "older_win_rate": [round(w / n, 4) if n else None for w, n in gaps[d]], "gap_fights": [n for _, n in gaps[d]]}
                          for d in order if d in table],
            "since": "2005-01-01"}


def history_stats(database, rating, adjustment, odds):
    from upset.ratings import prospect_age_research as P
    records = [r for r in P.build(database, rating, adjustment, Path(odds) / "odds.json") if r["day"] >= "2015-01-01"]
    pv = lambda a, b: 0 if P.prospect(a) and P.veteran(b) else 1 if P.prospect(b) and P.veteran(a) else None
    rows = P.oriented(records, pv)
    old = P.oriented(records, lambda a, b: 0 if (a["age"] or 0) >= 38 and (b["age"] or 99) < 38 else
                     1 if (b["age"] or 0) >= 38 and (a["age"] or 99) < 38 else None)
    return {"prospect_vs_veteran": P.describe(rows),
            "prospect_big_favorite": P.describe([x for x in rows if x[1] is not None and x[1] >= .75]),
            "older_38_plus": P.describe(old)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("database", "bridge", "current", "archive", "scoring", "rating-snapshot", "forecast-adjustment",
                 "market-odds", "event-names", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--events-file", type=Path, default=Path("src/upset/web/research_events.json"))
    parser.add_argument("--today", default=date.today().isoformat())
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit(f"{args.output} exists; write a new version instead.")
    names, births, fights = load_fights(args.database)
    official_files = sorted(glob.glob("data/mappings/*_official_results.json"))
    official = official_history(official_files)
    ratings = {}
    for line in open(args.rating_snapshot / "ratings.jsonl"):
        r = json.loads(line)
        if r["fighter_id"] not in ratings or r["event_date"] >= ratings[r["fighter_id"]]["event_date"]:
            ratings[r["fighter_id"]] = r
    event_names = json.loads((args.event_names / "event_names.json").read_text())
    schedule = json.loads(args.events_file.read_text())["scheduled"]
    age_fights = list(fights)
    for path in official_files:
        for event in json.loads(Path(path).read_text())["events"]:
            if event.get("kind") != "recent":
                continue
            for bout in event["bouts"]:
                ids = [side["id"] for side in bout["fighters"]]
                if bout.get("winner_id") in ids:
                    age_fights.append({"day": event["date"], "ids": ids,
                                       "winner": ids.index(bout["winner_id"]), "weight_class": bout.get("division")})
    data = {"version": VERSION, "built": args.today,
            "judges": judges_corner(args.database, args.bridge, args.current, args.archive, args.scoring, names, fights,
                                    event_names, official_files),
            "prospects": prospects(names, births, fights, ratings, official, schedule, args.today,
                                   history_stats(args.database, args.rating_snapshot, args.forecast_adjustment, args.market_odds)),
            "ages": age_curves(births, age_fights)}
    args.output.mkdir(parents=True)
    body = json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n"
    (args.output / "insights.json").write_text(body)
    (args.output / "manifest.json").write_text(json.dumps({
        "version": VERSION, "database_sha256": hashlib.sha256(args.database.read_bytes()).hexdigest(),
        "output_sha256": {"insights.json": hashlib.sha256(body.encode()).hexdigest()},
        "tool": "src/upset/data/insights.py"}, indent=1) + "\n")
    j = data["judges"]
    print(json.dumps({"decisions": j["decisions"], "stats_favored_loser": j["stats_favored_loser"],
                      "split": [j["split_decisions"], j["split_stats_favored_loser"]],
                      "prospects": len(data["prospects"]["fighters"]),
                      "age_divisions": len(data["ages"]["divisions"])}, indent=1))


if __name__ == "__main__":
    main()
