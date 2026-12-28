"""Replay UPSET 5.3 with point-in-time experience features on the same bouts.

Run with UPSET's .venv/bin/python. The included extract allows an offline replay.
Use --archive and --rankings to build it from the pinned full source files.
The output is exploratory, using the project's established historical holdouts.
"""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
import csv
import gzip
import hashlib
from itertools import groupby
import json
import math
from pathlib import Path
import sqlite3
from statistics import NormalDist

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit

from upset.data.build_market_odds import orientation
from upset.ratings.data import load_bouts

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "data/processed"
DB = DATA / "research_2026_11_10_reviewed_v3/upset.sqlite"
RATING = DATA / "overall_rating_v5_1_2026_11_10_reviewed_v3"
ADJUST = DATA / "forecast_adjustment_2026_11_19_v1"
CASE = ROOT / "outputs/forecast-audit-2026-11-25/case.json"
CUTOFF = "2026-11-08"
CANON_URL = "https://github.com/Jadevit/fight-canon-db/releases/tag/db-2026-12-12-0408"
CANON_HASH = "1131e8622dbb7eb3b515735c27856bffd36e8dcfc00ec0591b90f9d4fe8fb431"
RANK_SOURCE = "https://github.com/nlbair/ufc-data/blob/main/METHODS.md"
RANK_HASH = "d63add2ae5c5bafafab56c5cddde9620ec7501cca48ca912d35565f73e31dd61"
RANK_SPECS = {
    "ranked_ufc_exposure": ("ranked_minutes",),
    "ranked_ufc_exposure_and_wins": ("ranked_minutes", "ranked_wins", "ranked_losses"),
}
BELLATOR = {"Bellator", "Bellator MMA"}
OTHER_MAJOR = {"Professional Fighters League", "Strikeforce", "WEC", "PRIDE",
               "ONE FC", "World Series of Fighting"}
WINDOWS = {"2019–22": ("2019", "2023"), "2023–24": ("2023", "2025"),
           "2025–26": ("2025", CUTOFF)}
AGE = ("age_light", "age_heavy")
UFC = ("ufc_bouts", "ufc_years", "ufc_minutes", "veteran_opponents", "inactive_years")
PRO = ("outside_bouts", "pro_years", "long_pro_career")
BRIDGE = ("established_bellator_early", "established_other_major_early")
SPECS = {
    "less_age": (.5, ()),
    "age_and_career_mileage_interaction": (1, ("age_x_pro_years", "age_x_ufc_minutes")),
    "confidence_by_experience_gap": (1, ("early_evidence_gap_offset",)),
    "no_age": (0, ()),
    "ufc_count_only": (1, ("ufc_bouts",)),
    "ufc_exposure": (1, UFC),
    "ufc_exposure_instead_of_age": (0, UFC),
    "pro_exposure_instead_of_age": (0, UFC + PRO),
    "age_plus_pro_exposure": (0, AGE + UFC + PRO),
    "age_plus_pro_and_promotion": (0, AGE + UFC + PRO + BRIDGE),
    "early_exposure_and_promotion": (1, ("ufc_early_bouts", "ufc_early_years") + BRIDGE),
}
RIDGE = 12
DRAWS = 4000
SEED = 12122026


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_text())


def lines(path):
    with path.open() as stream:
        return {row["fight_id"]: row for row in map(json.loads, stream)}


def years(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days / 365.25


def load_archive(path, profiles):
    """Match exact UFCStats IDs and keep dated, explicitly pro, non-UFC bouts."""
    matches = {}
    outside = defaultdict(list)
    canon_ufc = defaultdict(list)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for source_id, fighter_id in db.execute(
            "SELECT source_id,fighter_id FROM fighter_aliases WHERE source='ufcstats'"
        ):
            if source_id in matches and matches[source_id] != fighter_id:
                raise ValueError(f"Ambiguous archive identity {source_id}")
            matches[source_id] = fighter_id
        ids = {uid: matches[p.get("source_fighter_id")] for uid, p in profiles.items()
               if p.get("source_fighter_id") in matches}
        reverse = {fighter_id: uid for uid, fighter_id in ids.items()}
        if len(reverse) != len(ids):
            raise ValueError("Archive merges multiple UPSET fighters")
        for fighter_id, day, promotion in db.execute(
            """SELECT p.fighter_id, e.date, e.promotion
               FROM fighter_aliases a
               JOIN fight_participants p USING (fighter_id)
               JOIN fights f USING (fight_id)
               JOIN events e USING (event_id)
               WHERE a.source='ufcstats' AND e.date < '2026-12-05'
                 AND (f.bout_type='pro' OR (e.promotion='UFC' AND f.bout_type IS NULL))
               GROUP BY p.fighter_id,p.fight_id ORDER BY e.date,p.fight_id"""
        ):
            uid = reverse.get(fighter_id)
            if uid is None:
                continue
            date.fromisoformat(day)
            if promotion == "UFC":
                canon_ufc[uid].append(day)
            else:
                outside[uid].append((day, promotion))
    return ids, outside, canon_ufc


def load_ranked_fights(path, bouts):
    if digest(path) != RANK_HASH:
        raise ValueError("The UFC rankings table differs from the pinned input.")
    with path.open(newline="") as stream:
        external = {r["fight_id"]: r for r in csv.DictReader(stream)}
    scores = {}
    for bout in bouts:
        source_id = bout["fight_id"].split(":")[-1]
        row = external.get(source_id)
        if row is None and bout["source_url"]:
            row = external.get(bout["source_url"].rstrip("/").split("/")[-1])
        if row is None:
            continue
        if abs(years(row["event_date"], bout["event_date"])) > 1 / 365.25:
            continue
        ordered = orientation({"fighter_1": row["f1_name"], "fighter_2": row["f2_name"]}, bout["names"])
        if not ordered:
            continue
        flags = []
        for side in (1, 2):
            rank = row[f"f{side}_rank"]
            board = row[f"f{side}_rank_board_date"]
            flags.append(bool(rank and board and board < bout["event_date"] and 0 <= float(rank) <= 15))
        scores[bout["fight_id"]] = flags if ordered == 1 else flags[::-1]
    return scores


def archive_state(uid, day, first_ufc, archive, outside):
    external = outside.get(uid, ())
    pos = bisect_left(external, day, key=lambda item: item[0])
    before_debut = bisect_left(external, first_ufc or day, key=lambda item: item[0])
    promoters = Counter(p for _, p in external[:before_debut])
    bellator = sum(promoters[p] for p in BELLATOR)
    other_major = sum(promoters[p] for p in OTHER_MAJOR)
    return {
        "matched": uid in archive,
        "outside_bouts": pos,
        "outside_bouts_before_ufc": before_debut,
        "bellator_before_ufc": bellator,
        "other_major_before_ufc": other_major,
        "first_pro": min(first_ufc or day, external[0][0]) if pos else first_ufc,
    }


def fighter_state(uid, day, histories, profiles, archive, outside, ranked):
    prior = histories[uid]
    debut = prior[0][0] if prior else None
    bio = profiles.get(uid, {})
    born = bio.get("date_of_birth")
    age = years(born, day) if born else None
    raw = archive_state(uid, day, debut, archive, outside)
    pro_years = years(raw["first_pro"], day) if raw["first_pro"] else 0
    tenure = years(debut, day) if debut else 0
    inactivity = years(prior[-1][0], day) if prior else 0
    minutes = sum(seconds for _, seconds, _ in prior) / 60
    veteran_opponents = sum(veteran for _, _, veteran in prior)
    ranked_record = ranked[uid]
    return {
        "age": age, "age_over_32": max((age if age is not None else 32)-32, 0),
        "appearances": len(prior), "minutes": minutes, "first_ufc": debut,
        "ufc_years_raw": tenure, "pro_years_raw": pro_years, **raw,
        "observed_ranked_opponents": dict(ranked_record),
        "x": {
            "ufc_bouts": math.log1p(len(prior)), "ufc_years": math.log1p(tenure),
            "ranked_minutes": math.log1p(ranked_record["seconds"] / 1800),
            "ranked_wins": math.log1p(ranked_record["wins"]),
            "ranked_losses": math.log1p(ranked_record["losses"]),
            "ufc_minutes": math.log1p(minutes / 45),
            "veteran_opponents": math.log1p(veteran_opponents),
            "inactive_years": max(inactivity - 1, 0),
            "ufc_early_bouts": min(len(prior), 5),
            "ufc_early_years": min(tenure, 3),
            "outside_bouts": math.log1p(raw["outside_bouts"]),
            "pro_years": math.log1p(pro_years), "long_pro_career": max(pro_years - 10, 0),
            "established_bellator_early": float(raw["bellator_before_ufc"] >= 3 and len(prior) < 3),
            "established_other_major_early": float(raw["other_major_before_ufc"] >= 3 and len(prior) < 3),
        },
    }


def match_features(sides, division, weights, probability):
    a, b = sides
    x = {key: a["x"][key] - b["x"][key] for key in a["x"]}
    if not (a["matched"] and b["matched"]):
        x.update(dict.fromkeys(PRO + BRIDGE, 0.0))
    heavy = division in {"Heavyweight", "Light Heavyweight"}
    x["age_light"] = 0.0 if heavy else a["age_over_32"] - b["age_over_32"]
    x["age_heavy"] = a["age_over_32"] - b["age_over_32"] if heavy else 0.0
    offset = float(logit(np.clip(probability, 1e-9, 1 - 1e-9)))
    short, long = sorted(side["appearances"] for side in sides)
    x["early_evidence_gap_offset"] = offset if short <= 2 and long >= 5 else 0.0
    x["age_x_ufc_minutes"] = (
        a["age_over_32"] * a["x"]["ufc_minutes"] - b["age_over_32"] * b["x"]["ufc_minutes"])
    x["age_x_pro_years"] = (
        a["age_over_32"] * a["x"]["pro_years"] - b["age_over_32"] * b["x"]["pro_years"]
        if a["matched"] and b["matched"] else 0.0)
    return x, offset, sum(weights[key] * x[key] for key in AGE)


def build_rows(bouts, profiles, archive, outside, rank_flags, ratings, forecast, weights, case):
    histories = defaultdict(list)
    decisions = Counter()
    ranked = defaultdict(Counter)
    rows = []
    for day, day_bouts in groupby(bouts, key=lambda bout: bout["event_date"]):
        batch = list(day_bouts)
        for bout in batch:
            key, ids = bout["fight_id"], bout["fighter_ids"]
            rating = ratings[key]
            if rating["event_date"] != day or rating["fighter_ids"] != ids:
                raise ValueError(f"Archived forecast date or orientation differs for {key}")
            if bout["winner_id"] and rating["y"] != int(bout["winner_id"] == ids[0]):
                raise ValueError(f"Archived forecast outcome differs for {key}")
            sides = [fighter_state(uid, day, histories, profiles, archive, outside, ranked) for uid in ids]
            probability = forecast[key]["forecast"]
            x, offset, age = match_features(sides, bout["division"], weights, probability)
            counts = rating["prior_decisive_bouts"]
            rows.append({"day": day, "y": rating["y"], "sides": sides, "counts": counts,
                         "probability": probability, "offset": offset, "age": age, "x": x})
        for bout in batch:
            left, right = bout["fighter_ids"]
            seconds = bout["duration_seconds"] or 0
            flags = rank_flags.get(bout["fight_id"], (False, False))
            for i, (uid, opponent) in enumerate(((left, right), (right, left))):
                histories[uid].append((day, seconds, decisions[opponent] >= 5))
                if flags[1-i]:
                    ranked[uid]["bouts"] += 1
                    ranked[uid]["seconds"] += seconds
                    ranked[uid]["wins"] += bout["winner_id"] == uid
                    ranked[uid]["losses"] += bout["winner_id"] == opponent
        for bout in batch:
            if bout["winner_id"]:
                decisions.update(bout["fighter_ids"])
    day = case["event"]["date"]
    sides = [fighter_state(f["id"], day, histories, profiles, archive, outside, ranked) for f in case["fighters"]]
    p = case["forecast"]["probabilities"][0]
    x, offset, age = match_features(sides, case["division"], weights, p)
    example = {"sides": sides, "x": x, "offset": offset, "age": age, "probability": p}
    return rows, example, histories


def arrays(rows, columns, retained_age):
    x = np.array([[row["x"][k] for k in columns] for row in rows])
    offset = np.array([r["offset"] + (retained_age-1) * r["age"] for r in rows])
    return x, offset


def fit(rows, columns, retained_age):
    if not columns:
        return np.empty(0)
    x, offset = arrays(rows, columns, retained_age)
    y = np.array([r["y"] for r in rows])
    scale = np.sqrt(np.mean(x**2, axis=0))
    scale[scale == 0] = 1
    x /= scale

    def loss(beta):
        model = offset + x @ beta
        nll = np.logaddexp(0, model) - y * model
        return (nll.sum() + RIDGE / 2 * (beta @ beta),
                x.T @ (expit(model) - y) + RIDGE * beta)

    result = minimize(loss, np.zeros(len(columns)), jac=True, method="L-BFGS-B",
                      options={"ftol": 1e-13, "gtol": 1e-7})
    if not result.success:
        raise ValueError(result.message)
    return result.x / scale


def predict(rows, columns, retained_age, weights):
    x, offset = arrays(rows, columns, retained_age)
    return expit(offset + x @ weights)


def event_interval(days, values):
    if not len(values):
        return None
    _, index = np.unique(days, return_inverse=True)
    sums = np.bincount(index, weights=values)
    counts = np.bincount(index)
    rng = np.random.default_rng(SEED)
    draws = rng.integers(len(counts), size=(DRAWS, len(counts)))
    means = sums[draws].sum(axis=1) / counts[draws].sum(axis=1)
    return np.quantile(means, [.025, .975]).tolist()


def score(rows, p):
    y = np.array([r["y"] for r in rows])
    base = np.array([r["probability"] for r in rows])
    loss = -np.log(np.where(y, p, 1-p))
    delta = loss + np.log(np.where(y, base, 1-base))
    return {
        "bouts": len(y), "log_loss": float(loss.mean()), "brier": float(np.mean((p-y)**2)),
        "accuracy": float(np.where(p == .5, .5, (p > .5) == y).mean()),
        "delta_log_loss": float(delta.mean()),
        "delta_log_loss_event_date_bootstrap_95": event_interval([r["day"] for r in rows], delta),
    }


def wilson(wins, n):
    if not n:
        return None
    p = wins / n
    z = NormalDist().inv_cdf(.975)
    denom = 1 + z*z/n
    mid = (p + z*z/(2*n)) / denom
    margin = z*math.sqrt((p*(1-p) + z*z/(4*n))/n)/denom
    return [mid - margin, mid + margin]


def promotion_transition(rows, start):
    groups = defaultdict(list)
    for row in rows:
        if row["day"] < start or row["y"] is None:
            continue
        for i, side in enumerate(row["sides"]):
            if (not side["matched"] or side["appearances"] >= 3 or row["counts"][1-i] < 5):
                continue
            if side["bellator_before_ufc"] >= 3:
                group = "established_bellator"
            elif side["other_major_before_ufc"] >= 3:
                group = "established_other_major"
            elif side["outside_bouts_before_ufc"] >= 3:
                group = "other_archived_pro"
            else:
                group = "less_than_three_archived_outside"
            y = row["y"] if i == 0 else 1-row["y"]
            p = row["probability"] if i == 0 else 1-row["probability"]
            eligible = min(row["counts"]) >= 1
            groups[group].append((row["day"], y, p, eligible, side["appearances"]))
    output = {}
    for group, entries in sorted(groups.items()):
        wins = sum(r[1] for r in entries)
        known = [r for r in entries if r[3]]
        errors = np.array([r[1]-r[2] for r in known])
        output[group] = {
            "bouts": len(entries), "wins": wins, "win_rate": wins / len(entries),
            "win_rate_wilson_95": wilson(wins, len(entries)),
            "by_ufc_appearance": {str(i + 1): {"bouts": sum(r[4] == i for r in entries),
                                             "wins": sum(r[4] == i and r[1] for r in entries)} for i in range(3)},
            "forecasted_bouts": len(known), "wins_in_forecasted_bouts": sum(r[1] for r in known),
            "expected_wins_in_forecasted_bouts": sum(r[2] for r in known),
            "actual_minus_expected_event_date_bootstrap_95": event_interval([r[0] for r in known], errors),
        }
    return output


def early_favorite_calibration(rows):
    subset = []
    for r in rows:
        if not select_group(r):
            continue
        novice = int(r["counts"][0] > r["counts"][1])
        p = r["probability"] if novice == 0 else 1 - r["probability"]
        if .65 <= p < .75:
            subset.append((r["day"], r["y"] if novice == 0 else 1 - r["y"], p))
    residuals = np.array([won - probability for _, won, probability in subset])
    return {"bouts": len(subset), "actual_wins": sum(won for _, won, _ in subset),
            "expected_wins": sum(p for _, _, p in subset),
            "actual_minus_expected_event_date_bootstrap_95": event_interval(
                [day for day, _, _ in subset], residuals)}


def select_group(row):
    sizes = sorted(row["counts"])
    return sizes[0] <= 2 and sizes[1] >= 5


def coverage(rows, archive, outside, histories, canon_ufc):
    observed = [uid for uid, h in histories.items() if h]
    verified = [uid for uid in observed if uid in archive]
    overlaps = sum(bool(canon_ufc.get(uid)) and abs(years(histories[uid][0][0], canon_ufc[uid][0])) <= 1 / 365.25
                   for uid in verified)
    double_date = sum(len({day for day, _ in outside.get(uid, ())} & set(canon_ufc.get(uid, ())))
                      for uid in verified)
    return {
        "overlapping_outside_and_ufc_fighter_dates": double_date,
        "upset_fighters_seen": len(observed), "fighters_matched_by_ufcstats_id": len(verified),
        "fighters_with_ufc_debut_dates_agreeing_within_one_day": overlaps,
        "holdout_both_fighters_matched": sum(all(s["matched"] for s in r["sides"]) for r in rows),
        "holdout_both_fighters_have_archived_outside_bouts": sum(all(s["outside_bouts"] > 0 for s in r["sides"]) for r in rows),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--rankings", type=Path)
    parser.add_argument("--extract", type=Path, default=HERE / "career-inputs.json.gz")
    parser.add_argument("--output", type=Path, default=HERE / "analysis.json")
    args = parser.parse_args()
    adjustment = read(ADJUST / "manifest.json")
    forecast_file = ADJUST / "forecasts.jsonl"
    rating_file = RATING / "forecasts.jsonl"
    for path, manifest in ((forecast_file, adjustment), (rating_file, read(RATING / "manifest.json"))):
        if digest(path) != manifest["output_sha256"][path.name]:
            raise ValueError(f"Unexpected historical forecasts in {path}")
    with closing(sqlite3.connect(DB.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        profiles = {uid: json.loads(profile or "{}") for uid, profile in db.execute("SELECT id,profile FROM fighters")}
    case = read(CASE)
    bouts, meta = load_bouts(DB, CUTOFF)
    if args.archive or args.rankings:
        if not (args.archive and args.rankings):
            parser.error("Supply both the pinned archive and rankings to rebuild the extract.")
        if digest(args.archive) != CANON_HASH:
            raise ValueError("The Fight Canon database is not the pinned release.")
        archive, outside, canon_ufc = load_archive(args.archive, profiles)
        rank_flags = load_ranked_fights(args.rankings, bouts)
        subset = {"matched": sorted(archive), "outside": outside, "ufc": canon_ufc,
                  "rank_flags": rank_flags, "sources": [CANON_HASH, RANK_HASH]}
        packed = json.dumps(subset, sort_keys=True, separators=(",", ":")).encode()
        args.extract.write_bytes(gzip.compress(packed, mtime=0))
    with gzip.open(args.extract, "rt") as stream:
        subset = json.load(stream)
    if subset["sources"] != [CANON_HASH, RANK_HASH]:
        raise ValueError("Unexpected source versions in the research extract.")
    archive, outside, canon_ufc, rank_flags = (
        set(subset["matched"]), subset["outside"], subset["ufc"], subset["rank_flags"])
    rows, example, histories = build_rows(
        bouts, profiles, archive, outside, rank_flags, lines(rating_file), lines(forecast_file),
        adjustment["model"]["weights"], case,
    )
    eligible = [r for r in rows if min(r["counts"]) >= 1 and r["y"] is not None]
    train = [r for r in eligible if "2010" <= r["day"] < "2019"]
    holdout = [r for r in eligible if r["day"] >= "2019"]
    groups = {"all": holdout, **{name: [r for r in holdout if start <= r["day"] < end]
                                 for name, (start, end) in WINDOWS.items()},
              "early_ufc_vs_veteran": [r for r in holdout if select_group(r)]}
    results = {"5.3": {"metrics": {k: score(group, np.array([r["probability"] for r in group]))
                                   for k, group in groups.items()},
                       "garry_win_probability": 1 - example["probability"]}}
    rank_train = [r for r in train if r["day"] >= "2014"]
    for name, (retained_age, columns) in (SPECS | {k: (1, v) for k, v in RANK_SPECS.items()}).items():
        weight = fit(rank_train if name in RANK_SPECS else train, columns, retained_age)
        results[name] = {
            "retained_published_age_weight": retained_age,
            "fitted_coefficients": dict(zip(columns, weight.tolist())),
            "metrics": {k: score(group, predict(group, columns, retained_age, weight))
                        for k, group in groups.items()},
            "garry_win_probability": float(1 - predict([example], columns, retained_age, weight)[0]),
        }
    for side in example["sides"]:
        del side["x"]
    report = {
        "archive": {"release": CANON_URL, "sha256": CANON_HASH, "identity_join": "Exact UFCStats source ID",
                    "outside_history": "Fight Canon bouts explicitly marked professional, held strictly before the comparison date. Regional coverage is incomplete."},
        "rankings": {"documentation": RANK_SOURCE, "source": "N. Bair, UFC Data, version 0.1.1",
                     "license": "CC BY 4.0", "csv_sha256": RANK_HASH, "ranked_training_bouts": len(rank_train),
                     "joined_fights": len(rank_flags), "training_start": "2014-01-01",
                     "meaning": "Opponents ranked 0–15 on a board dated before the bout. Counts are limited to observed boards beginning in 2013."},
        "inputs": {p.name + suffix: digest(p) for p, suffix in (
            (DB, ""), (rating_file, "_v51"), (forecast_file, "_v53"), (CASE, ""), (args.extract, ""))},
        "method": {"model_baseline": "published 5.3 archived forecast", "trained_bouts": len(train),
                   "training": "2010–2018", "held_out": "2019–2026-11-07", "ridge": RIDGE,
                   "bootstrap_draws": DRAWS, "cluster": "event date", "held_out_bouts": len(holdout),
                   "source_bouts": meta["bouts"], "pre_fight_only": "No same-date bouts enter the inputs.",
                   "coverage_definition": "The archive marks pro bouts. A matched identity is not a certification of a complete career."},
        "coverage": coverage(holdout, archive, outside, histories, canon_ufc),
        "models": results,
        "65_to_75_percent_early_ufc_favorites_against_veterans": early_favorite_calibration(holdout),
        "career_example": {"names": [f["name"] for f in case["fighters"]], "pre_fight_date": case["event"]["date"],
                           "history": example["sides"], "baseline_garry_probability": 1 - example["probability"]},
        "promotion_transition": {start: promotion_transition(rows, start) for start in ("2010", "2019")},
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
