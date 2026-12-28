"""Compare age rules against 5.3 with every other forecast term held fixed.

Run from the project root with --output <new folder>. Choose a challenger on
2019–22, then assess that one rule on 2023 onward. All settings are fixed.
"""
import argparse
import json
import sqlite3
from bisect import bisect_left
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from upset.ratings import round_research, serving_v5
from upset.ratings.build_forecast_adjustment import digest, score
from upset.ratings.forecast_adjust import ForecastAdjustment
from upset.ratings.resume_research import ARCHIVE, BRIDGE, DB, RATING, ROOT, json_lines
from upset.ratings.situational_research import bootstrap
from upset.ratings.v5_adjustments_research import logit, sigmoid

REFERENCE = ROOT / "forecast_adjustment_2026_11_19_v1"
CARD = Path("outputs/forecast-review-2026-11-19/ufc-fight-night-november-21-2026/picks.json")
PREVIOUS = Path("data/published/picks/ufc-334-r2/picks.json")
RULES = ("quarter_less", "half", "taper_after_38", "cap_at_40", "sustained_pace", "personal_pace")


def read_lock(path):
    fingerprint = json.loads(path.with_name("manifest.json").read_text())["picks_sha256"]
    if digest(path) != fingerprint:
        raise ValueError(f"Lock fingerprint differs: {path}")
    return json.loads(path.read_text())


def pace_history():
    fights, totals = round_research.load_fights(DB)
    staged, _, conflicts = round_research.load_rounds(BRIDGE, ARCHIVE, fights)
    verified, _ = round_research.audit(staged, totals, fights, conflicts)
    histories = defaultdict(list)
    for fid, fight in sorted(fights.items(), key=lambda item: (item[1]["day"], item[0])):
        lines = (round_research.round_lines(fight, verified[fid])
                 if fid in verified and fight["day"] >= round_research.ROUND_RULES_FROM else [])
        for i, uid in enumerate(fight["ids"]):
            attempts = None
            if len(lines) >= 2 and all(line["minutes"] == 5 for line in lines[:2]):
                values = [line["rows"][i].get("sig_strikes_attempted") for line in lines[:2]]
                if None not in values:
                    attempts = values
            histories[uid].append((fight["day"], attempts))
    return histories


def pace_before(history, day):
    stop = bisect_left(history, day, key=lambda r: r[0])
    cutoff = (date.fromisoformat(day) - timedelta(days=730)).isoformat()
    recent = [pair for d, pair in history[max(0, stop-3):stop] if d >= cutoff and pair is not None]
    older = [pair for _, pair in history[max(0, stop-6):max(0, stop-3)] if pair is not None]
    if len(recent) < 2:
        return {"n": len(recent), "sustained": False, "personal": False}
    first, second = [sum(v) / (5*len(recent)) for v in zip(*recent)]
    reference = sum(pair[1] for pair in older) / (5*len(older)) if len(older) >= 2 else None
    return {"n": len(recent), "first": first, "second": second, "earlier_second": reference,
            "sustained": second >= max(first, 6),
            "personal": reference is not None and reference > 0 and second >= reference}


def scenarios(model, histories, ids, day, division, p53):
    ages = [model.age(u, day) for u in ids]
    years = [max(0, (age or model.pivot) - model.pivot) for age in ages]
    slope = model.w["age_heavy" if model.heavy(*ids, day, division) else "age_light"]
    age_term = slope * (years[0] - years[1])
    older = None if None in ages or ages[0] == ages[1] else int(ages[1] > ages[0])
    pace = pace_before(histories.get(ids[older], []), day) if older is not None else {}
    def tilt(term):
        return sigmoid(logit(p53) - age_term + term)
    def taper(n):
        return min(n, 6) + .5*max(0, n-6)   # half the usual slope after age 38
    return {"ages": ages, "older": older, "pace": pace, "base": p53,
            "no_direct_age": tilt(0), "quarter_less": tilt(.75*age_term), "half": tilt(.5*age_term),
            "taper_after_38": tilt(slope*(taper(years[0])-taper(years[1]))),
            "cap_at_40": tilt(slope*(min(years[0], 8)-min(years[1], 8))),
            "sustained_pace": tilt(.5*age_term) if pace.get("sustained") else p53,
            "personal_pace": tilt(.5*age_term) if pace.get("personal") else p53}


def evaluate(rows):
    windows = {"selection_2019_22": [r for r in rows if r["day"] < "2023"],
               "confirmation_2023_on": [r for r in rows if r["day"] >= "2023"],
               "2023_24": [r for r in rows if "2023" <= r["day"] < "2025"],
               "2025_on": [r for r in rows if r["day"] >= "2025"], "all": rows}
    metrics = {name: {k: score(part, k) for k in ("base", *RULES, "no_direct_age")}
               for name, part in windows.items()}
    selected = min(RULES, key=lambda k: metrics["selection_2019_22"][k]["log_loss"])
    confirmation = windows["confirmation_2023_on"]
    ci = bootstrap(confirmation, [r["base"] for r in confirmation], [r[selected] for r in confirmation], draws=3000)
    passes = ci[1] < 0 and all(metrics[k][selected]["log_loss"] < metrics[k]["base"]["log_loss"]
                               for k in ("selection_2019_22", "2023_24", "2025_on"))
    cohorts = {}
    for tag, minimum, flag in (("38plus", 38, None), ("40plus", 40, None),
                                ("38plus_sustained", 38, "sustained"), ("38plus_personal", 38, "personal")):
        part = []
        for row in rows:
            k = row["older"]
            if k is None or row["ages"][k] < minimum or (flag and not row["pace"][flag]):
                continue
            keys = ("y", "base", "half", "sustained_pace", "personal_pace")
            part.append({f: row[f] if k == 0 else 1-row[f] for f in keys})
        if part:
            cohorts[tag] = {"bouts": len(part), "wins": sum(r["y"] for r in part),
                            "means": {f: sum(r[f] for r in part)/len(part) for f in part[0]},
                            "scores": {f: score(part, f) for f in part[0] if f != "y"}}
    return {"metrics": metrics, "selected": selected, "confirmation_loss_delta_95pct": ci,
            "passes": passes, "calibration_of_older_side": cohorts}


def examples(model, histories, card):
    snapshot = serving_v5.load_snapshot(ROOT / card["model"]["snapshot"], DB)
    model.apply(snapshot)
    examples = {}
    for label, lock in (("next_card", card), ("thompson_radtke", read_lock(PREVIOUS))):
        day = lock["event"]["date"]
        examples[label] = []
        for bout in lock["picks"]:
            names = [f["name"] for f in bout["fighters"]]
            if label == "thompson_radtke" and names != ["Stephen Thompson", "Charles Radtke"]:
                continue
            ids = [f["id"] for f in bout["fighters"]]
            pair = []
            for uid in ids:
                cutoff = min(day, snapshot.metadata["before_exclusive"])
                estimate = snapshot.estimate(DB, {"id": uid, "before": cutoff, "window": 0})
                estimate["before"] = day
                pair.append(estimate)
            p = snapshot.matchup(*pair, division=bout["division"])["probabilities"][0]
            if label == "next_card" and abs(bout["probabilities"][0]-p) > .000051:
                raise ValueError(f"Cannot reproduce frozen 5.3 pick: {names}")
            examples[label].append({"fighters": names, "date": day, "locked_first": bout["probabilities"][0],
                                    **scenarios(model, histories, ids, day, bout["division"], p)})
    return examples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    out = parser.parse_args().output
    if out.exists():
        parser.error("Choose a new directory.")
    card = read_lock(CARD)
    if digest(REFERENCE / "manifest.json") != card["model"]["forecast_adjustment"]["manifest_sha256"]:
        raise ValueError("The reference model differs from the locked 5.3 forecast.")
    model = ForecastAdjustment(REFERENCE, DB, RATING)
    sources = model.manifest["inputs"]["history_sources"]
    for path in (DB, BRIDGE / "bout_matches.jsonl", BRIDGE / "round_stats_staged.jsonl",
                 ARCHIVE / "rounds_staged.jsonl", RATING / "forecasts.jsonl"):
        if digest(path) != sources[str(path)]:
            raise ValueError(f"Source changed: {path}")
    histories = pace_history()
    with closing(sqlite3.connect(DB)) as db:
        divisions = {fid: json.loads(payload).get("weight_class") for fid, payload in db.execute("SELECT id,payload FROM fights")}
    rows = []
    for r in json_lines(RATING / "forecasts.jsonl"):
        day, fid = r["event_date"], r["fight_id"]
        if day >= "2019" and r["y"] is not None and min(r["prior_decisive_bouts"]) >= 1:
            rows.append({"day": day, "y": r["y"], **scenarios(model, histories, r["fighter_ids"], day, divisions[fid], model.adjusted[fid])})
    report = evaluate(rows)
    report.update(examples=examples(model, histories, card), baseline_manifest_sha256=digest(REFERENCE / "manifest.json"))
    out.mkdir(parents=True)
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({k:report[k] for k in ("selected", "passes", "confirmation_loss_delta_95pct")}))
    for part, scores in report["metrics"].items():
        print(part, {k:s["log_loss"] for k,s in scores.items()})
    print(json.dumps(report["calibration_of_older_side"]))
    print(json.dumps(report["examples"]["thompson_radtke"]))


if __name__ == "__main__":
    main()
