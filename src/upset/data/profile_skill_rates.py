"""Opponent-adjusted rates for the descriptive skill octagon.

Striking and takedown accuracy use binomial odds. Knockdowns use a Poisson rate
per significant strike landed. A bout contributes one row for each attacker.
"""

import json
from dataclasses import dataclass

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit, ndtr

from upset.skill.takedown_defense import division

# The first term shrinks fighter effects. The second discounts repeated trials
# within one bout by 1 / (1 + correlation * (opportunities - 1)).
SETTINGS = {
    "striking": (16.0, 0.02),
    "knockdowns": (8.0, 0.0),
    "takedowns": (8.0, 0.05),
}
FIELDS = {
    "striking": ("sig_strikes_landed", "sig_strikes_attempted"),
    "knockdowns": ("knockdowns", "sig_strikes_landed"),
    "takedowns": ("takedowns_landed", "takedowns_attempted"),
}
# The finish model has one trial per classified fighter-bout. A unit-normal
# prior regularizes the log-odds effect for fighters with short careers.
FINISH_SETTINGS = (1.0, 0.0)
# Nonnegative coefficients fitted to 2014–18 forward predictions, before testing
# 2019 onward. See scripts/evaluate_profile_power.py.
POWER_KD = 0.07529
POWER_FINISH = 0.58371


def power_profiles(rows, kd, finish, fighters):
    """Project both effects onto the same finish log-odds scale for peer ranking."""
    evidence = {
        uid: {
            "finishes": 0,
            "classified": 0,
            "excluded": 0,
            "knockdowns": 0,
            "landed": 0,
            "bouts_used": 0,
        }
        for uid in fighters
    }
    for _, uid, _, _, side in rows:
        if uid not in evidence:
            continue
        e = evidence[uid]
        classified = "strike_finish" in side
        measured_kd = (
            side.get("knockdowns") is not None
            and side["knockdowns"] >= 0
            and (side.get("sig_strikes_landed") or 0) > 0
        )
        if classified:
            e["finishes"] += side["strike_finish"]
            e["classified"] += 1
        else:
            e["excluded"] += 1
        if measured_kd:
            e["knockdowns"] += side["knockdowns"]
            e["landed"] += side["sig_strikes_landed"]
        e["bouts_used"] += int(classified or measured_kd)
    effects = {}
    for uid, e in evidence.items():
        kd_mean, kd_sd, _ = kd.offense.get(uid, (0.0, kd.prior_sd, 0))
        fin_mean, fin_sd, _ = finish.offense.get(uid, (0.0, finish.prior_sd, 0))
        # These signals can come from the same exchange. Allow perfect positive
        # error correlation for a conservative combined uncertainty.
        effects[uid] = (
            POWER_KD * kd_mean + POWER_FINISH * fin_mean,
            POWER_KD * kd_sd + POWER_FINISH * fin_sd,
            e["bouts_used"],
        )
    return effects, evidence


def observations(db, finishes=None):
    rows = []
    sql = """SELECT f.event_date,f.fighter_1,f.fighter_2,f.payload,s.fighter_id,s.payload,f.id
             FROM fights f JOIN stats s ON s.fight_id=f.id
             WHERE s.fighter_id IN (f.fighter_1,f.fighter_2)"""
    for day, red, blue, fight, uid, payload, fid in db.execute(sql):
        side = json.loads(payload)
        if (side.get("fight_duration_seconds") or 0) <= 0:
            continue
        fight = json.loads(fight)
        group = division(fight.get("weight_class")) or "Other"
        if finishes is not None:
            result = fight.get("reviewed_result") or fight
            method = result.get("result_method") or ""
            if method.startswith("Decision") or method == "Submission":
                side["strike_finish"] = 0
            elif method == "KO/TKO" and fid in finishes:
                side["strike_finish"] = int(finishes[fid]["winner"] == uid)
            if "strike_finish" in side:
                side["classified_bout"] = 1
        rows.append((day, uid, blue if uid == red else red, group, side))
    return rows


@dataclass
class RateFit:
    groups: dict
    offense: dict
    defense: dict
    population: float
    prior_sd: float


def fit(rows, metric, settings=None):
    event, exposure = (
        ("strike_finish", "classified_bout")
        if metric == "strike_finishes"
        else FIELDS[metric]
    )
    poisson = metric == "knockdowns"
    ridge, correlation = settings or SETTINGS[metric]
    valid = [
        (a, b, group, row[event], row[exposure])
        for _, a, b, group, row in rows
        if row.get(event) is not None
        and row.get(exposure) is not None
        and row[exposure] > 0
        and row[event] >= 0
        and (poisson or row[event] <= row[exposure])
    ]
    if not valid:
        return None
    names = sorted({uid for a, b, *_ in valid for uid in (a, b)})
    divisions = sorted({group for _, _, group, _, _ in valid})
    by_name, by_group = (
        {v: i for i, v in enumerate(sequence)} for sequence in (names, divisions)
    )
    g = np.array([by_group[row[2]] for row in valid])
    a = np.array([by_name[row[0]] for row in valid]) + len(divisions)
    b = np.array([by_name[row[1]] for row in valid]) + len(divisions) + len(names)
    y, n = np.asarray([(row[3], row[4]) for row in valid], dtype=float).T
    weight = 1 / (1 + correlation * (n - 1))
    mean = (y.sum() + 0.5) / (n.sum() + 1)
    intercept = np.log(mean) if poisson else logit(mean)
    size = len(divisions) + 2 * len(names)

    def aggregate(v):
        return sum(np.bincount(idx, v, minlength=size) for idx in (g, a, b))

    penalty = np.full(size, ridge)
    penalty[: len(divisions)] = 1.0  # Division baselines regress to the pooled rate.
    # Scale columns to similar curvature before optimization.
    scale = 1 / np.sqrt(
        aggregate(n * weight * mean * (1 if poisson else 1 - mean)) + penalty
    )

    def objective(scaled):
        theta = scaled * scale
        eta = intercept + theta[g] + theta[a] + theta[b]
        mu = np.exp(eta) if poisson else expit(eta)
        normalizer = mu if poisson else np.logaddexp(0, eta)
        loss = (
            np.sum(weight * (n * normalizer - y * eta)) + np.dot(penalty, theta**2) / 2
        )
        gradient = aggregate(weight * (n * mu - y)) + penalty * theta
        return loss, gradient * scale

    result = minimize(
        objective,
        np.zeros(size),
        jac=True,
        method="L-BFGS-B",
        options={"ftol": 1e-13, "gtol": 1e-5, "maxiter": 200},
    )
    if not result.success:
        raise ValueError(f"{metric} skill fit failed: {result.message}")
    theta = result.x * scale
    eta = intercept + theta[g] + theta[a] + theta[b]
    mu = np.exp(eta) if poisson else expit(eta)
    # Diagonal curvature approximation, used only to temper descriptive ranks.
    sd = 1 / np.sqrt(aggregate(weight * n * mu * (1 if poisson else 1 - mu)) + penalty)

    def effects(offset, sign, index):
        totals = np.bincount(index - offset, n, minlength=len(names))
        return {
            uid: (
                float(sign * theta[offset + i]),
                float(sd[offset + i]),
                int(totals[i]),
            )
            for i, uid in enumerate(names)
        }

    return RateFit(
        {label: float(intercept + theta[i]) for i, label in enumerate(divisions)},
        effects(len(divisions), 1, a),
        effects(len(divisions) + len(names), -1, b),
        float(intercept),
        float(1 / np.sqrt(ridge)),
    )


def ranked(means, deviations):
    """Expected percentiles against the same peers, accounting for both estimates' noise."""
    means, deviations = np.asarray(means), np.asarray(deviations)
    if len(means) == 1:
        return [(50, 0, 100)]
    difference = means[:, None] - means
    spread = np.maximum(np.hypot(deviations[:, None], deviations), 1e-10)
    estimates = []
    for shift in (0, -1, 1):
        values = ndtr((difference + shift * deviations[:, None]) / spread)
        np.fill_diagonal(values, 0)
        estimates.append(
            np.rint(100 * values.sum(axis=1) / (len(means) - 1)).astype(int)
        )
    return list(zip(*estimates))
