"""Rebuild a results file's fight stats from a saved Cito card, for cards first copied before the numbers settled.

    .venv/bin/python -m upset.data.refresh_stat_lines --card data/raw/cito_cards/ufc-335 \\
        --results data/mappings/ufc_335_official_results.json --output data/processed/corrected_stats_2026_12_28_v1

Results, fighters and scorecards stay as reviewed; only "stat_lines" change. Both fighters, the round and the clock must
match, and the rounds must add up to the totals. Writes a new file and never touches the one it reads.
"""

import argparse
import json
from pathlib import Path

from upset.data.audit_cito_archive import _name, _rows
from upset.data.export_cito_card import _read_card
from upset.data.export_cito_current_archive import normalize_completed_bout
from upset.data.historical_results import BREAKDOWN, fight_page_stats
from upset.data.viewer_events import ROUND_FIELDS

TOTALS = ("fight_duration_seconds", "source_time_format", *ROUND_FIELDS, *BREAKDOWN)


def refresh(data, card):
    """Returns (new results data, [(fight, fighter, field, before, after)])."""
    payloads, _, _ = _read_card(card)
    listing = _rows(payloads["bouts"], "bouts", "fights", "items", "results")
    source = {frozenset(_name(f["fighterName"]) for f in b["fighters"]): b for b in listing}
    data = json.loads(json.dumps(data))
    (event,) = data["events"]
    if event["date"] != payloads["event"]["eventDate"]:
        raise ValueError("The saved card is from another date.")
    changes = []
    for item in event["bouts"]:
        label = " vs ".join(f["name"] for f in item["fighters"])
        bout = source.get(frozenset(_name(f["name"]) for f in item["fighters"]))
        if bout is None:
            raise ValueError(f"{label} is not on the saved card.")
        bid = str(bout["id"])
        stats = payloads["stats"]
        fight, totals, rounds = normalize_completed_bout(
            bout, payloads["event"], *([r for r in stats[k] if str(r["boutId"]) == bid] for k in ("boutStats", "roundStats")))
        if (fight["result_round"], fight["result_time"]) != (item["round"], item["time"]):
            raise ValueError(f"{label}: the saved result differs from the reviewed one.")
        ours = {_name(f["name"]): f["id"] for f in item["fighters"]}
        ids = {f["fighterId"]: ours[_name(f["fighterName"])] for f in bout["fighters"]}
        new = {ids[r["source_fighter_id"]]: {k: r[k] for k in TOTALS} for r in totals}
        before = item["stat_lines"]["totals"]
        item["stat_lines"] = {
            "totals": [{"fighter_id": f["id"], **new[f["id"]]} for f in item["fighters"]],
            "round_rows": [{**r, "source_fighter_id": ids[r["source_fighter_id"]]} for r in rounds]}
        fight_page_stats(item)                       # the site's own check
        changes += [(label, f["name"], k, old[k], new[f["id"]][k]) for f, old in zip(item["fighters"], before)
                    for k in (*ROUND_FIELDS, *BREAKDOWN) if old[k] != new[f["id"]][k]]
    event["stats"] = "reviewed fight and round statistics"
    event["stats_observed_at"] = json.loads((card / "stats.json").read_text())["observed_at_utc"]
    return data, changes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("card", "results", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    target = args.output / args.results.name
    if target.exists():
        parser.error("That output file exists; use a new folder.")
    data, changes = refresh(json.loads(args.results.read_text()), args.card)
    args.output.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    fights = sorted({c[0] for c in changes})
    print(f"{args.results.name}: {len(changes)} numbers corrected in {len(fights)} fights → {target}")


if __name__ == "__main__":
    main()
