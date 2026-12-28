"""Read-only walk-forward test of title-fight wins as evidence in UPSET's overall grade.

Run from the repository root with .venv/bin/python scripts/evaluate_title_ratings.py.
The credit approaches a bounded maximum with more undisputed divisional title wins.
Every loss halves the remaining credit. Other wins leave it unchanged. Settings are
selected before 2019. Forecasts and the official results are never modified.
"""

import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path
from statistics import median

import numpy as np
from scipy.special import expit

from upset.ratings.build_v5 import digest

SNAPSHOT = Path("data/processed/overall_rating_v5_1_2026_11_10_reviewed_v3")
TITLE = re.compile(
    r"(?:ufc )?(?:women's )?(?:strawweight|flyweight|bantamweight|featherweight|lightweight|"
    r"welterweight|middleweight|light heavyweight|heavyweight) title(?: bout)?"
)


def read_rows(path):
    with path.open() as stream:
        yield from map(json.loads, stream)


def read_inputs():
    manifest = json.loads((SNAPSHOT / "manifest.json").read_text())
    database = Path(manifest["input_database"])
    v4 = Path("data/processed/overall_rating_v4_2026_11_10_reviewed_v3/ratings.jsonl")
    for path, checksum in [
        (database, manifest["database_sha256"]),
        (v4, manifest["input_sha256"][str(v4)]),
        *(
            (SNAPSHOT / f, manifest["output_sha256"][f])
            for f in ("ratings.jsonl", "forecasts.jsonl")
        ),
    ]:
        if digest(path) != checksum:
            raise ValueError(f"Rating input differs from its manifest: {path}")
    with closing(
        sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        names = dict(db.execute("SELECT id,name FROM fighters"))
        titles = {
            fid: label
            for fid, label in db.execute(
                "SELECT id,json_extract(payload,'$.weight_class') FROM fights"
            )
            if TITLE.fullmatch(" ".join((label or "").lower().split()))
        }
    updates, forecasts = defaultdict(list), defaultdict(list)
    for row in read_rows(SNAPSHOT / "ratings.jsonl"):
        updates[row["event_date"]].append(row)
    for row in read_rows(SNAPSHOT / "forecasts.jsonl"):
        if row["y"] is not None and min(row["prior_decisive_bouts"]) >= 1:
            forecasts[row["event_date"]].append(row)
    first_profile = {}
    for row in read_rows(v4):
        if row["raw_combined"] is not None:
            uid = row["fighter_id"]
            first_profile[uid] = min(first_profile.get(uid, "9999"), row["event_date"])
    return manifest, names, titles, updates, forecasts, first_profile


def replay(inputs, cap):
    manifest, _, titles, updates, forecasts, first_profile = inputs
    model, scale = manifest["model"], manifest["scale"]
    prior, predictions, scores = {}, [], {}
    credit = defaultdict(float)
    for day in sorted(updates.keys() | forecasts.keys()):
        ordinal = date.fromisoformat(day).toordinal()
        for fight in forecasts[day]:
            a, b = fight["fighter_ids"]
            if (
                day < "2010"
                or a not in prior
                or b not in prior
                or max(first_profile.get(a, "9999"), first_profile.get(b, "9999"))
                >= day
            ):
                continue
            variance = sum(
                min(
                    model["v0"],
                    prior[u][1] + model["tau2"] * (ordinal - prior[u][2]) / 365.25,
                )
                for u in (a, b)
            )
            g = 1 / math.sqrt(1 + 3 * variance / math.pi**2)
            p = float(expit(g * (prior[a][0] - prior[b][0])))
            predictions.append((day, bool(credit[a] or credit[b]), fight["y"], p))

        after = {}
        for row in updates[day]:
            uid = row["fighter_id"]
            wins = sum(
                f["outcome"] == "win" and f["fight_id"] in titles for f in row["fights"]
            )
            losses = row["last_outcomes"].count("loss")
            credit[uid] = (1 - (1 - credit[uid]) * 0.5**wins) * 0.5**losses
            after[uid] = row["strength"] + cap * credit[uid] / scale["points_per_unit"]
        # Apply the production winner-passes-loser and win/loss hold rules.
        for row in updates[day]:
            uid = row["fighter_id"]
            for fight in row["fights"]:
                other = fight["opponent_id"]
                if fight["outcome"] == "win" and after[other] > after[uid]:
                    after[uid] = after[other] = (after[uid] + after[other]) / 2
        for row in updates[day]:
            uid = row["fighter_id"]
            outcomes = set(row["last_outcomes"])
            if uid in prior:
                if outcomes == {"win"}:
                    after[uid] = max(after[uid], prior[uid][0])
                elif outcomes == {"loss"}:
                    after[uid] = min(after[uid], prior[uid][0])
            prior[uid] = after[uid], row["variance"], ordinal
            exact = scale["center_score"] + scale["points_per_unit"] * (
                after[uid] - scale["center_strength"]
            )
            scores[uid, day] = min(
                scale["cap"], max(scale["floor"], math.floor(exact + 0.5))
            )
    return predictions, scores


def metrics(rows):
    y, p = np.array([r[2:] for r in rows]).T
    ll = -np.log(np.where(y, p, 1 - p))
    accuracy = np.mean(np.where(p == 0.5, 0.5, (p > 0.5) == y))
    return {
        "bouts": len(rows),
        "log_loss": round(float(ll.mean()), 6),
        "brier": round(float(np.mean((p - y) ** 2)), 6),
        "accuracy": round(float(accuracy), 5),
    }


def main():
    inputs = read_inputs()
    _, names, titles, updates, _, _ = inputs
    runs = {cap: replay(inputs, cap) for cap in range(5)}
    best = min(
        runs,
        key=lambda cap: metrics([r for r in runs[cap][0] if r[0] < "2019"])["log_loss"],
    )
    print("Cap selected on 2010–18:", best)
    for start, end in (("2019", "2023"), ("2023", "2027"), ("2019", "2027")):
        for cap in sorted({0, best}):
            rows = [r for r in runs[cap][0] if start <= r[0] < end]
            print(
                start,
                end,
                "cap",
                cap,
                metrics(rows),
                "prior title winners",
                metrics([r for r in rows if r[1]]),
            )
    # Compare grades at the same career milestone, once per fighter and division.
    runs_by_division, milestones = defaultdict(Counter), {}
    for day in sorted(updates):
        for row in updates[day]:
            uid = row["fighter_id"]
            if "loss" in row["last_outcomes"]:
                runs_by_division[uid].clear()
            for fight in row["fights"]:
                label = titles.get(fight["fight_id"])
                if not label or fight["outcome"] != "win":
                    continue
                division = (
                    " ".join(label.lower().split())
                    .removeprefix("ufc ")
                    .split(" title")[0]
                )
                runs_by_division[uid][division] += 1
                if runs_by_division[uid][division] == 5:
                    milestones.setdefault((uid, division), row)
    print(
        "Grade after fifth same-division title win without an intervening loss:",
        "n =",
        len(milestones),
        "median =",
        median(r["score"] for r in milestones.values()),
    )
    for (uid, _), row in sorted(milestones.items(), key=lambda item: item[1]["score"]):
        print(
            names[uid],
            row["event_date"],
            "actual",
            row["score"],
            "tested",
            runs[best][1][uid, row["event_date"]],
        )
    uid = next(u for u, name in names.items() if name == "Alexandre Pantoja")
    print("Pantoja, title bouts (actual / tested)")
    for day in sorted(updates):
        for row in updates[day]:
            if row["fighter_id"] == uid and any(
                f["fight_id"] in titles for f in row["fights"]
            ):
                print(day, row["score"], runs[best][1][uid, day])


if __name__ == "__main__":
    main()
