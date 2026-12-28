"""Run from any directory with UPSET's .venv/bin/python. Writes analysis.json beside this file."""
import csv
import hashlib
import io
import json
import math
import statistics
import zipfile
from collections import Counter, defaultdict
from datetime import date
from itertools import groupby
from pathlib import Path
from statistics import NormalDist

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit, ndtri

from upset.data.build_market_odds import fair, parse_time
from upset.ratings.data import load_bouts
from upset.ratings.resume_research import aligned_price

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
DATA = ROOT / "data/processed"
RATINGS = DATA / "overall_rating_v5_1_2026_11_10_reviewed_v3"
V52 = DATA / "forecast_adjustment_2026_11_12_v1"
V53 = DATA / "forecast_adjustment_2026_11_19_v1"
ODDS = DATA / "market_odds_2026_11_10_v3/odds.json"
BENCH = DATA / "rating_results_benchmark_2026_11_10_v2/predictions.jsonl"
DB = DATA / "research_2026_11_10_reviewed_v3/upset.sqlite"
ZIP = ROOT / "data/raw/ufc_market_odds_2026_11_10_v1/kaggle-odds.zip"
AS_OF = "2026-11-25"
CUTOFF = "2026-11-08"
DRAWS = 4000
SEED = 11252026
NORMAL = NormalDist()
SKILLS = ("striking", "wrestling", "grappling")
WINDOWS = {"all": ("2019", CUTOFF), "2019–22": ("2019", "2023"),
           "2023–24": ("2023", "2025"), "2025–26": ("2025", CUTOFF)}


def read(path):
    return json.loads(path.read_text())


def lines(path):
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def history_value(state, name):
    return state[name + "_sum"] / (2 + state[name + "_count"])


def put_price(state, key, residual):
    if residual is not None:
        state[key + "_sum"] += residual
        state[key + "_count"] += 1


def skill(row, weights, beta):
    values = {part["key"]: part.get("raw_score") for part in row["parts"]}
    z = [ndtri(np.clip(values[k] / 100, .0001, .9999)) if values.get(k) is not None else 0 for k in SKILLS]
    return beta * np.dot(weights, z)


def compact_grade(row, weights, beta):
    return {"grade": row["score"], "strength": row["forecast"]["strength"],
            "skill": skill(row, weights, beta), "n": row["bouts"]}


def alias_prices(case):
    """Reviewed single alias. Every pair and date must agree with the canonical matchup."""
    garry = case["profiles"][1]
    targets = {h["opponent"]: (h["date"], h["fight_id"]) for h in garry["history"]
               if h["opponent"] in ("Belal Muhammad", "Islam Makhachev")}
    targets["Yaroslav Amosov"] = (case["event"]["date"], None)
    books = defaultdict(list)
    with zipfile.ZipFile(ZIP) as archive, archive.open("UFC_betting_odds.csv") as contents:
        for row in csv.DictReader(io.TextIOWrapper(contents, encoding="utf-8-sig")):
            names = [row["fighter_1"], row["fighter_2"]]
            if "Ian Garry" not in names:
                continue
            side = names.index("Ian Garry")
            opponent = names[1-side]
            if opponent not in targets or row["source"] == "zewnetrzne":
                continue
            fight_day, _ = targets[opponent]
            if abs((date.fromisoformat(row["event_date"][:10]) - date.fromisoformat(fight_day)).days) > 1:
                continue
            moment = parse_time(row["adding_date"])
            if not moment or moment.date().isoformat() >= fight_day or moment.date().isoformat() > AS_OF:
                continue
            prices = [float(row["odds_1"]), float(row["odds_2"])]
            prob = fair(prices[side], prices[1-side])
            if prob is not None:
                books[opponent].append((moment, row["source"], prob))
    recovered = {}
    for opponent, captured in books.items():
        last = max(t.date() for t, _, _ in captured)
        prices = {}
        for t, book, prob in sorted(captured):
            if t.date() == last:
                prices[book] = prob
        recovered[opponent] = {"date": targets[opponent][0], "fight_id": targets[opponent][1],
                                "observed": last.isoformat(), "books": len(prices), "quotes": prices,
                                "minimum": min(prices.values()), "maximum": max(prices.values()),
                                "garry": statistics.median(prices.values())}
    assert set(recovered) == set(targets) and recovered["Yaroslav Amosov"]["fight_id"] is None
    return recovered


def side_features(state, grade):
    minutes = state["seconds"] / 60
    # log-odds correction for skill estimates still based on few observed minutes.
    return {"minutes_skill": -grade.get("skill", 0) * 15 / (15 + minutes),
            "opponent_performance": state["performance"] / (3 + state["performance_n"]),
            "outperformance": state["outperformance"] / (3 + state["performance_n"]),
            **{k: state[k+"_adjusted"]/(2 + state[k+"_weight"]) for k in ("strike_margin","control_margin")},
            "omit_debut": history_value(state, "later") - history_value(state, "all"),
            "strict_history": history_value(state, "strict") - history_value(state, "all"),
            "alias": history_value(state, "alias") - history_value(state, "all")}


def replay(case, recovered):
    rmanifest = read(RATINGS / "manifest.json")
    m53 = read(V53 / "manifest.json")
    weight = m53["model"]["history_weights"]["prior_market"]
    weights = rmanifest["model"]["skill_weights_striking_wrestling_grappling"]
    beta = rmanifest["forecast_model"]["beta"]
    grades_by_day = defaultdict(dict)
    for row in lines(RATINGS / "ratings.jsonl"):
        grades_by_day[row["event_date"]][row["fighter_id"]] = compact_grade(row, weights, beta)
    f51 = {r["fight_id"]: r for r in lines(RATINGS / "forecasts.jsonl")}
    f52, f53 = ({r["fight_id"]: r["forecast"] for r in lines(folder / "forecasts.jsonl")} for folder in (V52, V53))
    debut_edges = read(V52/"debut_edges.json")
    odds = read(ODDS)
    garry = case["profiles"][1]["id"]
    case_ids = [p["id"] for p in case["profiles"]]
    recovered_hist = {p["fight_id"]: p["garry"] for p in recovered.values() if p["fight_id"]}
    assert not (set(odds) & set(recovered_hist))
    bouts, meta = load_bouts(DB, CUTOFF)
    history = defaultdict(Counter)
    milestones, record, resume, price_types = defaultdict(dict), [], defaultdict(list), Counter()
    current = {}
    max_error = 0.
    for day, batch in groupby(bouts, key=lambda b: b["event_date"]):
        batch = list(batch)
        for b in batch:
            fid, ids = b["fight_id"], b["fighter_ids"]
            item = f51[fid]
            assert ids == item["fighter_ids"] and day == item["event_date"]
            sides = [side_features(history[i], current.get(i, {})) for i in ids]
            diff = {k: sides[0][k] - sides[1][k] for k in sides[0]}
            diff_hist = history_value(history[ids[0]], "all") - history_value(history[ids[1]], "all")
            max_error = max(max_error, abs(expit(logit(f52[fid]) + weight * diff_hist) - f53[fid]))
            row = {"id": fid, "day": day, "ids": ids, "y": item["y"], "count": item["prior_decisive_bouts"],
                   "visits": [int(history[i]["visits"]) for i in ids], "diff": diff,
                   "grade": [current.get(i, {}).get("grade") for i in ids],
                   "v51": item["forecast"], "v52": f52[fid], "v53": f53[fid],
                   "market": aligned_price(odds.get(fid), ids, day), "basis": odds.get(fid, {}).get("basis"),
                   "obs": odds.get(fid, {}).get("observed")}
            starts = []
            for uid,n in zip(ids,row["visits"]):
                edge = debut_edges.get(uid)
                starts.append(edge["edge"] * m53["model"]["decay"]**(n-1)
                              if n and edge and edge["date"] < day else 0.)
            row["sports_age"] = float(expit(logit(f52[fid]) - m53["model"]["weights"]["start"]*(starts[0]-starts[1])))
            record.append(row)
            for i, uid in enumerate(ids):
                if uid in case_ids:
                    orient = lambda p: (p if i == 0 else 1-p) if p is not None else None
                    resume[uid].append({"day": day, "opponent": b["names"][1-i], "opp_grade": row["grade"][1-i],
                                        "seconds": b["duration_seconds"], "won": b["winner_id"] == uid,
                                        "v51": orient(row["v51"]), "v52": orient(row["v52"]),
                                        "market": orient(row["market"]), "market_basis": row["basis"],
                                        "price_date": row["obs"]})
        # All opponent averages below are taken before this event date, including tournament nights.
        previous_margins = {uid: {k: history[uid][k+"_sum"] / (2 + history[uid][k+"_weight"])
                                  for k in ("strike_margin","control_margin")}
                            for b in batch for uid in b["fighter_ids"]}
        for b in batch:
            fid, ids = b["fight_id"], b["fighter_ids"]
            price = aligned_price(odds.get(fid), ids, day)
            entry = odds.get(fid, {})
            is_strict = price is not None and entry.get("observed") is not None and entry["observed"] < day
            if price is not None:
                price_types["timestamp_before_event" if is_strict else entry["basis"]] += 1
            extra = recovered_hist.get(fid)
            if extra is not None:
                assert garry in ids
                extra = extra if ids[0] == garry else 1 - extra
            strikes = [t["sig_strikes_landed"] for t in b["stats"]]
            controls = [t.get("control_seconds") for t in b["stats"]]
            duration = b["duration_seconds"]
            margin = {"strike_margin": (strikes[0]-strikes[1])/(sum(strikes)+12),
                      "control_margin": (controls[0]-controls[1])/duration if None not in controls and duration else None}
            exposure = min(duration / 900, 1)
            for i, uid in enumerate(ids):
                s = history[uid]
                for k, value in margin.items():
                    if value is None or exposure == 0:
                        continue
                    net = value if i == 0 else -value
                    s[k+"_sum"] = .85*s[k+"_sum"] + exposure*net
                    s[k+"_adjusted"] = .85*s[k+"_adjusted"] + exposure*(net+previous_margins[ids[1-i]][k])
                    s[k+"_weight"] = .85*s[k+"_weight"] + exposure
                for k in ("all", "later", "strict", "alias"):
                    s[k + "_sum"] *= .8
                    s[k + "_count"] *= .8
                sign = 1 if i == 0 else -1
                residual = None if price is None else sign * (logit(price) - logit(f52[fid]))
                put_price(s, "all", residual)
                put_price(s, "later", residual if s["visits"] else None)
                put_price(s, "strict", residual if is_strict else None)
                amended = sign * (logit(extra) - logit(f52[fid])) if extra is not None else residual
                put_price(s, "alias", amended)
                s["visits"] += 1
                s["seconds"] += b["duration_seconds"]
                y = f51[fid]["y"]
                if y is not None:
                    win = y if i == 0 else 1 - y
                    opp_strength = current.get(ids[1-i], {}).get("strength", 0.)
                    # How a neutral-strength fighter would fare against this opponent entering the fight.
                    s["performance"] = .8 * s["performance"] + win - expit(-opp_strength)
                    past_p = f53[fid] if i == 0 else 1-f53[fid]
                    s["outperformance"] = .8 * s["outperformance"] + win - past_p
                    s["performance_n"] = .8 * s["performance_n"] + 1
        for uid, grade in grades_by_day[day].items():
            current[uid] = grade
            if grade["n"] in (2, 5):
                milestones[uid][grade["n"]] = (day, grade["grade"])
    assert max_error < 1.1e-6, max_error
    sides = [side_features(history[i], current[i]) for i in case_ids]
    d = {k: sides[0][k] - sides[1][k] for k in sides[0]}
    cf = case["forecast"]
    p = cf["probabilities"][0]
    diff_history = history_value(history[case_ids[0]], "all") - history_value(history[case_ids[1]], "all")
    p_before_history = expit(logit(p) - weight * diff_history)
    case_row = {"v53": p, "v52": p_before_history, "diff": d, "count": [2, 12],
                "sports_age": p_before_history - cf["factors"]["start_effect"]}
    details = []
    for i in case_ids:
        details.append({"resume": resume[i], "seconds": int(history[i]["seconds"]), "grade": current[i],
                        "forecast_results_component": current[i]["strength"] - current[i]["skill"],
                        "rolling": {k: history_value(history[i], k) for k in ("all", "later", "strict", "alias")}})
    return record, milestones, case_row, details, max_error, dict(price_types), meta, m53


def eligible(r):
    return r["y"] is not None and min(r["count"]) >= 1


def novice_side(r, precise=False):
    for i, n in enumerate(r["count"]):
        if (n == 2 if precise else 1 <= n <= 2) and r["count"][1-i] >= (10 if precise else 8):
            return i
    return None


def metrics(y, p):
    y, p = np.asarray(y, float), np.asarray(p, float)
    correct = np.where(p == .5, .5, (p > .5) == y)
    loss = -np.log(np.where(y == 1, p, 1-p))
    return {"n": len(y), "log_loss": float(loss.mean()), "brier": float(np.mean((p-y)**2)),
            "accuracy": float(correct.mean())}


def ll(y, p):
    return -np.log(np.where(np.asarray(y) == 1, p, 1-np.asarray(p)))


def clustered_ci(days, values):
    if len(values) == 0:
        return None
    _, index = np.unique(days, return_inverse=True)
    totals = np.bincount(index, weights=values)
    counts = np.bincount(index)
    rng = np.random.default_rng(SEED)
    draws = rng.integers(len(counts), size=(DRAWS, len(counts)))
    dist = totals[draws].sum(axis=1) / counts[draws].sum(axis=1)
    return list(map(float, np.quantile(dist, [.025, .975])))


def wilson(wins, n):
    z = NORMAL.inv_cdf(.975)
    p, z2 = wins/n, z*z
    middle = (p + z2/(2*n))/(1+z2/n)
    half = z/(1+z2/n)*math.sqrt(p*(1-p)/n+z2/(4*n*n))
    return [middle-half, middle+half]


def calibration(oriented):
    if not oriented:
        return {"n": 0}
    y, p = zip(*oriented)
    win = sum(y)
    return {"n": len(y), "wins": win, "observed": win/len(y), "expected": statistics.mean(p),
            "observed_95_wilson": wilson(win, len(y)), **metrics(y,p)}


def train_coefficients(train, features):
    x = np.array([[r["diff"][k] for k in features] for r in train])
    offset = logit([r["v53"] for r in train])
    y = np.array([r["y"] for r in train])
    def objective(w):
        z = offset + x @ w
        return np.logaddexp(0, z).sum() - y @ z + (w @ w)/2, x.T @ (expit(z) - y) + w
    result = minimize(objective, np.zeros(len(features)), jac=True, method="L-BFGS-B")
    if not result.success:
        raise RuntimeError(result.message)
    return dict(zip(features, map(float, result.x)))


def compare(rows, probabilities, base_name="v53"):
    p = np.asarray(probabilities)
    y = np.asarray([r["y"] for r in rows])
    base = np.asarray([r[base_name] for r in rows])
    delta = ll(y,p) - ll(y,base)
    return {**metrics(y,p), "change": float(delta.mean()),
            "change_date_bootstrap_95": clustered_ci([r["day"] for r in rows], delta)}


def evaluate(records, case_row, hist_weight):
    train = [r for r in records if "2010" <= r["day"] < "2019" and eligible(r)]
    test = [r for r in records if r["day"] >= "2019" and eligible(r)]
    windows = {k: [r for r in test if start <= r["day"] < stop] for k,(start,stop) in WINDOWS.items()}
    windows["novice_vs_veteran"] = [r for r in test if novice_side(r) is not None]
    configs = {k: train_coefficients(train, cols) for k,cols in {
        "minutes_skill": ["minutes_skill"], "opponent_performance": ["opponent_performance"],
        "minutes_and_opponents": ["minutes_skill", "opponent_performance"],
        "beat_forecast": ["outperformance"], "opponent_adjusted_margins": ["strike_margin","control_margin"],
        "margins_and_results": ["strike_margin","control_margin","outperformance"]}.items()}
    configs.update({"omit_debut": {"omit_debut": hist_weight}, "strict_history": {"strict_history": hist_weight}})
    def predict(name, r):
        if name in ("v51","v52","v53","sports_age"):
            return r[name]
        if name == "halfway":
            return (.5+r["v53"])/2 if novice_side(r) is not None else r["v53"]
        return float(expit(logit(r["v53"]) + sum(r["diff"][k]*v for k,v in configs[name].items())))
    result = {}
    for name in ["v51", "sports_age", "v52", "v53", "halfway", *configs]:
        by_window = {}
        for k, rows in windows.items():
            by_window[k] = compare(rows, [predict(name,r) for r in rows])
        result[name] = {"windows": by_window, "weights": configs.get(name),
                        "garry": (1-predict(name,case_row)) if name != "v51" else None}
    bins = [(0.5,0.6),(0.6,0.65),(0.65,0.75),(0.75,1.01)]
    favorite = [(r["y"] if r["v53"]>=.5 else 1-r["y"], max(r["v53"],1-r["v53"])) for r in test]
    calibration_bins = {f"{lo:.2f}-{hi:.2f}": calibration([(y,p) for y,p in favorite if lo<=p<hi])
                        for lo,hi in bins}
    cohorts = {}
    for label, precise in [("1–2 vs 8+",False),("2 vs 10+",True)]:
        oriented = []
        for r in test:
            side = novice_side(r,precise)
            if side is not None:
                p, y = r["v53"], r["y"]
                oriented.append((y if side==0 else 1-y, p if side==0 else 1-p))
        cohorts[label] = {"all":calibration(oriented), "favored":calibration([(y,p) for y,p in oriented if p>.5]),
                          "65–75":calibration([(y,p) for y,p in oriented if .65<=p<.75]),
                          "65+":calibration([(y,p) for y,p in oriented if p>=.65])}
    grades = defaultdict(list)
    price_lifts = defaultdict(list)
    case_like = defaultdict(list)
    for r in test:
        delta = r["v53"]-r["sports_age"]
        if abs(delta)>=.15:
            price_lifts["all_gain_15pp"].append((r["y"] if delta>0 else 1-r["y"],r["v53"] if delta>0 else 1-r["v53"]))
        side = novice_side(r)
        if side is not None:
            orient = lambda p: p if side==0 else 1-p
            novice_p, novice_y = orient(r["v53"]), orient(r["y"])
            if novice_p - orient(r["sports_age"]) >= .15:
                price_lifts["novice_gain_15pp"].append((novice_y, novice_p))
            if .65<=novice_p<.75 and None not in r["grade"] and r["grade"][side]<r["grade"][1-side]:
                case_like["grade_favors_veteran"].append((novice_y,novice_p))
                if novice_p - orient(r["sports_age"])>=.15:
                    case_like["also_gain_15pp"].append((novice_y,novice_p))
        a,b = r["grade"]
        if a is None or b is None or a==b or r["v53"]==.5:
            continue
        aligned = (a>b) == (r["v53"]>.5)
        grades["agree" if aligned else "disagree"].append((int((r["v53"]>.5) == bool(r["y"])),
                                                           max(r["v53"],1-r["v53"])))
    return {"training":len(train), "scored":len(test),"candidates":result, "calibration":calibration_bins,
            "novices":cohorts,"badge_comparison":{k:calibration(v) for k,v in grades.items()},
            "historical_price_shift":{k:calibration(v) for k,v in price_lifts.items()},
            "closest_analogues":{k:calibration(case_like[k]) for k in ("grade_favors_veteran","also_gain_15pp")}}


def market_benchmark(records):
    by_id = {r["id"]: r for r in records}
    legacy = []
    for quote in lines(BENCH):
        r = by_id.get(quote["fight_id"])
        if not quote["market"] or not r or r["y"] is None:
            continue
        assert set(r["ids"]) == set(quote["fighter_ids"])
        p = quote["market"]["probability_a"]
        if r["ids"] != quote["fighter_ids"]:
            p = 1-p
        assert (r["y"] if r["ids"]==quote["fighter_ids"] else 1-r["y"]) == int(quote["winner_a"])
        legacy.append({**r, "market":p})
    timely = [r for r in records if r["day"] >= "2019" and eligible(r) and r["obs"] and r["obs"] < r["day"]]
    output = {}
    for label, rows in (("website_277",legacy),("archived_timed",timely)):
        y = [r["y"] for r in rows]
        output[label] = {k:compare(rows, [r[k] for r in rows], base_name="market") for k in ("v51","v52","v53","market")}
        output[label]["dates"] = [min(r["day"] for r in rows),max(r["day"] for r in rows)]
        output[label]["eligible_n"] = sum(eligible(r) for r in rows)
        pool = [float(expit((logit(r["v53"])+logit(r["market"]))/2)) for r in rows]
        output[label]["equal_log_odds_pool"] = {k:compare(rows,pool,base_name=k) for k in ("v53","market")}
        splits = [r for r in rows if (r["v53"]-.5)*(r["market"]-.5)<0]
        output[label]["disagreements"] = {"n":len(splits),"model_wins":sum((r["v53"]>.5)==bool(r["y"]) for r in splits)}
        for threshold in (.20,.30):
            gap = [r for r in rows if abs(r["v53"]-r["market"])>=threshold]
            if gap:
                output[label][f"gap_{threshold}"] = {k:compare(gap,[r[k] for r in gap],base_name="market")
                                                      for k in ("v53","market")}
    overlap = set(r["id"] for r in legacy) & set(r["id"] for r in timely)
    output["common_bouts"] = len(overlap)
    for label, rows in (("legacy_price",legacy),("strict_consensus_price",timely)):
        matched = [r for r in rows if r["id"] in overlap]
        output.setdefault("common",{})[label] = {k:compare(matched,[r[k] for r in matched],base_name="market")
                                                 for k in ("v53","market")}
    assert output["website_277"]["v53"]["n"] == 277
    return output


def main():
    case = read(OUT / "case.json")
    recovered = alias_prices(case)
    records, milestones, case_row, details, error, types, meta, manifest = replay(case,recovered)
    weight = manifest["model"]["history_weights"]["prior_market"]
    result = evaluate(records, case_row, weight)
    result["market"] = market_benchmark(records)
    result["milestones"] = {}
    second = [(i,m[2][1]) for i,m in milestones.items() if 2 in m and "2019" <= m[2][0] < CUTOFF]
    result["second_appearance_grades"] = {"fighters":len(second),"distribution":dict(sorted(Counter(g for _,g in second).items())),
                                          "at_least_85":[{"id":i,"grade":g,"name":meta["fighter_labels"][i]}
                                                          for i,g in second if g>=85]}
    for cut in (80,85,87):
        ids = [m for m in milestones.values() if 2 in m and "2019"<=m[2][0]<"2024" and m[2][1]>=cut]
        returned = [m for m in ids if 5 in m]
        result["milestones"][cut] = {"qualified":len(ids), "reached_five":len(returned),
                                     "held_threshold":sum(m[5][1]>=cut for m in returned),
                                     "mean_second":statistics.mean(m[2][1] for m in returned) if returned else None,
                                     "mean_fifth":statistics.mean(m[5][1] for m in returned) if returned else None}
    factors = case["forecast"]["factors"]
    raw_a = float(expit((details[0]["grade"]["strength"] - details[1]["grade"]["strength"])/
                      math.sqrt(1+3*sum(p["rating"]["forecast"]["variance"] for p in case["profiles"])/math.pi**2)))
    scaled_a = float(expit(manifest["model"]["weights"]["forecast"]*logit(raw_a)))
    before_start = case_row["v52"] - factors["start_effect"]
    assert abs((before_start-scaled_a)-factors["age_effect"])<.00011
    result["case"] = {"garry_stages":{"base":1-raw_a, "rescaled":1-scaled_a,
                       "after_age":1-before_start, "after_debut":1-case_row["v52"], "served":1-case_row["v53"]},
                       "alias_recovered":recovered, "fighters":details,
                       "garry_equal_log_odds_pool":float(expit((logit(1-case_row["v53"])+logit(recovered["Yaroslav Amosov"]["garry"]))/2)),
                       "garry_if_past_alias_fixed":float(1-expit(logit(case_row["v53"])+weight*case_row["diff"]["alias"])),
                       "past_price_difference":case_row["diff"],"prior_price_weight":weight}
    result["badge_track"] = read(RATINGS/"evaluation.json")["track_record"]
    result["published"] = case["published_records"]
    result["integrity"] = {"event_day_embargo":True, "cutoff_exclusive":CUTOFF,"case_known_through":AS_OF,
        "db_bouts":meta["bouts"], "first_day":meta["first_event"], "last_day":meta["latest_event"],
        "max_absolute_rebuild_error":float(error),"training_years":"2010–2018", "interval_date_draws":DRAWS,
        "interval_seed":SEED,"market_price_types_all_years":types,
        "input_sha256":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
            (DB,ODDS,BENCH,ZIP,RATINGS/"ratings.jsonl",RATINGS/"forecasts.jsonl",V52/"forecasts.jsonl",
             V53/"forecasts.jsonl",V53/"manifest.json",OUT/"case.json")}}
    assert result["scored"] == manifest["metrics"]["test"]["adjusted"]["bouts"]
    assert abs(result["candidates"]["v53"]["windows"]["all"]["log_loss"]-manifest["metrics"]["test"]["adjusted"]["log_loss"])<.00001
    (OUT/"analysis.json").write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
    print(f"Rebuilt {len(records)} forecasts. Scored {result['scored']}. Maximum release error {error:.8f}.")

if __name__ == "__main__":
    main()
