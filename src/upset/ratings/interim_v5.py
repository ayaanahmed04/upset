"""Carry UPSET Rating v5.1 forward through cards known only from official results.

A full rebuild needs each new card's fight statistics (the reviewed Cito refresh). Until then this
applies the rating's own update rule to the official results: the results part moves exactly as the
v5 replay would move it (same variance growth, finish/close weights, pass rule and win/loss holds),
and the skills part stays where it was, because there are no new statistics yet. The forecast
strengths are updated the same way without the pass rule, as in the forecast replay.

The output is a new snapshot folder: the original ratings plus one row per fighter per new card, with
`interim` in the manifest naming the base snapshot and the results file. The next full rebuild
replaces it.

    python -m upset.ratings.interim_v5 --snapshot data/processed/overall_rating_v5_1_2026_11_10_reviewed_v3 \
        --results data/processed/official_results_2026_11_16_v1 --output data/processed/overall_rating_v5_1_interim_2026_11_16_v1
"""

import argparse
import hashlib
import json
import math
import shutil
from collections import defaultdict
from datetime import date
from itertools import groupby
from pathlib import Path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sigmoid(x):
    return 1 / (1 + math.exp(-x)) if x >= 0 else math.exp(x) / (1 + math.exp(x))


def years(a, b):
    return max(0., (date.fromisoformat(b) - date.fromisoformat(a)).days / 365.25)


def method_kind(method):
    text = (method or "").casefold()
    if text.startswith(("ko", "tko", "submission")) or "doctor" in text:
        return "finish"
    if "split" in text or "majority" in text:
        return "close"
    if "decision" in text:
        return "decision"
    return "other"


def stars_for(score, stars):
    for level in stars["levels"]:
        if score >= level["min_score"]:
            return level["stars"], level["label"]
    return stars["bottom"]["stars"], stars["bottom"]["label"]


def carry_forward(rows, bouts, manifest):
    """rows: existing v5 rows (date order per fighter). bouts: results-only bouts after the snapshot.
    Returns the new rows in the same format."""
    model, scale, star_levels = manifest["model"], manifest["scale"], manifest["stars"]
    fmodel = manifest.get("forecast_model") or model
    weight = {"finish": model["w_finish"], "decision": 1., "close": model["w_close"], "other": .5}
    fweight = {"finish": fmodel["w_finish"], "decision": 1., "close": fmodel["w_close"], "other": .5}
    per_unit, center, skill_center = scale["points_per_unit"], scale["center_strength"], scale["skill_center"]
    latest = {}
    for row in rows:
        latest[row["fighter_id"]] = row

    def score_of(strength):
        return int(min(scale["cap"], max(scale["floor"], math.floor(scale["center_score"] + per_unit * (strength - center) + .5))))

    def state(uid):
        row = latest.get(uid)
        if row is None:
            return {"strength": 0., "skill": 0., "variance": model["v0"], "date": None,
                    "f_strength": 0., "f_variance": fmodel["v0"], "row": None, "bouts": 0}
        return {"strength": row["strength"], "skill": row["skills_term"], "variance": row["variance"], "date": row["event_date"],
                "f_strength": row["forecast"]["strength"], "f_variance": row["forecast"]["variance"], "row": row,
                "bouts": row["bouts"]}

    new_rows, bout_count = [], defaultdict(int)
    for day, batch in groupby(sorted(bouts, key=lambda b: (b["date"], b["id"])), key=lambda b: b["date"]):
        batch = list(batch)
        updates = defaultdict(list)
        f_updates = defaultdict(list)
        pre_shown = {}
        for bout in batch:
            ids = [f["id"] for f in bout["fighters"]]
            for uid in ids:
                bout_count[uid] += 1
            if bout.get("winner_id") is None:
                continue
            kind = method_kind(bout["method"])
            st = [state(uid) for uid in ids]
            for uid, s in zip(ids, st):
                pre_shown[uid] = s["strength"]
            var = [min(model["v0"], s["variance"] + model["tau2"] * (years(s["date"], day) if s["date"] else 0)) for s in st]
            fvar = [min(fmodel["v0"], s["f_variance"] + fmodel["tau2"] * (years(s["date"], day) if s["date"] else 0)) for s in st]
            for strengths, variances, w_table, out in (([s["strength"] for s in st], var, weight, updates),
                                                       ([s["f_strength"] for s in st], fvar, fweight, f_updates)):
                g = 1 / math.sqrt(1 + 3 * sum(variances) / math.pi ** 2)
                w = w_table[kind]
                for side, uid in enumerate(ids):
                    y = int(bout["winner_id"] == uid)
                    q = sigmoid(g * (strengths[side] - strengths[1 - side]))
                    post_v = 1 / (1 / variances[side] + w * g * g * q * (1 - q))
                    out[uid].append({"delta": post_v * w * g * (y - q), "post_v": post_v, "opponent_id": ids[1 - side],
                                     "outcome": "win" if y else "loss", "fight_id": bout["id"], "method_kind": kind})
        strength, variance = {}, {}
        for uid, changes in updates.items():
            strength[uid] = state(uid)["strength"] + sum(c["delta"] for c in changes)
            variance[uid] = min(c["post_v"] for c in changes)
        passed, holds = defaultdict(list), {}
        for uid, changes in updates.items():                      # pass rule: the winner ends at least level
            for c in changes:
                opp = c["opponent_id"]
                if c["outcome"] == "win" and strength[opp] > strength[uid]:
                    gap = strength[opp] - strength[uid]
                    strength[uid] += gap / 2 + 1e-6
                    strength[opp] -= gap / 2 + 1e-6
                    passed[uid].append(opp)
        for uid, changes in updates.items():                      # a win never lowers, a loss never raises
            outcomes = {c["outcome"] for c in changes}
            before = pre_shown[uid] if latest.get(uid) else None
            if before is None or len(outcomes) != 1:
                continue
            if outcomes == {"win"} and strength[uid] < before:
                strength[uid], holds[uid] = before, "held_after_win"
            elif outcomes == {"loss"} and strength[uid] > before:
                strength[uid], holds[uid] = before, "held_after_loss"
        for uid, changes in updates.items():
            prev = latest.get(uid)
            skill = prev["skills_term"] if prev else 0.
            fs = state(uid)["f_strength"] + sum(c["delta"] for c in f_updates[uid])
            fv = min(c["post_v"] for c in f_updates[uid])
            score = score_of(strength[uid])
            stars, tier = stars_for(score, star_levels)
            n = (prev["bouts"] if prev else 0) + bout_count[uid]
            sd_points = per_unit * math.sqrt(variance[uid])
            results = strength[uid] - skill
            results_points = per_unit * (results - (center - skill_center))
            parts = [dict(p) for p in (prev["parts"] if prev else []) if p["key"] != "results"]
            decisive = next((p["metrics"]["decisive_ufc_bouts"] for p in (prev["parts"] if prev else []) if p["key"] == "results"), 0)
            parts.append({"key": "results", "label": "Results",
                          "score": int(min(scale["cap"], max(scale["floor"], math.floor(scale["center_score"] + results_points + .5)))),
                          "raw_score": round(results, 6),
                          "metrics": {"results_points": round(results_points, 3), "decisive_ufc_bouts": decisive + len(changes)}})
            previous = prev["score"] if prev else None
            row = {"fighter_id": uid, "event_date": day, "fight_ids": [c["fight_id"] for c in changes],
                   "bouts": n, "provisional": n < scale.get("provisional_below", 4),
                   "confidence": "low" if n < 4 else "medium" if n < 8 else "high",
                   "score": score, "change": None if previous is None else score - previous, "previous_score": previous,
                   "peak": score if prev is None else max(prev["peak"], score), "stars": stars, "tier": tier,
                   "strength": round(strength[uid], 6), "variance": round(variance[uid], 6),
                   "uncertainty_points": round(sd_points, 2),
                   "range": [max(scale["floor"], score - round(sd_points)), min(scale["cap"], score + round(sd_points))],
                   "contributions": {"skills": prev["contributions"]["skills"] if prev else 0., "results": round(results_points, 2)},
                   "skills_term": round(skill, 6), "results_term": round(results, 6),
                   "fights": [{k: c[k] for k in ("fight_id", "opponent_id", "outcome", "method_kind")} for c in changes],
                   "last_outcomes": [c["outcome"] for c in changes], "passed": passed[uid],
                   "outcome_hold": holds.get(uid), "locked_by": [], "division": prev.get("division") if prev else None,
                   "parts": parts, "forecast": {"strength": round(fs, 6), "variance": round(fv, 6)},
                   "interim": "official result; fight statistics not imported yet"}
            if len(changes) == 1:
                row["fight_id"] = changes[0]["fight_id"]
            new_rows.append(row)
        for row in new_rows:
            if row["event_date"] == day:
                latest[row["fighter_id"]] = row
                bout_count[row["fighter_id"]] = 0
    return new_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit(f"{args.output} exists; write a new version instead.")
    manifest = json.loads((args.snapshot / "manifest.json").read_text())
    rows = [json.loads(line) for line in open(args.snapshot / "ratings.jsonl")]
    official = json.loads((args.results / "results.json").read_text())
    bouts = [{**b, "date": e["date"]} for e in official["events"] if e["date"] >= manifest["before_exclusive"]
             for b in e["bouts"]]
    if not bouts:
        raise SystemExit("No official results after the snapshot; nothing to carry forward.")
    added = carry_forward(rows, bouts, manifest)
    order = defaultdict(list)
    for row in rows + added:
        order[row["fighter_id"]].append(row)
    latest_event = max(b["date"] for b in bouts)
    args.output.mkdir(parents=True)
    with (args.output / "ratings.jsonl").open("w") as out:
        for uid in sorted(order):
            for row in sorted(order[uid], key=lambda r: r["event_date"]):
                out.write(json.dumps(row, sort_keys=True) + "\n")
    for name in ("evaluation.json", "forecasts.jsonl"):
        shutil.copyfile(args.snapshot / name, args.output / name)
    base_hash = digest(args.snapshot / "manifest.json")
    after = date.fromisoformat(latest_event).toordinal() + 1
    new_manifest = {**manifest, "revision": manifest.get("revision", "5.0") + "+interim",
                    "latest_event": latest_event, "before_exclusive": date.fromordinal(after).isoformat(),
                    "input_sha256": {**manifest["input_sha256"], str(args.results / "results.json"): digest(args.results / "results.json")},
                    "output_sha256": {name: digest(args.output / name) for name in ("ratings.jsonl", "evaluation.json", "forecasts.jsonl")},
                    "interim": {"base_snapshot": str(args.snapshot), "base_manifest_sha256": base_hash,
                                "results": str(args.results), "bouts": len(bouts), "rows_added": len(added),
                                "rule": "v5 results update from official results; skills unchanged until stats are imported",
                                "tool": "src/upset/ratings/interim_v5.py"}}
    (args.output / "manifest.json").write_text(json.dumps(new_manifest, indent=1) + "\n")
    print(json.dumps(new_manifest["interim"], indent=1))


if __name__ == "__main__":
    main()
