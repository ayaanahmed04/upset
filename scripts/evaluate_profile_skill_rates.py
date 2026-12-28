"""Time-split check of conditional skill rates. Run from the root with .venv/bin/python.

Tuning uses 2017–18. Each subsequent test block uses only fights before that block.
The baseline pools opportunities by division and permits no fighter effects.
"""

import sqlite3
from collections import Counter

import numpy as np
from scipy.special import logit

from upset.data.profile_skill_rates import FIELDS, SETTINGS, fit, observations


def eligible(rows, metric):
    event, exposure = FIELDS[metric]
    for _, attacker, defender, group, stats in rows:
        y, n = stats.get(event), stats.get(exposure)
        if (
            y is not None
            and n
            and n > 0
            and y >= 0
            and (metric == "knockdowns" or y <= n)
        ):
            yield attacker, defender, group, y, n


def losses(train, test, metric, ridge):
    model = fit(train, metric, (ridge, SETTINGS[metric][1]))
    counts, trials = Counter(), Counter()
    for _, _, group, y, n in eligible(train, metric):
        counts[group] += y
        trials[group] += n
    pooled = (sum(counts.values()) + 0.5) / (sum(trials.values()) + 1)
    poisson = metric == "knockdowns"
    base_loss = model_loss = exposure = 0
    for a, b, group, y, n in eligible(test, metric):
        rate = (counts[group] + pooled) / (trials[group] + 1)
        base = np.log(rate) if poisson else logit(rate)
        eta = (
            model.groups.get(group, model.population)
            + model.offense.get(a, (0,))[0]
            - model.defense.get(b, (0,))[0]
        )
        base_loss += n * (np.exp(base) if poisson else np.logaddexp(0, base)) - y * base
        model_loss += n * (np.exp(eta) if poisson else np.logaddexp(0, eta)) - y * eta
        exposure += n
    return model_loss / exposure, base_loss / exposure, exposure


if __name__ == "__main__":
    with sqlite3.connect(
        "file:data/processed/research_2026_11_10_reviewed_v3/upset.sqlite?mode=ro",
        uri=True,
    ) as db:
        rows = observations(db)
    for metric in FIELDS:
        train = [row for row in rows if row[0] < "2017"]
        tuning = [row for row in rows if "2017" <= row[0] < "2019"]
        ridge = min(
            (2.0, 4.0, 8.0, 16.0, 32.0),
            key=lambda r: losses(train, tuning, metric, r)[0],
        )
        assert ridge == SETTINGS[metric][0], (metric, ridge)
        for start, end in (("2019", "2023"), ("2023", "2027")):
            model, baseline, n = losses(
                [r for r in rows if r[0] < start],
                [r for r in rows if start <= r[0] < end],
                metric,
                ridge,
            )
            print(
                f"{metric} {start}–{int(end) - 1} | {n:,} opportunities | model {model:.6f} | division {baseline:.6f}"
            )
