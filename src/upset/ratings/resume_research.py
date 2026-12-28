"""Replay résumé and wrestling workload signals against the locked 5.2 model.

Run from the project root: python -m upset.ratings.resume_research --output <new folder>.
Inputs are pinned to the reviewed release used to fit 5.2. Evaluation and historical
feature rows are saved together so the live meter can use the very same date cutoffs.
"""
import argparse
import json
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from upset.ratings import round_research as rounds
from upset.ratings.build_forecast_adjustment import digest, score
from upset.ratings.situational_research import bootstrap
from upset.ratings.v5_adjustments_research import logit, sigmoid

ROOT = Path("data/processed")
BASE = ROOT / "forecast_adjustment_2026_11_12_v1"
RATING = ROOT / "overall_rating_v5_1_2026_11_10_reviewed_v3"
DB = ROOT / "research_2026_11_10_reviewed_v3/upset.sqlite"
ODDS = ROOT / "market_odds_2026_11_10_v3/odds.json"
BRIDGE = ROOT / "cito_archive_bridge_v2"
ARCHIVE = ROOT / "cito_current_2026_11_10_reviewed_v3"
RESUME = ("opposition", "quality_results")
PRICES = ("prior_market",)
PACE = ("pace_after_wrestling",)
WINDOWS = {"train": ("2010", "2019"), "test": ("2019", "9999"), "recent": ("2025", "9999"),
           "2019–22": ("2019", "2023"), "2023–24": ("2023", "2025")}


def json_lines(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def wrestling_pairs(lines, side):
    """Compare adjacent full five-minute rounds in the same fight, after this corner wrestled."""
    pairs = Counter()
    for first, following in zip(lines, lines[1:]):
        if first["minutes"] != 5 or following["minutes"] != 5:
            continue
        own, after = first["rows"][side], following["rows"][side]
        attempts, landed, control = (own.get(k) for k in
                                     ("takedowns_attempted", "takedowns_landed", "control_seconds"))
        failed = attempts - landed if attempts is not None and landed is not None else 0
        if failed < 2 and (control or 0) < 90:
            continue
        before_count, after_count = own.get("sig_strikes_attempted"), after.get("sig_strikes_attempted")
        if before_count is not None and after_count is not None:
            pairs.update(pairs=1, before=before_count, after=after_count)
    return pairs


def summarize(state):
    return {
        "opposition": state["opposition"] / (3 + state["rated_opponents"]),
        "quality_results": state["quality_results"] / (3 + state["rated_opponents"]),
        "prior_market": state["price_sum"] / (2 + state["prices"]),
        "pace_after_wrestling": (state["after"] - state["before"]) / (5 * (4 + state["pairs"])),
        "pairs": state["pairs"], "before_attempts": state["before"], "after_attempts": state["after"],
    }


def aligned_price(entry, ids, day):
    if not entry or entry["date"] != day or set(entry["fighter_ids"]) != set(ids):
        return None
    p = entry["probability_a"]
    return p if entry["fighter_ids"][0] == ids[0] else 1 - p


def replay():
    fights, totals = rounds.load_fights(DB)
    staged, _, conflicts = rounds.load_rounds(BRIDGE, ARCHIVE, fights)
    verified, _ = rounds.audit(staged, totals, fights, conflicts)
    adjusted = {r["fight_id"]: r["forecast"] for r in json_lines(BASE / "forecasts.jsonl")}
    forecasts = {r["fight_id"]: r for r in json_lines(RATING / "forecasts.jsonl")}
    grades = defaultdict(dict)
    for row in json_lines(RATING / "ratings.jsonl"):
        grades[row["event_date"]][row["fighter_id"]] = (row["score"] - 80) / 5
    odds = json.loads(ODDS.read_text())
    current_grade, history, dated = {}, defaultdict(Counter), defaultdict(list)
    records = []
    ordered = sorted(fights, key=lambda fid: (fights[fid]["day"], fid))
    for day, batch in groupby(ordered, key=lambda fid: fights[fid]["day"]):
        batch = list(batch)
        # All predictions for a date precede all updates, including tournament nights.
        for fid in batch:
            if fid not in forecasts:
                continue
            item = forecasts[fid]
            ids = item["fighter_ids"]
            sides = [summarize(history[u]) for u in ids]
            records.append({"fid": fid, "day": day, "y": item["y"], "base": adjusted[fid],
                            "ids": ids, "eligible": min(item["prior_decisive_bouts"]) >= 1,
                            "prior": [history[u]["fights"] for u in ids],
                            "market": aligned_price(odds.get(fid), ids, day),
                            "diff": {k: sides[0][k] - sides[1][k] for k in RESUME + PRICES + PACE}})
        changed = set()
        for fid in batch:
            fight, item = fights[fid], forecasts.get(fid)
            ids = fight["ids"]
            if not all(ids):
                continue
            lines = (rounds.round_lines(fight, verified[fid])
                     if fid in verified and day >= rounds.ROUND_RULES_FROM else [])
            for side, uid in enumerate(ids):
                h = history[uid]
                h["fights"] += 1
                h.update(wrestling_pairs(lines, side))
                h["prices"] *= .8
                h["price_sum"] *= .8
                changed.add(uid)
                if not item:
                    continue
                k = item["fighter_ids"].index(uid)
                y = item["y"] if k == 0 or item["y"] is None else 1 - item["y"]
                quality = current_grade.get(ids[1-side])
                if quality is not None and y is not None:
                    h["rated_opponents"] += 1
                    h["opposition"] += quality
                    h["quality_results"] += (2*y - 1) * max(quality, 0)
                price = aligned_price(odds.get(fid), item["fighter_ids"], day)
                if price is not None:
                    residual = logit(price) - logit(adjusted[fid])
                    h["price_sum"] += residual if k == 0 else -residual
                    h["prices"] += 1
        for uid in changed:
            dated[uid].append([day, summarize(history[uid])])
        current_grade.update(grades[day])
    return records, dated


def fit(train, features):
    x = np.array([[r["diff"][k] for k in features] for r in train])
    offsets = np.array([logit(r["base"]) for r in train])
    y = np.array([r["y"] for r in train])

    def objective(w):
        z = offsets + x @ w
        return np.sum(np.logaddexp(0, z) - y*z) + w @ w / 2, x.T @ (expit(z) - y) + w

    result = minimize(objective, np.zeros(len(features)), jac=True, method="L-BFGS-B")
    if not result.success:
        raise ValueError(result.message)
    return dict(zip(features, map(float, result.x)))


def predict(row, weights):
    return sigmoid(logit(row["base"]) + sum(v * row["diff"][k] for k, v in weights.items()))


def evaluate(records):
    windows = {k: [r for r in records if start <= r["day"] < end and r["eligible"] and r["y"] is not None]
               for k, (start, end) in WINDOWS.items()}
    results = {}
    def compare(name, features, reference):
        weights = fit(windows["train"], features)
        ref_weights = results[reference]["weights"] if reference else {}
        metrics = {}
        for k, rows in windows.items():
            scored = [{**r, "candidate": predict(r, weights), "reference": predict(r, ref_weights)} for r in rows]
            metrics[k] = {field: score(scored, field) for field in ("base", "reference", "candidate")}
        test = windows["test"]
        ci = bootstrap(test, [predict(r, ref_weights) for r in test], [predict(r, weights) for r in test], draws=2000)
        passed = ci[1] < 0 and all(metrics[k]["candidate"]["log_loss"] < metrics[k]["reference"]["log_loss"]
                                    for k in ("2019–22", "2023–24", "recent"))
        results[name] = dict(weights=weights, metrics=metrics, versus=reference or "5.2", change_95pct=ci, passes=passed)
        return passed

    selected = None
    if compare("resume", RESUME, None):
        selected = "resume"
    features = RESUME if selected else ()
    if compare("past_prices", features + PRICES, selected):
        selected = "past_prices"
        features += PRICES
    if compare("wrestling_pace", features + PACE, selected):
        selected = "wrestling_pace"
    return results, selected


def newcomers(records):
    out = {}
    for label, low, high in (("UFC debut", 0, 0), ("1–2 prior UFC fights", 1, 2)):
        sample = []
        for r in records:
            if r["day"] < "2019" or r["y"] is None or r["market"] is None:
                continue
            for i, n in enumerate(r["prior"]):
                m = r["market"] if i == 0 else 1 - r["market"]
                if low <= n <= high and r["prior"][1-i] >= 6 and m > .5:
                    sample.append({"y": r["y"] if i == 0 else 1-r["y"], "market": m, "halfway": (.5+m)/2})
        out[label] = {"bouts": len(sample), "won": sum(r["y"] for r in sample),
                      "mean_market": sum(r["market"] for r in sample)/len(sample),
                      "market": score(sample, "market"), "halfway_to_even": score(sample, "halfway")}
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output folder.")
    base = json.loads((BASE / "manifest.json").read_text())
    rating = json.loads((RATING / "manifest.json").read_text())
    expected = {
        DB: base["inputs"]["database_sha256"],
        ODDS: base["inputs"]["market_odds_sha256"],
        RATING / "manifest.json": base["inputs"]["rating_manifest_sha256"],
        **{RATING / name: rating["output_sha256"][name] for name in ("forecasts.jsonl", "ratings.jsonl")},
        **{BASE / name: value for name, value in base["output_sha256"].items()},
    }
    for path, fingerprint in expected.items():
        if digest(path) != fingerprint:
            raise ValueError(f"Input differs from the reviewed 5.2 release: {path}")
    records, dated = replay()
    results, selected = evaluate(records)
    report = {"candidates": results, "selected": selected, "newcomer_market_favorites_vs_6plus": newcomers(records)}
    output = args.output
    output.mkdir(parents=True)
    def save(name, obj):
        (output / name).write_text(json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n")
    save("report.json", report)
    if selected:
        weights = results[selected]["weights"]
        manifest = json.loads((BASE / "manifest.json").read_text())
        manifest["revision"] = "5.3"
        manifest["version"] = "forecast_adjustment_v2"
        manifest["model"]["history_weights"] = weights
        manifest["model"]["description"] += " Adds dated fighter history: " + ", ".join(weights) + "."
        manifest["tool"] = "src/upset/ratings/resume_research.py"
        sources = (BASE / "manifest.json", BASE / "forecasts.jsonl", BASE / "debut_edges.json", DB,
                   RATING / "forecasts.jsonl", RATING / "ratings.jsonl", ODDS, BRIDGE / "bout_matches.jsonl",
                   BRIDGE / "round_stats_staged.jsonl", ARCHIVE / "rounds_staged.jsonl")
        manifest["inputs"]["history_sources"] = {str(p): digest(p) for p in sources}
        for window, metrics in manifest["metrics"].items():
            metrics["v5_2"] = metrics["adjusted"]
            metrics["adjusted"] = results[selected]["metrics"][window]["candidate"]
        (output / "debut_edges.json").write_bytes((BASE / "debut_edges.json").read_bytes())
        with (output / "forecasts.jsonl").open("w") as stream:
            for r in records:
                stream.write(json.dumps({"fight_id": r["fid"], "forecast": round(predict(r, weights), 6)}) + "\n")
        save("histories.json", dated)
        manifest["output_sha256"] = {name: digest(output / name) for name in
                                     ("forecasts.jsonl", "debut_edges.json", "histories.json", "report.json")}
        (output / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps({"selected": selected, "comparisons": {k: (v["change_95pct"], v["passes"],
          v["metrics"]["test"]["candidate"]) for k, v in results.items()}, "newcomers": report["newcomer_market_favorites_vs_6plus"]}, indent=2))


if __name__ == "__main__":
    main()
