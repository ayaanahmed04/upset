"""Validate the profile Power signals against later, strike-attributed UFC finishes.

Each calendar year's features and division baseline are frozen before January 1.
Only 2014–18 outcomes calibrate the three comparators. Report 2019–22 and 2023+ separately.
"""

import argparse
import sqlite3
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from upset.data.collect_cito_archive import _digest
from upset.data.power_finishes import VERSION
from upset.data.profile_skill_rates import FINISH_SETTINGS, fit, observations
from upset.research_app import load_verified_json


def forward_rows(rows):
    out = []
    for year in range(2014, 1 + int(max(r[0] for r in rows)[:4])):
        train = [row for row in rows if row[0] < str(year)]
        kd = fit(train, "knockdowns")
        finish = fit(train, "strike_finishes", FINISH_SETTINGS)
        for day, uid, _, group, side in rows:
            if int(day[:4]) == year and "strike_finish" in side:
                out.append(
                    (
                        day,
                        side["strike_finish"],
                        finish.groups.get(group, finish.population),
                        kd.offense.get(uid, (0.0,))[0],
                        finish.offense.get(uid, (0.0,))[0],
                    )
                )
    return out


def calibrate(x, offset, y):
    def objective(beta):
        eta = x @ beta + offset
        return np.mean(np.logaddexp(0, eta) - y * eta), x.T @ (expit(eta) - y) / len(y)

    return minimize(
        objective,
        np.ones(x.shape[1]),
        jac=True,
        bounds=[(0, None)] * x.shape[1],
        method="L-BFGS-B",
        options={"gtol": 1e-9, "ftol": 1e-14},
    ).x


def evaluate(rows):
    days = np.array([r[0] for r in rows])
    y, offset, kd, finish = np.array([r[1:] for r in rows]).T
    dev = days < "2019"
    analyses = {}
    for name, x in (
        ("kd", kd[:, None]),
        ("finishes", finish[:, None]),
        ("both", np.stack((kd, finish), axis=1)),
    ):
        beta = calibrate(x[dev], offset[dev], y[dev])
        eta = x @ beta + offset
        losses = np.logaddexp(0, eta) - y * eta
        squared = (expit(eta) - y) ** 2
        print(name, "2014–18 fitted coefficients", beta)
        for start, end in (("2019", "2023"), ("2023", "2027")):
            mask = (days >= start) & (days < end)
            print(
                f"  {start}–{int(end) - 1}: {mask.sum()} fighter performances, "
                f"log loss {losses[mask].mean():.6f}, Brier {squared[mask].mean():.6f}"
            )
        analyses[name] = losses
    mask = ~dev
    _, event_days = np.unique(days[mask], return_inverse=True)
    gain = np.bincount(event_days, (analyses["kd"] - analyses["both"])[mask])
    counts = np.bincount(event_days)
    rng = np.random.default_rng(42)
    ix = rng.integers(len(gain), size=(2000, len(gain)))
    print(
        "Held-out log-loss reduction, 95% event-day bootstrap interval",
        np.quantile(gain[ix].sum(axis=1) / counts[ix].sum(axis=1), [0.025, 0.975]),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database",
        type=Path,
        default=Path("data/processed/research_2026_11_10_reviewed_v3/upset.sqlite"),
    )
    parser.add_argument(
        "--finishes",
        type=Path,
        default=Path("data/processed/power_finishes_2026_11_19_v2"),
    )
    args = parser.parse_args()
    labels, _ = load_verified_json(
        args.finishes, "finishes.json", _digest(args.database), VERSION
    )
    with sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        evaluate(forward_rows(observations(db, labels)))
