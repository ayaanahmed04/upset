"""Replay full-fight win chances conditional on how a completed round one played out."""
import argparse
from functools import lru_cache
import json
import math
from pathlib import Path

import numpy as np
from scipy.special import expit, logit

from replay import FORECAST, GARRY, OUT, ROOT, UFC_335, fit, interval, loss, predictions
from upset.ratings.age_sensitivity import read_lock
from upset.ratings.build_forecast_adjustment import digest
from upset.ratings.build_round_matchup import gather
from upset.ratings.round_matchup import (
    CONTROL_A, CONTROL_B, FINISH_A, FINISH_B, FLIP, MIXED, RANGE, START, STATES, RoundMatchup,
)

MODEL = ROOT / "data" / "processed" / "round_matchup_2026_11_19_v1"
COLUMNS = ("confidence", "control_margin", "range_confidence", "mixed_confidence", "five_round_confidence")


def history_before(model, ids, day):
    return [model.profile(uid, day) for uid in ids]


def branches(model, a, b, p, length):
    @lru_cache(maxsize=None)
    def round_chances(number, previous):
        distribution = model.transition(a, b, length, number, previous, p)
        range_edge = a.distance_margin(number, previous) - b.distance_margin(number, FLIP[previous])
        scores = [model.score_features(p, state, range_edge) for state in range(4)]
        return distribution, expit(np.array(scores) @ model.parameters["score_weights"])

    @lru_cache(maxsize=None)
    def chance(number, previous, a_scores):
        if number > length:
            return float(a_scores * 2 > length)
        distribution, scores = round_chances(number, previous)
        return distribution[FINISH_A] + sum(
            distribution[state] * after_round(number, state, a_scores, q)
            for state, q in enumerate(scores)
        )

    def after_round(number, state, a_scores, q):
        return q * chance(number + 1, state, a_scores + 1) + (1 - q) * chance(number + 1, state, a_scores)

    outcomes, scores = round_chances(1, START)
    conditional = [after_round(1, state, 0, q) for state, q in enumerate(scores)] + [1.0, 0.0]
    weights = outcomes.tolist()
    return {"state_probability": dict(zip(STATES, weights)),
            "win_a_given_state": dict(zip(STATES, [float(p) for p in conditional])),
            "win_a_pooled": float(np.dot(weights, conditional))}


def row(p, length, state):
    offset = float(logit(np.clip(p, 1e-6, 1 - 1e-6)))
    return {"offset": offset, "x": dict(zip(COLUMNS, (
        offset, int(state == CONTROL_A) - int(state == CONTROL_B), offset * (state == RANGE),
        offset * (state == MIXED), offset * (length == 5),
    )))}


def results(rows, weights):
    y = np.array([r["y"] for r in rows])
    no_round = np.array([r["base"] for r in rows])
    empirical = predictions(rows, COLUMNS, weights)
    outputs = {"bouts": len(rows)}
    for key, p in {"5.3_before_round": no_round, "round_model_before_round": np.array([r["pooled"] for r in rows]),
                   "round_model_given_round_one": np.array([r["simulation"] for r in rows]),
                   "simple_model_given_round_one": empirical}.items():
        own = loss(y, p)
        outputs[key] = {"log_loss": float(own.mean()), "brier": float(np.mean((p-y)**2)),
                        "delta_vs_prefight_5.3_95": interval(rows, own-loss(y, no_round)),
                        "delta_vs_simple_model_given_round_one_95": interval(rows, own-loss(y, empirical))}
    return outputs


def examples(model, empirical):
    frozen = read_lock(UFC_335)
    lo = frozen["picks"][0]
    ga = json.loads(GARRY.read_text())
    output = {}
    for key, fighters, p, day in (
        ("Oliveira–Lopes", lo["fighters"], lo["probabilities"][0], frozen["event"]["date"]),
        ("Amosov–Garry", ga["fighters"], ga["forecast"]["probabilities"][0], ga["event"]["date"]),
    ):
        a, b = history_before(model, [f["id"] for f in fighters], day)
        values = {"fighter_names": [f["name"] for f in fighters], "published_chance_first_fighter": p}
        for length in (3, 5):
            scenario = branches(model, a, b, p, length)
            exact = model.forecast(a, b, p, length)["win_a"]
            if not math.isclose(scenario["win_a_pooled"], exact, abs_tol=1e-10):
                raise ValueError("Conditional outcomes do not reconcile with the full-fight forecast")
            mirror = branches(model, b, a, 1-p, length)
            for i, state in enumerate(STATES):
                opposite = STATES[FLIP[i]]
                if not (math.isclose(scenario["state_probability"][state], mirror["state_probability"][opposite], abs_tol=1e-10)
                        and math.isclose(scenario["win_a_given_state"][state], 1-mirror["win_a_given_state"][opposite], abs_tol=1e-10)):
                    raise ValueError("Swapping corners changed the forecast")
            scenario["simple_model_given_r1"] = {
                STATES[state]: float(predictions([row(p, length, state)], COLUMNS, empirical)[0])
                for state in range(4)
            }
            values[str(length)] = scenario
        output[key] = values
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT / "round-branches.json")
    args = parser.parse_args()
    manifest = json.loads((MODEL / "manifest.json").read_text())
    for name, fingerprint in manifest["inputs"].items():
        if digest(ROOT / name) != fingerprint:
            raise ValueError(f"Round research input differs from the verified archive: {name}")
    model = RoundMatchup.load(MODEL, manifest["database_sha256"], FORECAST)
    games, coverage = gather()
    train, test = [], []
    max_pool_error = 0.0
    for game in games:
        day, p, length = (game[k] for k in ("day", "p", "fmt"))
        if p is None or length is None or day < "2010":
            continue
        first = game["seq"][0][0]
        if first >= FINISH_A:
            continue
        a, b = history_before(model, game["ids"], day)
        if not a.bouts or not b.bouts:
            continue
        r = {**row(p, length, first), "day": day, "y": game["y"], "base": p, "length": length, "state": first}
        if day < "2019":
            train.append(r)
            continue
        replay = branches(model, a, b, p, length)
        exact = model.forecast(a, b, p, length)["win_a"]
        max_pool_error = max(max_pool_error, abs(replay["win_a_pooled"] - exact))
        r.update(simulation=replay["win_a_given_state"][STATES[first]], pooled=replay["win_a_pooled"])
        test.append(r)
    if max_pool_error > 1e-10:
        raise ValueError("Historical branch forecasts failed to reconcile with the published round model")
    weights = fit(train, COLUMNS)
    windows = {"all": test, "2019–22": [r for r in test if r["day"] < "2023"],
               "2023–26": [r for r in test if r["day"] >= "2023"],
               "3_rounds": [r for r in test if r["length"] == 3],
               "5_rounds": [r for r in test if r["length"] == 5]}
    report = {
        "training_bouts": len(train), "training_dates": "2010–2018", "holdout_dates": "2019–2026-11-07",
        "method": "Result of decided bouts conditional on an audited completed first round. Control requires a net control advantage of 60 seconds. Range-led means the majority of significant attempts were at distance.",
        "qualification": "Conditional scores use first-round information. They cannot measure pre-fight accuracy. The round simulator uses inferred scoring rather than three judges' cards.",
        "sample_coverage": coverage,
        "max_pool_reconciliation_error": max_pool_error,
        "cohorts": {key: results(group, weights) for key, group in windows.items()},
        "simple_model_coefficients": dict(zip(COLUMNS, weights.tolist())),
        "examples": examples(model, weights),
    }
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
