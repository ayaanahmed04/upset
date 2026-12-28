"""Read-only UFC 335 pilot grading. Run with UPSET's Python and an optional --results folder."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean

from upset.data.build_market_odds import fair
from upset.predictions.published_picks import load_frozen, score

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SLUG = "ufc-335"
PILOT_HASH = "35dd0f1c388f9eaeb2488204786eca74a48a496de8255f29d0c4d878abef3463"
MARKET_HASH = "489652562c13288dc16ea8ea78ef03c242a2c641d9f72988bfc78cd0a609cd2f"


def checked_json(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected fingerprint for {path}")
    return json.loads(data)


def first_round(bout, ids):
    if int(bout["round"]) <= 1:
        return None
    rows = [r for r in (bout.get("stat_lines") or {}).get("round_rows", []) if r["round_number"] == 1]
    by_id = {r["source_fighter_id"]: r for r in rows}
    if len(rows) != 2 or set(by_id) != set(ids):
        return None
    a, b = (by_id[i] for i in ids)
    controls = [r.get("control_seconds") for r in (a, b)]
    if not all(type(v) is int and 0 <= v <= 300 for v in controls):
        return None
    difference = controls[0] - controls[1]
    if abs(difference) >= 60:
        return "control_a" if difference > 0 else "control_b"
    for r in (a, b):
        if not (type(r.get("distance_attempted")) is int and type(r.get("sig_strikes_attempted")) is int
                and 0 <= r["distance_attempted"] <= r["sig_strikes_attempted"]):
            return None
    return "range" if 2 * sum(r["distance_attempted"] for r in rows) > sum(r["sig_strikes_attempted"] for r in rows) else "mixed"


def metrics(chances):
    if not chances:
        return {"bouts": 0}
    losses = [score(p) for p in chances]
    return {"bouts": len(chances), "log_loss": mean(x[0] for x in losses), "brier": mean(x[1] for x in losses)}


def evaluate(lock, pilot, prices, bouts):
    by_pair = {}
    for bout in bouts:
        key = frozenset(f["id"] for f in bout["fighters"])
        if key in by_pair:
            raise ValueError("Duplicate result for the same pair")
        by_pair[key] = bout
    branches = {tuple(r["fighters"]): r for r in pilot["bouts"]}
    lines = {frozenset(q["fighters"]): dict(zip(q["fighters"], q["american"], strict=True)) for q in prices}
    baseline, market, before_round, after_round = [], [], [], []
    detail = []
    for pick in lock["picks"]:
        ids = [f["id"] for f in pick["fighters"]]
        names = tuple(f["name"] for f in pick["fighters"])
        bout = by_pair.get(frozenset(ids))
        row = {"fighters": names}
        detail.append(row)
        if bout is None:
            row["status"] = "awaiting matched result"
            continue
        if bout.get("winner_id") not in ids or bout.get("scheduled_rounds") != pick["rounds"]:
            row["status"] = "no eligible decided result"
            continue
        winner = ids.index(bout["winner_id"])
        odds = lines[frozenset(names)]
        decimal = [1 + (o / 100 if o > 0 else 100 / -o) for o in (odds[n] for n in names)]
        p = fair(*decimal)
        if p is None:
            raise ValueError("Invalid frozen market")
        original = pick["probabilities"][winner]
        baseline.append(original)
        market.append(1-p if winner else p)
        row.update(status="scored", winner=names[winner])
        if names in branches:
            state = first_round(bout, ids)
            row["round_one_state"] = state
            if state:
                conditional = branches[names]["round_one_scenarios_first_fighter"]["win_a_given_state"][state]
                before_round.append(original)
                after_round.append(1-conditional if winner else conditional)
    return {"official": metrics(baseline), "market_on_same_bouts": metrics(market),
            "prefight_on_classified_bouts": metrics(before_round), "after_round_one": metrics(after_round),
            "details": detail}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, help="Reviewed UPSET results directory with its manifest")
    args = parser.parse_args()
    folder = args.results or ROOT / json.loads((ROOT / "data/published/current.json").read_text())["historical_results"]
    results = checked_json(folder / "results.json", json.loads((folder / "manifest.json").read_text())["results_sha256"])
    pilot = checked_json(HERE / "ufc-335-card-preview.json", PILOT_HASH)
    manifest, lock = load_frozen(ROOT / "data/published/picks" / SLUG)
    if manifest["picks_sha256"] != pilot["official_lock_sha256"]:
        raise ValueError("UPSET 335 lock differs from the pilot")
    prices = checked_json(ROOT / "src/upset/web/ufc_event_moneylines.json", MARKET_HASH)[SLUG]["bouts"]
    event = next((e for e in results["events"] if e["slug"] == SLUG and e["date"] == lock["event"]["date"]), {})
    print(json.dumps(evaluate(lock, pilot, prices, event.get("bouts", [])), indent=2))


if __name__ == "__main__":
    main()
