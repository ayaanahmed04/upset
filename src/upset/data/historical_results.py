"""Bind reviewed results and optional fight-page stats to existing fighter IDs."""

import argparse
import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path

from upset.data.audit_cito_archive import _name
from upset.data.identity import validate_upset_fighter_id
from upset.data.viewer_events import ROUND_FIELDS, paired_rounds
from upset.skill.striking_adapter import digest, encoded, verify_hashes, write_artifact

EVENT = re.compile(r"https://www\.ufc\.com/event/([a-z0-9-]+)")
CLOCK = re.compile(r"\d{1,2}:[0-5][0-9]")
BREAKDOWN = ("head_landed", "body_landed", "leg_landed", "distance_landed",
             "clinch_landed", "ground_landed")


def fight_page_stats(item):
    evidence = item.get("stat_lines")
    if evidence is None:
        return {}
    ids = [side["id"] for side in item["fighters"]]
    lines = evidence["totals"]
    if [side["fighter_id"] for side in lines] != ids:
        raise ValueError("Fight-page totals are out of order or belong to different fighters.")
    minutes, seconds = map(int, item["time"].split(":"))
    duration = (item["round"] - 1) * 300 + 60 * minutes + seconds
    if duration <= 0 or any(side["fight_duration_seconds"] != duration for side in lines):
        raise ValueError("Fight-page duration differs from the result clock.")
    totals = [{field: side[field] for field in (*ROUND_FIELDS, "fight_duration_seconds")} for side in lines]
    breakdown = [{field: side[field] for field in BREAKDOWN} for side in lines]
    for total, targets in zip(totals, breakdown, strict=True):
        if (total["sig_strikes_landed"] > total["sig_strikes_attempted"]
                or total["takedowns_landed"] > total["takedowns_attempted"]
                or sum(targets[k] for k in BREAKDOWN[:3]) != total["sig_strikes_landed"]
                or sum(targets[k] for k in BREAKDOWN[3:]) != total["sig_strikes_landed"]):
            raise ValueError("Fight-page totals disagree with strike or takedown counts.")
    pair = {"result_round": item["round"], "source_fighter_1_id": ids[0], "source_fighter_2_id": ids[1],
            "upset_fighter_1_id": ids[0], "upset_fighter_2_id": ids[1]}
    rounds = paired_rounds(pair, evidence["round_rows"], totals)
    if not rounds:
        raise ValueError("Fight-page rounds do not reconcile with totals.")
    return {"totals": totals, "rounds": rounds, "breakdown": breakdown}


def official_indexes(db, source):
    if source["schema_version"] != 1:
        raise ValueError("Unsupported historical-results format.")
    earliest, latest = db.execute("SELECT MIN(event_date), MAX(event_date) FROM fights").fetchone()
    names = {uid: (name, json.loads(profile)["source_fighter_id"])
             for uid, name, profile in db.execute("SELECT id,name,profile FROM fighters")}
    events, bouts, by_fighter = {}, {}, defaultdict(list)
    for original in source["events"]:
        slug, day = original["slug"], original["date"]
        url = EVENT.fullmatch(original["source_url"])
        # Two kinds: historical cards from before the paired statistics archive, and recent cards whose
        # official results are in but whose statistics have not been imported yet ("kind": "recent").
        recent = original.get("kind") == "recent"
        if (slug in events or url is None or url[1] != slug or date.fromisoformat(day).isoformat() != day
                or earliest is None or (day <= latest if recent else day >= earliest)):
            raise ValueError("A results-only card must predate the statistics archive, or follow it when marked recent, "
                             "and match its source.")
        rows = []
        for order, item in enumerate(original["bouts"], 1):
            key = item["id"]
            if (key != f"ufc:{slug}:{order}" or key in bouts or item["order"] != order
                    or item["round"] < 1 or not CLOCK.fullmatch(item["time"])):
                raise ValueError("Invalid historical bout key, clock or tournament order.")
            fighters = item["fighters"]
            ids = {side["id"] for side in fighters}
            nondecisive = (recent and item.get("result") in ("draw", "nc") and item["winner_id"] is None
                           and (item["result"] != "nc" or item["method"] == "No Contest"))
            if len(fighters) != 2 or len(ids) != 2 or (item["winner_id"] not in ids and not nondecisive):
                raise ValueError("Official results require two fighters and a recorded winner (or a draw on a recent card).")
            for side in fighters:
                uid = side["id"]
                validate_upset_fighter_id(uid)
                if uid not in names or (_name(side["name"]), side["source_fighter_id"]) != (
                        _name(names[uid][0]), names[uid][1]):
                    raise ValueError("Official result participant differs from the serving registry.")
            row = {**{k: v for k, v in item.items() if k != "stat_lines"},
                   "fighters": [{"name": side["name"], "id": side["id"]} for side in fighters],
                   "date": day, "status": "results_only", "outcome": item["result"] if nondecisive else "decisive",
                   "source_url": original["source_url"], "totals": None, "rounds": [],
                   "event": {field: original[field] for field in ("slug", "name", "headline")}}
            for side, other in (fighters, fighters[::-1]):
                outcome = item["result"] if nondecisive else "win" if side["id"] == item["winner_id"] else "loss"
                by_fighter[side["id"]].append({"fight_id": key, "date": day, "order": order,
                    "opponent_id": other["id"], "opponent": other["name"], "outcome": "other" if nondecisive else outcome,
                    "result_type": outcome, "method": item["method"], "result_round": item["round"],
                    "result_time": item["time"], "results_only": True, "source_url": original["source_url"]})
            bouts[key] = {**row, **fight_page_stats(item)}
            rows.append(row)
        pending = []
        for item in original.get("pending_results", []):
            sides = item.get("fighters", [])
            side_names = [side.get("name") for side in sides]
            if (not recent or len(sides) != 2 or not all(side_names)
                    or len(set(side_names)) != 2 or any(side.get("id") for side in sides)
                    or item.get("winner_name") not in side_names
                    or item.get("round", 0) < 1 or not CLOCK.fullmatch(item.get("time", ""))):
                raise ValueError("Pending results require two unlinked names and a recorded result.")
            # Display the source result without admitting either identity to rated histories.
            pending.append({**item, "fighters": [{"id": None, "name": name} for name in side_names],
                            "status": "pending", "identity_pending": True, "date": day})
        events[slug] = {**original, "status": "results_only", "bouts": list(reversed(rows)) + pending,
                        **({"stats_bouts": sum(bool(bouts[row["id"]]["totals"]) for row in rows)}
                           if any("stat_lines" in item for item in original["bouts"]) else {}),
                        "reviewed_bouts": len(rows), "pending_bouts": len(pending)}
    for history in by_fighter.values():
        history.sort(key=lambda row: (row["date"], row["order"]), reverse=True)
    return {"events": events, "bouts": bouts, "by_fighter": dict(by_fighter)}


def load_historical_results(db, folder, database_hash):
    manifest = json.loads((folder / "manifest.json").read_text())
    path = folder / "results.json"
    if manifest["database_sha256"] != database_hash or manifest["results_sha256"] != digest(path):
        raise ValueError("Historical results are bound to another database or differ from their manifest.")
    return official_indexes(db, json.loads(path.read_text()))


def build(source, database, output):
    """`source` is one results file or a list of them; their events are combined."""
    sources = source if isinstance(source, (list, tuple)) else [source]
    if output.exists() or output.resolve().is_relative_to(database.parent.resolve()):
        raise ValueError("Use a fresh output outside the serving database folder.")
    hashes = {str(path.resolve()): digest(path) for path in (*sources, database, Path(__file__))}
    database_hash = hashes[str(database.resolve())]
    if json.loads((database.parent / "manifest.json").read_text())["database_sha256"] != database_hash:
        raise ValueError("Historical results require a verified serving database.")
    combined = {"schema_version": 1, "events": []}
    for path in sources:
        loaded = json.loads(path.read_text())
        if loaded["schema_version"] != 1:
            raise ValueError("Unsupported historical-results format.")
        combined["events"].extend(loaded["events"])
    body = encoded(combined if len(sources) > 1 else json.loads(sources[0].read_text()))
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        checked = official_indexes(db, json.loads(body))
    verify_hashes(hashes)
    write_artifact(output, {"results.json": body, "manifest.json": encoded({
        "database_sha256": database_hash, "input_sha256": hashes,
        "results_sha256": hashlib.sha256(body.encode()).hexdigest(),
    })})
    print(f"Verified {len(checked['bouts'])} historical results and {len(checked['by_fighter'])} identities.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, nargs="+", help="One or more reviewed results files.")
    for name in ("database", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.source, args.database, args.output)


if __name__ == "__main__":
    main()
