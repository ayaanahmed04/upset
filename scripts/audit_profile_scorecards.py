"""Check the profile score sheets and test the round model with every reviewed bout held out.

Run from the repository root with .venv/bin/python scripts/audit_profile_scorecards.py.
The reviewed sample is selected for coverage of particular fighters and events.
"""

import json
import sqlite3
import unicodedata
from collections import Counter
from pathlib import Path

from upset.ratings import round_research, round_scoring

DATA = Path("data/processed")
DATABASE = DATA / "research_2026_11_10_reviewed_v3/upset.sqlite"
BRIDGE = DATA / "cito_archive_bridge_v2"
CURRENT = DATA / "cito_current_2026_11_10_reviewed_v3"
RESULTS = DATA / "official_results_2026_11_16_v1/results.json"


def scorecards():
    source = Path("src/upset/web/research_events.js").read_text()
    body = source.split("const OFFICIAL_SCORECARDS = ", 1)[1]
    return json.JSONDecoder().raw_decode(body)[0]


def sign(value):
    return (value > 0) - (value < 0)


def normalized(name):
    return "".join(ch for ch in unicodedata.normalize("NFKD", name).lower() if ch.isalnum())


def validate(cards):
    results = {}
    with sqlite3.connect(f"file:{DATABASE}?mode=ro", uri=True) as db:
        for fid, day, payload in db.execute("SELECT id,event_date,payload FROM fights"):
            if fid not in cards:
                continue
            fight = json.loads(payload)
            result = fight.get("reviewed_result") or fight
            sides = {fight[f"fighter_{i}_name"]: fight[f"upset_fighter_{i}_id"] for i in (1, 2)}
            results[fid] = (day, {uid: name for name, uid in sides.items()}, result["result_round"], result["result_method"],
                            sides.get(result.get("winner_name")), result["result_time"])
    for event in json.loads(RESULTS.read_text())["events"]:
        for fight in event["bouts"]:
            results[fight["id"]] = (event["date"], {f["id"]: f["name"] for f in fight["fighters"]}, fight["round"],
                                    fight["method"], fight["winner_id"], fight["time"])
    pairs = set()
    for fid, card in cards.items():
        day, names_by_id, end_round, method, winner, clock = results[fid]
        ids = set(names_by_id)
        red, blue = card["red"], card["blue"]
        key = (day, *sorted(ids))
        assert key not in pairs and red != blue and ids == {red, blue} and day == card["date"], fid
        assert [normalized(names_by_id[uid]) for uid in (red, blue)] == [normalized(name) for name in card["names"]], fid
        pairs.add(key)
        assert card["source"].startswith(("https://ufc.com/images/", "https://www.ufc.com/images/")), fid
        judges = card["judges"]
        assert len(judges) == len({j["name"] for j in judges}) == 3, fid
        count = len(judges[0]["rounds"])
        decision = "dec" in method.lower() or "draw" in method.lower()
        allowed_rounds = {end_round} if decision else {end_round - 1}
        if clock == "5:00":
            allowed_rounds.add(end_round)
        assert count in allowed_rounds, fid
        ballot = Counter()
        for judge in judges:
            rounds = judge["rounds"]
            assert len(rounds) == count, fid
            assert all(len(row) == 2 and all(isinstance(n, int) and 0 <= n <= 10 for n in row) for row in rounds), fid
            assert (list(map(sum, zip(*rounds))) if rounds else None) == judge["total"], (fid, judge)
            if rounds:
                a, b = judge["total"]
                ballot[sign(a - b)] += 1
        if decision:
            assert (red if ballot[1] >= 2 else blue if ballot[-1] >= 2 else None) == winner, fid
        for item in card.get("deductions", []):
            assert 1 <= item["round"] <= count and item["corner"] in {"red", "blue"} and item["points"] > 0, fid


def evaluate(cards):
    archive = Path("data/raw/cito_archive/cards")
    examples = round_scoring.gather(DATABASE, BRIDGE, CURRENT, archive)
    training = [example for example in examples if example["fid"] not in cards]
    weights = round_scoring.fit(round_scoring.examples_for(training))
    fights, stats = round_research.load_fights(DATABASE)
    rounds, _, conflicts = round_research.load_rounds(BRIDGE, CURRENT, fights)
    valid, _ = round_research.audit(rounds, stats, fights, conflicts)
    counts = Counter()
    for fid, card in cards.items():
        if fid not in valid:
            continue
        scored = len(card["judges"][0]["rounds"])
        counts["matched_bouts_with_scores"] += scored > 0
        for index in range(scored):
            red = valid[fid][card["red"]][index + 1]
            blue = valid[fid][card["blue"]][index + 1]
            prob = round_scoring.probability(red, blue, weights)
            call = sign(prob - .5)
            votes = [sign(j["rounds"][index][0] - j["rounds"][index][1]) for j in card["judges"]]
            counts["matched_rounds"] += 1
            counts["judge_rounds"] += len(votes)
            counts["judge_matches"] += votes.count(call)
            counts["majority_matches"] += votes.count(call) >= 2
            if max(prob, 1 - prob) >= .65:
                counts["clear_rounds"] += 1
                counts["clear_majority_matches"] += votes.count(call) >= 2
    return {"training_decisions": len(training), "reviewed_decisions_excluded": len(examples) - len(training), **counts}


if __name__ == "__main__":
    cards = scorecards()
    validate(cards)
    reviewed_rounds = sum(len(card["judges"][0]["rounds"]) for card in cards.values())
    print(json.dumps({"reviewed_bouts": len(cards), "reviewed_rounds": reviewed_rounds, **evaluate(cards)}, indent=2))
