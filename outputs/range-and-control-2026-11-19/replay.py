"""Fit the rule on 2010–18 and compare probabilities on the later record set.

Run with the project's Python from the repository root. Writes JSON to stdout.
"""

import json
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from upset.ratings.age_sensitivity import CARD, PREVIOUS, REFERENCE, read_lock
from upset.ratings.build_forecast_adjustment import digest, score
from upset.ratings.resume_research import DB, RATING, fit, json_lines, predict
from upset.ratings.situational_research import bootstrap
from upset.ratings.style_matchup_research import load


@dataclass
class Totals:
    seconds: int = 0
    net_distance: int = 0
    control: int = 0

    def add(self, own, opp):
        seconds = own.get("fight_duration_seconds")
        strikes = own.get("distance_landed"), opp.get("distance_landed")
        control = own.get("control_seconds")
        if (
            seconds
            and seconds > 0
            and None not in strikes
            and control is not None
            and 0 <= control <= seconds
        ):
            self.seconds += seconds
            self.net_distance += strikes[0] - strikes[1]
            self.control += control

    def summary(self):
        if self.seconds < 30 * 60:
            return None
        return {
            "minutes": self.seconds / 60,
            "distance_margin": 60 * self.net_distance / self.seconds,
            "control_share": self.control / self.seconds,
        }


def before(history, day):
    pos = bisect_left(history, day, key=lambda r: r[0])
    return history[pos - 1][1] if pos else None


def signals(a, b):
    if a is None or b is None:
        return {"edge": 0, "opponent_low_control": 0, "matchup": 0}
    difference = a["distance_margin"] - b["distance_margin"]
    edge = 0
    if difference >= 1 and a["distance_margin"] > 0:
        edge = 1
    if difference <= -1 and b["distance_margin"] > 0:
        edge = -1
    low_a, low_b = a["control_share"] < 0.2, b["control_share"] < 0.2
    return {
        "edge": edge,
        "opponent_low_control": int(low_b) - int(low_a),
        "matchup": edge * (low_b if edge == 1 else low_a),
    }


def replay():
    card = read_lock(CARD)
    manifest = json.loads((REFERENCE / "manifest.json").read_text())
    expected = {
        REFERENCE / "manifest.json": card["model"]["forecast_adjustment"][
            "manifest_sha256"
        ],
        REFERENCE / "forecasts.jsonl": manifest["output_sha256"]["forecasts.jsonl"],
        DB: manifest["inputs"]["database_sha256"],
        RATING / "forecasts.jsonl": manifest["inputs"]["history_sources"][
            str(RATING / "forecasts.jsonl")
        ],
    }
    if any(digest(p) != fingerprint for p, fingerprint in expected.items()):
        raise ValueError("Input differs from the locked release")
    fights, stats = load(DB)
    totals, histories = defaultdict(Totals), defaultdict(list)
    for fid, fight in sorted(
        fights.items(), key=lambda item: (item[1]["day"], item[0])
    ):
        a, b = fight["ids"]
        sides = stats.get(fid, {})
        if not a or not b or a not in sides or b not in sides:
            continue
        for uid, other in ((a, b), (b, a)):
            totals[uid].add(sides[uid], sides[other])
            histories[uid].append((fight["day"], totals[uid].summary()))
    forecast = {
        r["fight_id"]: r["forecast"] for r in json_lines(REFERENCE / "forecasts.jsonl")
    }
    rows = []
    for item in json_lines(RATING / "forecasts.jsonl"):
        day = item["event_date"]
        if day < "2010" or item["y"] is None or min(item["prior_decisive_bouts"]) < 1:
            continue
        features = signals(*(before(histories[u], day) for u in item["fighter_ids"]))
        rows.append(
            {
                "day": day,
                "base": forecast[item["fight_id"]],
                "diff": features,
                "y": item["y"],
            }
        )
    train = [r for r in rows if r["day"] < "2019"]
    test = [r for r in rows if r["day"] >= "2019"]
    # Only the rule-only model leaves all nonmatching probabilities exactly at 5.3.
    specs = {
        "rule_only": ["matchup"],
        "separate": ["edge", "opponent_low_control"],
        "combined": ["edge", "opponent_low_control", "matchup"],
    }
    weights = {k: fit(train, fields) for k, fields in specs.items()}
    for row in test:
        row.update({k: predict(row, w) for k, w in weights.items()})
    triggered = [r for r in test if r["diff"]["matchup"]]

    def oriented_mean(group, key):
        return sum(
            r[key] if r["diff"]["edge"] > 0 else 1 - r[key] for r in group
        ) / len(group)

    def interval(group, reference, candidate):
        return bootstrap(
            group,
            [r[reference] for r in group],
            [r[candidate] for r in group],
            draws=3000,
        )

    comparisons = {}
    for name, group in (
        ("all", test),
        ("matching", triggered),
        ("matching_2019_22", [r for r in triggered if r["day"] < "2023"]),
        ("matching_2023_on", [r for r in triggered if r["day"] >= "2023"]),
    ):
        comparisons[name] = {key: score(group, key) for key in ("base", *specs)}
        comparisons[name]["rule_vs_base_95pct"] = interval(group, "base", "rule_only")
        comparisons[name]["interaction_vs_separate_95pct"] = interval(
            group, "separate", "combined"
        )
        if name != "all":
            comparisons[name]["range_fighter"] = {
                key: oriented_mean(group, key) for key in ("y", "base", "rule_only")
            }
            comparisons[name]["range_fighter"]["wins"] = sum(
                r["y"] if r["diff"]["edge"] == 1 else 1 - r["y"] for r in group
            )
    examples = []
    for lock in (card, read_lock(PREVIOUS)):
        for bout in lock["picks"]:
            names = [f["name"] for f in bout["fighters"]]
            if lock is not card and "Stephen Thompson" not in names:
                continue
            history = [
                before(histories[f["id"]], lock["event"]["date"])
                for f in bout["fighters"]
            ]
            features = signals(*history)
            example = {
                "fighters": names,
                "cutoff": lock["event"]["date"],
                "profile": history,
                "diff": features,
            }
            if lock is card:
                example["base"] = bout["probabilities"][0]
                example["rule_only"] = predict(
                    {"base": example["base"], "diff": features}, weights["rule_only"]
                )
            examples.append(example)
    return {
        "generated_utc": datetime.now(UTC).isoformat(),
        "inputs": {str(p): h for p, h in expected.items()},
        "fit_bouts": len(train),
        "fit_matching": sum(bool(r["diff"]["matchup"]) for r in train),
        "weights": weights,
        "comparison": comparisons,
        "examples": examples,
    }


if __name__ == "__main__":
    print(json.dumps(replay(), indent=2))
