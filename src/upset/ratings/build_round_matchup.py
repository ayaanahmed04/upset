"""Build and evaluate the round model using the reviewed local release."""

import argparse
import json
import math
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from itertools import groupby
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from upset.ratings import round_research as rr
from upset.ratings import round_scoring as judges
from upset.ratings.age_sensitivity import CARD, REFERENCE, read_lock
from upset.ratings.build_forecast_adjustment import digest, score
from upset.ratings.resume_research import ARCHIVE, BRIDGE, DB, RATING, json_lines
from upset.ratings.round_matchup import (
    CONTROL_A,
    CONTROL_B,
    FINISH_A,
    FINISH_B,
    FLIP,
    MIXED,
    RANGE,
    START,
    VERSION,
    RoundMatchup,
    Tendencies,
)
from upset.ratings.situational_research import bootstrap
from upset.ratings.v5_adjustments_research import logit

FORMATS = {"3 Rnd (5-5-5)": 3, "5 Rnd (5-5-5-5-5)": 5}


def observed_round(line):
    a, b = line["rows"]
    if line["minutes"] != 5:
        return None
    for row in (a, b):
        fields = (
            "distance_attempted",
            "sig_strikes_attempted",
            "distance_landed",
            "control_seconds",
        )
        if (
            any(row.get(k) is None or row[k] < 0 for k in fields)
            or row["control_seconds"] > 300
        ):
            return None
        if (
            not row["distance_landed"]
            <= row["distance_attempted"]
            <= row["sig_strikes_attempted"]
        ):
            return None
    control = a["control_seconds"] - b["control_seconds"]
    attempts = a["sig_strikes_attempted"] + b["sig_strikes_attempted"]
    if abs(control) >= 60:
        state = CONTROL_A if control > 0 else CONTROL_B
    elif 2 * (a["distance_attempted"] + b["distance_attempted"]) > attempts:
        state = RANGE
    else:
        state = MIXED
    return (state, (a["distance_landed"] - b["distance_landed"]) / 5)


def gather():
    fights, totals = rr.load_fights(DB)
    staged, _, conflicts = rr.load_rounds(BRIDGE, ARCHIVE, fights)
    good, audit = rr.audit(staged, totals, fights, conflicts)
    picks = {r["fight_id"]: r for r in json_lines(RATING / "forecasts.jsonl")}
    adjusted = {
        r["fight_id"]: r["forecast"] for r in json_lines(REFERENCE / "forecasts.jsonl")
    }
    games, skipped = [], Counter()
    with closing(sqlite3.connect(DB)) as db:
        for fid, day, body in db.execute(
            "select id,event_date,payload from fights order by event_date,id"
        ):
            if fid not in good or day < rr.ROUND_RULES_FROM:
                continue
            fight, payload = fights[fid], json.loads(body)
            ids = fight["ids"]
            result = payload.get("reviewed_result") or payload
            winner_name, method = (
                result.get("winner_name"),
                result.get("result_method") or "",
            )
            if winner_name not in fight["names"]:
                skipped["no_decided_winner"] += 1
                continue
            winner = fight["names"].index(winner_name)
            decision = method.startswith("Decision")
            if not decision and not method.startswith(("KO", "TKO", "Submission")):
                skipped["unsupported_result"] += 1
                continue
            formats = {totals[fid][u].get("source_time_format") for u in ids}
            fmt = FORMATS.get(next(iter(formats))) if len(formats) == 1 else None
            if not fmt and formats != {"5 min rounds"}:
                skipped["nonstandard_format"] += 1
                continue
            lines = rr.round_lines(fight, good[fid])
            if not 1 <= len(lines) <= (fmt or 5) or (
                decision and fmt and len(lines) != fmt
            ):
                skipped["unsupported_length"] += 1
                continue
            seq = [observed_round(line) for line in lines]
            if not decision:
                seq[-1] = (FINISH_A if winner == 0 else FINISH_B, 0.0)
            if any(s is None for s in seq):
                skipped["incomplete_or_missing_stats"] += 1
                continue
            if not fmt:
                skipped["unknown_schedule_history_only"] += 1
            item = picks.get(fid)
            p = None
            if (
                item
                and item["y"] is not None
                and min(item["prior_decisive_bouts"]) >= 1
            ):
                same = item["fighter_ids"] == ids
                if not same and item["fighter_ids"][::-1] != ids:
                    raise ValueError("Mismatched corners: " + fid)
                if int(winner == 0) != (item["y"] if same else 1 - item["y"]):
                    raise ValueError("Inconsistent winner: " + fid)
                p = adjusted[fid] if same else 1 - adjusted[fid]
            games.append(
                {
                    "day": day,
                    "ids": ids,
                    "fmt": fmt,
                    "seq": seq,
                    "y": int(winner == 0),
                    "p": p,
                    "decision": decision,
                    "vectors": [judges.difference(*line["rows"]) for line in lines],
                }
            )
    return games, {
        "round_audit": dict(audit),
        "excluded_or_history_only": dict(skipped),
    }


def league_counts(train):
    league = defaultdict(lambda: [0] * 6)
    for g in train:
        for reverse in (False, True):
            prev = START
            for n, (s, _) in enumerate(g["seq"], 1):
                state = FLIP[s] if reverse else s
                for length in (0, g["fmt"]):
                    for context in ("*", prev):
                        league[f"{length}/{n}/{context}"][state] += 1
                prev = state
    return dict(league)


def mirror(sequence):
    return [(FLIP[s], -v) for s, v in sequence]


def fit_logistic(xs, ys):
    x, y = np.array(xs), np.array(ys)

    def objective(w):
        z = x @ w
        return np.sum(np.logaddexp(0, z) - y * z) + w @ w / 2, x.T @ (expit(z) - y) + w

    result = minimize(objective, np.zeros(x.shape[1]), jac=True, method="L-BFGS-B")
    if not result.success:
        raise ValueError(result.message)
    return result.x.tolist()


def build(games):
    train = [g for g in games if "2010" <= g["day"] < "2019" and g["fmt"]]
    # Official decision outcomes fit a scoring proxy on training years only.
    judge_w = judges.fit(
        [(np.array(g["vectors"]), ("win", g["y"])) for g in train if g["decision"]]
    )
    parameters = {
        "league": league_counts(train),
        "evaluation_from": "2019-01-01",
        "data_through": games[-1]["day"],
        "judge_weights": judge_w.tolist(),
    }
    model = RoundMatchup(parameters)
    fighters, history = defaultdict(Tendencies), defaultdict(list)
    score_x, score_y, finish_x, finish_y = [], [], [], []
    tested = []
    for day, items in groupby(games, key=lambda g: g["day"]):
        items = list(items)
        for g in items:
            p, length = g["p"], g["fmt"]
            if p is None or not length or day < "2010":
                continue
            a, b = [fighters[u] for u in g["ids"]]
            if not a.bouts or not b.bouts:
                continue
            prev = START
            if day < "2019":
                for n, (state, _) in enumerate(g["seq"], 1):
                    if state < 4:
                        edge = a.distance_margin(n, prev) - b.distance_margin(
                            n, FLIP[prev]
                        )
                        score_x.append(model.score_features(p, state, edge))
                        score_y.append(float(expit(g["vectors"][n - 1] @ judge_w)))
                    else:
                        raw = model.raw(a, b, length, n, prev)
                        finish_x.append(
                            [logit(p), math.log(raw[FINISH_A] / raw[FINISH_B])]
                        )
                        finish_y.append(int(state == FINISH_A))
                    prev = state
            else:
                if "score_weights" not in parameters:
                    parameters.update(
                        score_weights=fit_logistic(score_x, score_y),
                        finish_weights=fit_logistic(finish_x, finish_y),
                    )
                forecast = model.forecast(a, b, p, length)
                state_ll, pooled_ll = [], []
                for n, (state, _) in enumerate(g["seq"], 1):
                    state_ll.append(
                        -math.log(model.transition(a, b, length, n, prev, p)[state])
                    )
                    pooled_ll.append(
                        -math.log(model.population(length, n, prev)[state])
                    )
                    prev = state
                tested.append(
                    {
                        "day": day,
                        "length": length,
                        "y": g["y"],
                        "base": p,
                        "model": forecast["win_a"],
                        "state_loss": state_ll,
                        "league_state_loss": pooled_ll,
                        "decision": g["decision"],
                        "p_decision": forecast["decision"],
                    }
                )
        # Same-day tournaments cannot feed one bout's stats into another prediction.
        for g in items:
            for uid, seq in zip(g["ids"], (g["seq"], mirror(g["seq"]))):
                fighters[uid].add(seq, model)
                history[uid].append([day, seq])
    evaluation = {}
    for length in (3, 5):
        rows = [r for r in tested if r["length"] == length]
        n = sum(len(r["state_loss"]) for r in rows)
        evaluation[str(length)] = {key: score(rows, key) for key in ("base", "model")}
        evaluation[str(length)].update(
            change_95pct=bootstrap(
                rows, [r["base"] for r in rows], [r["model"] for r in rows], draws=2000
            ),
            rounds=n,
            state_loss=sum(sum(r["state_loss"]) for r in rows) / n,
            league_state_loss=sum(sum(r["league_state_loss"]) for r in rows) / n,
            went_to_decision=sum(r["decision"] for r in rows) / len(rows),
            predicted_decision=sum(r["p_decision"] for r in rows) / len(rows),
        )
    return parameters, history, evaluation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    out = parser.parse_args().output
    if out.exists():
        parser.error("Choose a new release folder.")
    card = read_lock(CARD)
    reference = digest(REFERENCE / "manifest.json")
    if reference != card["model"]["forecast_adjustment"]["manifest_sha256"]:
        raise ValueError("Forecast differs from the locked reference.")
    inputs = json.loads((REFERENCE / "manifest.json").read_text())
    expected = {
        p: inputs["inputs"]["history_sources"][str(p)]
        for p in (
            DB,
            RATING / "forecasts.jsonl",
            BRIDGE / "bout_matches.jsonl",
            BRIDGE / "round_stats_staged.jsonl",
            ARCHIVE / "rounds_staged.jsonl",
        )
    }
    expected[REFERENCE / "forecasts.jsonl"] = inputs["output_sha256"]["forecasts.jsonl"]
    if any(digest(p) != value for p, value in expected.items()):
        raise ValueError("Round inputs differ from reviewed release.")
    games, coverage = gather()
    parameters, history, evaluation = build(games)
    out.mkdir(parents=True)
    outputs = {}
    for name, data in (
        ("parameters.json", parameters),
        ("history.json", history),
        (
            "evaluation.json",
            {
                "train": "2010–2018",
                "test": "2019 onward",
                "formats": evaluation,
                **coverage,
            },
        ),
    ):
        path = out / name
        path.write_text(
            json.dumps(data, separators=(",", ":"), sort_keys=True, allow_nan=False)
            + "\n"
        )
        outputs[name] = digest(path)
    manifest = {
        "version": VERSION,
        "database_sha256": expected[DB],
        "forecast_sha256": reference,
        "inputs": {str(k): v for k, v in expected.items()},
        "outputs": outputs,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(evaluation, indent=2))


if __name__ == "__main__":
    main()
