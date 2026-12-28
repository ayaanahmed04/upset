"""Evaluate matchup context as an adjustment to the archived UPSET 5.3 forecast.

Run with UPSET's .venv/bin/python. All inputs are bound local research snapshots.
"""
import argparse
from collections import defaultdict
from itertools import groupby
import json
import math
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit

from upset.ratings.age_sensitivity import read_lock
from upset.ratings.build_forecast_adjustment import digest
from upset.ratings.build_round_matchup import FORMATS
from upset.ratings.data import load_bouts
from upset.ratings.forecast_adjust import ForecastAdjustment
from upset.ratings.style_matchup_research import Profile, add, describe, league_averages

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
DATA = ROOT / "data" / "processed"
DB = DATA / "research_2026_11_10_reviewed_v3" / "upset.sqlite"
RATINGS = DATA / "overall_rating_v5_1_2026_11_10_reviewed_v3"
FORECAST = DATA / "forecast_adjustment_2026_11_19_v1"
UFC_335 = ROOT / "data" / "published" / "picks" / "ufc-335" / "picks.json"
GARRY = ROOT / "outputs" / "forecast-audit-2026-11-25" / "case.json"
END = "2026-11-08"
DESIGNS = {
    "uniform_recalibration": ("confidence",),
    "uniform_market_weight": ("confidence", "total_prior"),
    "market_weight_by_ufc_evidence": ("confidence", "total_prior", "thin_prior"),
    "additive_wrestling_stats": ("confidence", "td_pressure", "td_vulnerability"),
    "attack_against_opponent_defense": ("confidence", "td_pressure", "td_vulnerability", "td_matchup"),
    "uniform_late_round_experience": ("confidence", "late_round_minutes"),
    "scheduled_rounds_and_experience": (
        "confidence", "late_round_minutes", "five_round_confidence", "five_round_late_experience"
    ),
}
CONTROLS = {
    "market_weight_by_ufc_evidence": "uniform_market_weight",
    "attack_against_opponent_defense": "additive_wrestling_stats",
    "scheduled_rounds_and_experience": "uniform_late_round_experience",
}
RIDGE = 12.0
DRAWS = 4000
SEED = 391
EVIDENCE_MINUTES = 45.0


def read(path):
    return json.loads(path.read_text())


def schedule(bout):
    a, b = (s.get("source_time_format") for s in bout["stats"])
    return FORMATS.get(a) if a == b else None


def features(model, ids, day, probability, rounds, histories, league):
    a, b = (describe(histories[u][0], league) for u in ids)
    offset = float(logit(np.clip(probability, 1e-6, 1 - 1e-6)))
    # Start and later price residual are the existing 5.3 contributions, in log-odds units.
    prior = [model.w["start"] * model.start(u, day)
             + model.history_weights["prior_market"] * model.history_before(u, day).get("prior_market", 0)
             for u in ids]
    evidence = [EVIDENCE_MINUTES / (histories[u][0].minutes + EVIDENCE_MINUTES) for u in ids]
    mid = 15 * league["td_per_min"]
    offense = (a["td15"] - mid, b["td15"] - mid)
    vulnerability = tuple(1 - side["tdd"] - league["td_success"] for side in (a, b))
    td_matchup = offense[0] * vulnerability[1] - offense[1] * vulnerability[0]
    late = math.log1p(histories[ids[0]][1] / 10) - math.log1p(histories[ids[1]][1] / 10)
    inputs = {
        "confidence": offset,
        "total_prior": prior[0] - prior[1],
        "thin_prior": prior[0] * evidence[0] - prior[1] * evidence[1],
        "td_pressure": offense[0] - offense[1],
        "td_vulnerability": vulnerability[0] - vulnerability[1],
        "td_matchup": td_matchup,
        "late_round_minutes": late,
        "five_round_confidence": offset if rounds == 5 else 0.0,
        "five_round_late_experience": late if rounds == 5 else 0.0,
    }
    return {"offset": offset, "base": probability, "x": inputs, "day": day, "rounds": rounds,
            "prematch": {"ufc_minutes": [histories[u][0].minutes for u in ids],
                         "minutes_after_round_three": [histories[u][1] for u in ids],
                         "historical_market_log_odds": prior}}


def field(rows, keys):
    return np.array([[r["x"][key] for key in keys] for r in rows])


def fit(train, columns):
    raw = field(train, columns)
    scale = np.sqrt(np.mean(raw * raw, axis=0))
    scale[scale == 0] = 1
    x = raw / scale
    y = np.array([r["y"] for r in train])
    offset = np.array([r["offset"] for r in train])

    def loss(beta):
        z = offset + x @ beta
        return (
            (np.logaddexp(0, z) - y * z).sum() + RIDGE / 2 * (beta @ beta),
            x.T @ (expit(z) - y) + RIDGE * beta,
        )

    fitted = minimize(loss, np.zeros(len(columns)), jac=True, method="L-BFGS-B",
                      options={"ftol": 1e-12, "gtol": 1e-7})
    if not fitted.success:
        raise ValueError(fitted.message)
    return fitted.x / scale


def interval(rows, residual):
    _, inverse = np.unique([r["day"] for r in rows], return_inverse=True)
    counts = np.bincount(inverse)
    values = np.bincount(inverse, weights=residual)
    rng = np.random.default_rng(SEED)
    draws = rng.integers(len(counts), size=(DRAWS, len(counts)))
    averages = values[draws].sum(axis=1) / counts[draws].sum(axis=1)
    return np.quantile(averages, [.025, .975]).tolist()


def predictions(rows, columns=(), coefficients=()):
    offset = np.array([r["offset"] for r in rows])
    return expit(offset + field(rows, columns) @ coefficients)


def loss(y, p):
    return -np.log(np.where(y, p, 1-p))


def scores(rows, p, control):
    y = np.array([r["y"] for r in rows])
    own_loss = loss(y, p)
    baseline = np.array([r["base"] for r in rows])
    delta = own_loss - loss(y, baseline)
    control_delta = own_loss - loss(y, control)
    return {
        "bouts": len(y), "log_loss": float(own_loss.mean()), "brier": float(np.mean((p-y)**2)),
        "accuracy": float(np.where(p == .5, .5, (p > .5) == y).mean()),
        "delta_log_loss_vs_live": float(delta.mean()), "delta_vs_live_95": interval(rows, delta),
        "delta_log_loss_vs_control": float(control_delta.mean()),
        "delta_vs_control_95": interval(rows, control_delta),
    }


def calibration(rows, side):
    y = np.array([r["y"] if side(r) == 0 else 1-r["y"] for r in rows])
    p = np.array([r["base"] if side(r) == 0 else 1-r["base"] for r in rows])
    return {"bouts": len(rows), "actual": float(y.mean()), "forecast": float(p.mean()),
            "difference_95": interval(rows, y-p)}


def favorite(row):
    return int(row["base"] < .5)


def newcomer(row):
    return int(row["counts"][0] > row["counts"][1])


def make_rows(bouts, model, items, league):
    histories = defaultdict(lambda: [Profile(), 0.0])
    records = []
    for day, day_bouts in groupby(bouts, key=lambda r: r["event_date"]):
        batch = list(day_bouts)
        for bout in batch:
            key = bout["fight_id"]
            item = items[key]
            ids = bout["fighter_ids"]
            if item["event_date"] != day or ids != item["fighter_ids"]:
                raise ValueError(f"Forecast alignment differs for {key}")
            if item["y"] is None or min(item["prior_decisive_bouts"]) < 1 or day < "2010":
                continue
            rounds = schedule(bout)
            p = model.adjusted[key]
            row = features(model, ids, day, p, rounds, histories, league)
            reconstructed, _ = model.explain(item["forecast"], *ids, day, bout["division"])
            records.append({**row, "y": item["y"], "counts": item["prior_decisive_bouts"],
                            "reconstructed_absolute_error": abs(reconstructed-p)})
        for bout in batch:
            stats = bout["stats"]
            rounds = schedule(bout)
            for i, uid in enumerate(bout["fighter_ids"]):
                add(histories[uid][0], stats[i], stats[1-i])
                if rounds == 5:
                    histories[uid][1] += max((bout["duration_seconds"] or 0) / 60 - 15, 0)
    return records, histories


def cases(model, histories, league, coefficients):
    frozen = read_lock(UFC_335)
    item = frozen["picks"][0]
    garry = read(GARRY)
    examples = {}
    for key, fighters, p, day in (
        ("Oliveira–Lopes", item["fighters"], item["probabilities"][0], frozen["event"]["date"]),
        ("Amosov–Garry", garry["fighters"], garry["forecast"]["probabilities"][0], garry["event"]["date"]),
    ):
        ids = [f["id"] for f in fighters]
        info = {"fighter_names": [f["name"] for f in fighters], "forecast_first_fighter": p}
        for rounds in (3, 5):
            row = features(model, ids, day, p, rounds, histories, league)
            mirror = features(model, ids[::-1], day, 1-p, rounds, histories, league)
            for name, x in row["x"].items():
                if not math.isclose(x, -mirror["x"][name], abs_tol=1e-10):
                    raise ValueError(f"Swapping corners did not reverse {name}")
            info[f"if_{rounds}_rounds"] = {
                name: float(predictions([row], columns, coefficients[name])[0])
                for name, columns in DESIGNS.items()
            }
            info["evidence_from_reviewed_snapshot"] = row["prematch"]
        examples[key] = info
    return examples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT / "analysis.json")
    args = parser.parse_args()
    bouts, meta = load_bouts(DB, END)
    model = ForecastAdjustment(FORECAST, DB, RATINGS)
    forecasts = RATINGS / "forecasts.jsonl"
    if digest(forecasts) != read(RATINGS / "manifest.json")["output_sha256"][forecasts.name]:
        raise ValueError("Historical forecast archive fingerprint differs")
    items = {r["fight_id"]: r for r in map(json.loads, forecasts.read_text().splitlines())}
    dates = {b["fight_id"]: {"day": b["event_date"], "ids": b["fighter_ids"]} for b in bouts}
    totals = {b["fight_id"]: dict(zip(b["fighter_ids"], b["stats"])) for b in bouts}
    league = league_averages(dates, totals)
    rows, histories = make_rows(bouts, model, items, league)
    train = [r for r in rows if r["day"] < "2019"]
    test = [r for r in rows if r["day"] >= "2019"]
    if len(train) != 2702 or len(test) != 3177:
        raise ValueError("The replay differs from 5.3's published evaluation coverage")
    thin = [r for r in test if min(r["counts"]) <= 2 and max(r["counts"]) >= 5]
    clash = np.quantile([abs(r["x"]["td_matchup"]) for r in train], .75)
    groups = {
        "all": test, "2019–22": [r for r in test if r["day"] < "2023"],
        "2023–26": [r for r in test if r["day"] >= "2023"],
        "2023–24": [r for r in test if "2023" <= r["day"] < "2025"],
        "2025–26": [r for r in test if r["day"] >= "2025"],
        "3_rounds": [r for r in test if r["rounds"] == 3],
        "5_rounds": [r for r in test if r["rounds"] == 5],
        "rounds_unknown_or_other": [r for r in test if r["rounds"] is None],
        "newcomer_vs_veteran": thin,
        "large_wrestling_interaction": [r for r in test if abs(r["x"]["td_matchup"]) >= clash],
    }
    weights = {name: fit(train, columns) for name, columns in DESIGNS.items()}
    model_results = defaultdict(dict)
    for tag, group in groups.items():
        baseline = np.array([r["base"] for r in group])
        by_name = {"5.3": baseline, **{name: predictions(group, columns, weights[name])
                                       for name, columns in DESIGNS.items()}}
        for name, p in by_name.items():
            model_results[name][tag] = scores(group, p, by_name[CONTROLS.get(name, "5.3")])
    selected = min(CONTROLS, key=lambda name: model_results[name]["2019–22"]["log_loss"])
    chosen = model_results[selected]
    passes = (chosen["2023–26"]["delta_vs_live_95"][1] < 0
              and chosen["2023–26"]["delta_vs_control_95"][1] < 0
              and all(chosen[w]["delta_log_loss_vs_live"] < 0 for w in ("2019–22", "2023–24", "2025–26")))
    report = {
        "method": {"train": "2010–2018", "select": "2019–2022", "confirm": "2023–2026-11-07",
                   "holdout_bouts": len(test), "ridge": RIDGE, "bootstrap_event_dates": DRAWS,
                   "database_sha256": meta["database_sha256"], "forecast_manifest_sha256": digest(FORECAST / "manifest.json"),
                   "prior_evidence_minutes": EVIDENCE_MINUTES, "large_wrestling_interaction_cutoff": float(clash),
                   "limitations": "The historical windows have been used in other model audits. Match length is observational; five-round matchmaking differs. Case scenarios use the original forecast and November 7 reviewed fight-stat coverage."},
        "selected_context_model": selected, "passed_confirmation": passes, "controls": CONTROLS,
        "model_results": model_results,
        "weights": {name: dict(zip(DESIGNS[name], value.tolist())) for name, value in weights.items()},
        "actual_and_expected_win_rate_by_situation": {
            "3_round_favorites": calibration(groups["3_rounds"], favorite),
            "5_round_favorites": calibration(groups["5_rounds"], favorite),
            "large_wrestling_interaction_favorite": calibration(groups["large_wrestling_interaction"], favorite),
            "newcomer_vs_veteran_newcomer": calibration(thin, newcomer),
            "newcomer_as_65_to_75_percent_favorite": calibration([
                r for r in thin if .65 <= (r["base"] if newcomer(r) == 0 else 1-r["base"]) < .75
            ], newcomer),
        },
        "historical_baseline_reconstruction": {
            "mean_absolute_error": float(np.mean([r["reconstructed_absolute_error"] for r in test])),
            "max_absolute_error": max(r["reconstructed_absolute_error"] for r in test),
            "above_half_percentage_point": sum(r["reconstructed_absolute_error"] > .005 for r in test),
        },
        "examples": cases(model, histories, league, weights),
    }
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
