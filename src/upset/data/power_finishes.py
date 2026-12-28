"""Build a sealed index of KO/TKO wins attributed to strikes in the captured cards."""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from upset.data.audit_cito_archive import _name
from upset.data.collect_cito_archive import _atomic_json, _digest

VERSION = "power_finishes_v1"
STRIKES = frozenset(
    {
        "punch",
        "punches",
        "kick",
        "kicks",
        "knee",
        "knees",
        "elbow",
        "elbows",
        "flying knee",
        "spinning back fist",
        "spinning back kick",
        "spinning back elbow",
        "strikes",
    }
)


def matched_detail(day, fighters, result, event_days, bout):
    if not any(abs((day - d).days) <= 1 for d in event_days):
        return None
    if (
        bout.get("method") != "KO/TKO"
        or bout.get("isCancelled")
        or bout.get("resultRound") != result.get("result_round")
        or bout.get("resultTime") != result.get("result_time")
    ):
        return None
    sides = bout.get("fighters") or []
    if len(sides) != 2 or set(fighters) != {
        _name(side.get("fighterName")) for side in sides
    }:
        return None
    winner = _name(result.get("winner_name"))
    slugs = [
        side.get("fighterSlug")
        for side in sides
        if _name(side.get("fighterName")) == winner
    ]
    if len(slugs) != 1 or not slugs[0] or slugs[0] != bout.get("winnerFighterSlug"):
        return None
    return (bout.get("methodDetails") or "").strip().lower() or None


def build(database, raw, output, official=None):
    if output.exists():
        raise FileExistsError(f"Choose a new snapshot folder: {output}")
    archive = defaultdict(list)
    sources = {}
    for path in sorted(raw.rglob("bouts.json")):
        folder = path.parent
        if (
            not (folder / "manifest.json").is_file()
            or not (folder / "event.json").is_file()
        ):
            continue
        manifest = json.loads((folder / "manifest.json").read_bytes())
        digests = {k: _digest(folder / (k + ".json")) for k in ("event", "bouts")}
        if any(manifest.get("sha256", {}).get(k) != v for k, v in digests.items()):
            raise ValueError(f"Card checksum mismatch: {folder}")
        key = folder.relative_to(raw).as_posix()
        event = json.loads((folder / "event.json").read_bytes())["response"]["data"]
        days = {
            date.fromisoformat(event[k][:10])
            for k in ("eventDate", "venueDate")
            if event.get(k)
        }
        sources[key] = digests
        for bout in json.loads(path.read_bytes())["response"]["data"]:
            archive[bout.get("id")].append((days, bout, key))
    finishes, counts = {}, Counter()
    reports = json.loads(official.read_bytes()) if official is not None else {}
    used_reports = set()
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        for fid, day, a, b, payload in db.execute(
            "SELECT id,event_date,fighter_1,fighter_2,payload FROM fights"
        ):
            fight = json.loads(payload)
            result = fight.get("reviewed_result") or fight
            if result.get("result_method") != "KO/TKO":
                continue
            fighters = {
                _name(fight["fighter_1_name"]): a,
                _name(fight["fighter_2_name"]): b,
            }
            details = defaultdict(list)
            source_id = fight.get("source_bout_id")
            report = reports.get(source_id)
            if report is not None:
                names = {_name(report["winner"]), _name(report["opponent"])}
                if (
                    names != set(fighters)
                    or _name(report["winner"]) != _name(result["winner_name"])
                    or (day, result["result_round"], result["result_time"])
                    != (report["day"], report["round"], report["time"])
                    or report["technique"] not in STRIKES
                ):
                    raise ValueError(
                        f"Official report does not match reviewed result: {source_id}"
                    )
                used_reports.add(source_id)
            for days, bout, key in archive.get(source_id, ()):
                detail = matched_detail(
                    date.fromisoformat(day), fighters, result, days, bout
                )
                if detail:
                    details[detail].append(key)
            if not details:
                if report is None:
                    counts["missing_or_unmatched"] += 1
                else:
                    finishes[fid] = {
                        "winner": fighters[_name(report["winner"])],
                        "technique": report["technique"],
                        "source_bout_id": source_id,
                        "source_url": report["source"],
                    }
                    counts["official_report_strikes"] += 1
            elif len(details) != 1:
                counts["conflicting_detail"] += 1
            else:
                detail, cards = next(iter(details.items()))
                if detail not in STRIKES:
                    counts["other_mechanism"] += 1
                    continue
                finishes[fid] = {
                    "winner": fighters[_name(result["winner_name"])],
                    "technique": detail,
                    "source_bout_id": source_id,
                    "cards": cards,
                }
                counts["attributed_to_strikes"] += 1
    if used_reports != set(reports):
        raise ValueError("Unmatched official report entries")
    output.mkdir(parents=True, exist_ok=False)
    _atomic_json(output / "finishes.json", finishes)
    _atomic_json(
        output / "manifest.json",
        {
            "version": VERSION,
            "database_sha256": _digest(database),
            "output_sha256": _digest(output / "finishes.json"),
            "counts": dict(counts),
            "source_card_sha256": sources,
            "official_reports_sha256": _digest(official) if official else None,
        },
    )
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("database", "raw", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument(
        "--official",
        type=Path,
        help="Dated UFC report entries for missing card details",
    )
    print(build(**vars(parser.parse_args())))
