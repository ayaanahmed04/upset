"""Update UPSET after a fight weekend with one command, on the Mac (it needs the Cito key in .env).

    ./Update\\ UPSET.command          (or: .venv/bin/python -m upset.data.quick_update)

What it does, in order, and what it never does:
  1. Results. Asks Cito for UFC cards completed after the last card in the database and writes their
     official results (winner, method, round, time, judges' totals) to data/mappings/<card>_official_results.json.
     Fighters are matched through the reviewed Cito registry, then by exact name. A bout with a fighter it
     cannot match, or a no contest, is listed in the report and left out, never guessed.
  2. Builds a fresh results folder (data/processed/official_results_<date>_vN) from every results file, so
     records, streaks, fight histories, the Upset Tracker and the event pages include those cards at once.
  3. Grades every locked pick whose card now has official results.
  4. Next card. Reads the next scheduled UFC card from Cito and puts it on the homepage
     (src/upset/web/research_events.json; the previous schedule is kept inside that file).
  5. Odds. Downloads the latest daily odds archive with the Kaggle command-line tool if it is installed,
     otherwise prints where to download it by hand.
  6. Carries the UPSET ratings forward through the new official results (upset.ratings.interim_v5):
     wins and losses move the results part of the rating now; the skills part waits for the stats.
  7. Rebuilds the 6.0 forecast on the new results, odds and ratings (upset.ratings.build_forecast_v6).
  8. Rebuilds the Insights pages (judges' corner, prospect watch with the new card, age curves).
  9. Writes data/published/current.json, which tells Start UPSET.command which results folder, odds
     archive and insights to use. Restart UPSET afterwards.

It does not rebuild fight statistics, skill profiles or the full rating model: that is the reviewed Cito refresh
(scripts/run_cito_current_refresh.sh), because new fighters need an identity check first. Until then a
card shows official results without stats, and forecasts use the ratings from the last full refresh.
Every download is saved under data/raw/quick_update/<date>/ and reused if the run is repeated.
"""

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from upset.data.audit_cito_archive import _name

BASE_URL = "https://api.citoapi.com/api/v1/ufc"
KAGGLE_DATASET = "jerzyszocik/ufc-betting-odds-daily-dataset"
KAGGLE_PAGE = "https://www.kaggle.com/datasets/" + KAGGLE_DATASET
STATE = Path("data/published/current.json")
EVENTS_FILE = Path("src/upset/web/research_events.json")
MAPPINGS = Path("data/mappings")
RESULTS_PATTERN = "*_official_results.json"
HISTORICAL_SOURCES = [Path("data/mappings/ufc_1_reviewed_results.json")]
PAGE_LIMIT = 50
METHODS = {"KO/TKO": "KO/TKO", "TKO": "KO/TKO", "KO": "KO/TKO", "SUB": "Submission", "Submission": "Submission",
           "U-DEC": "Decision - Unanimous", "S-DEC": "Decision - Split", "M-DEC": "Decision - Majority",
           "DQ": "DQ", "No Contest": "No Contest"}
NOT_UFC = ("contender series", "road to ufc", "ultimate fighter")


def canonical_slug(slug):
    """Cito sometimes adds a sponsor in front (cryptocom-ufc-331); UFC.com uses the plain slug."""
    found = re.search(r"(ufc-[a-z0-9-]+)$", slug or "")
    return found.group(1) if found else slug


def is_ufc_card(row):
    title = (row.get("title") or "").lower()
    return title.startswith(("ufc", "noche ufc")) and not any(word in title for word in NOT_UFC)


class Client:
    """Cito requests with a saved copy of every response; a repeated run reuses them."""

    def __init__(self, key, get, root, delay=2.0, sleep=time.sleep):
        if not key:
            raise SystemExit("CITO_API_KEY is missing from .env; keep the key out of chat.")
        self.key, self.get, self.root, self.delay, self.sleep, self.calls = key, get, Path(root), delay, sleep, 0

    def fetch(self, path, fresh=False):
        name = re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-") + ".json"
        saved = self.root / name
        if saved.exists() and not fresh:
            return json.loads(saved.read_text())["response"]
        if self.calls:
            self.sleep(self.delay)
        self.calls += 1
        response = self.get(BASE_URL + path, headers={"x-api-key": self.key}, timeout=30)
        payload = response.json()
        if response.status_code != 200:
            raise SystemExit(f"Cito answered HTTP {response.status_code} for {path}.")
        body = json.dumps({"source_url": BASE_URL + path, "observed_at_utc": now_iso(), "response": payload})
        if self.key in body:
            raise SystemExit("A Cito response contained the API key; nothing was saved.")
        self.root.mkdir(parents=True, exist_ok=True)
        saved.write_text(body + "\n")
        return payload


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rows_of(payload):
    data = payload.get("data") if isinstance(payload, dict) else payload
    if isinstance(data, dict):
        data = next((data[k] for k in ("events", "bouts", "items", "results", "fights") if isinstance(data.get(k), list)), [])
    return data or []


def list_events(client, pages=6):
    events = []
    for number in range(1, pages + 1):
        rows = rows_of(client.fetch(f"/events?page={number}&limit={PAGE_LIMIT}", fresh=True))
        events.extend(rows)
        if len(rows) < PAGE_LIMIT:
            break
    return [row for row in events if is_ufc_card(row) and not row.get("mergedIntoSlug")]


class Fighters:
    """Cito fighter -> UPSET fighter: reviewed registry first, then one exact name match."""

    def __init__(self, db, registry_path):
        self.rows = {uid: (name, json.loads(profile)["source_fighter_id"])
                     for uid, name, profile in db.execute("SELECT id,name,profile FROM fighters")}
        self.by_name = {}
        for uid, name, search in db.execute("SELECT id,name,search_name FROM fighters"):
            self.by_name.setdefault(search, []).append(uid)
        registry = json.loads(Path(registry_path).read_text()) if registry_path else {"provider_links": []}
        self.cito = {l["provider_fighter_id"]: l["upset_fighter_id"] for l in registry["provider_links"] if l["provider"] == "cito"}

    def match(self, fighter):
        uid = self.cito.get(fighter.get("fighterId"))
        if uid is None:
            found = self.by_name.get(_name(fighter.get("fighterName") or ""), [])
            uid = found[0] if len(found) == 1 else None
        if uid is None or uid not in self.rows:
            return None
        name, source_id = self.rows[uid]
        return {"id": uid, "name": name, "source_fighter_id": source_id, "slug": fighter.get("fighterSlug")}


def results_from_card(event, bouts, fighters):
    """Official results in the format upset.data.historical_results reads ("kind": "recent")."""
    slug = canonical_slug(event["slug"])
    kept, skipped = [], []
    live = [b for b in bouts if not b.get("isCancelled") and b.get("status") == "completed"]
    for bout in sorted(live, key=lambda b: -(b.get("boutOrder") or 0)):         # first fight of the night first
        names = " vs ".join(f.get("fighterName", "?") for f in bout.get("fighters", []))
        sides = [fighters.match(f) for f in bout.get("fighters", [])]
        method = METHODS.get((bout.get("method") or "").strip())
        if len(sides) != 2 or None in sides:
            skipped.append({"bout": names, "reason": "a fighter is not in the UPSET database yet (new to the UFC?)"})
            continue
        if bout.get("resultRound") is None or not re.fullmatch(r"\d{1,2}:[0-5]\d", bout.get("resultTime") or ""):
            skipped.append({"bout": names, "reason": "no round or time recorded yet"})
            continue
        winner = next((s["id"] for s in sides if s["slug"] == bout.get("winnerFighterSlug")), None)
        if bout.get("method") and str(bout.get("method")).upper().startswith(("DEC", "DECISION")):
            method = method or "Decision - " + (bout.get("methodDetails") or "Unanimous").split()[0].title()
        if method is None:
            skipped.append({"bout": names, "reason": f"result type {bout.get('method')!r} (no contest or unknown) is left out"})
            continue
        row = {"order": 0, "group": bout.get("cardSection") or "Main card",
               "fighters": [{k: s[k] for k in ("id", "name", "source_fighter_id")} for s in sides],
               "winner_id": winner, "method": method, "round": int(bout["resultRound"]), "time": bout["resultTime"]}
        if winner is None:
            if method != "No Contest" and not method.startswith("Decision"):
                skipped.append({"bout": names, "reason": "no winner and not a decision"})
                continue
            row["result"] = "nc" if method == "No Contest" else "draw"
        cards = []
        for card in bout.get("scorecards") or []:
            by_slug = {s.get("fighterSlug"): s.get("score") for s in card.get("scores", [])}
            values = [by_slug.get(s["slug"]) for s in sides]
            if None not in values:
                cards.append("-".join(str(v) for v in values))
        if cards:
            row["scorecards"] = cards
        kept.append(row)
    for order, row in enumerate(kept, 1):
        row["order"], row["id"] = order, f"ufc:{slug}:{order}"
    title = event.get("title") or slug
    headline = event.get("shortTitle") or title
    return {"slug": slug, "name": title.split(":")[0].strip(), "headline": headline, "date": event["eventDate"],
            "kind": "recent", "stats": "pending", "venue": event.get("locationText"),
            "source_url": f"https://www.ufc.com/event/{slug}", "reviewed_on": date.today().isoformat(),
            "source": "Cito API " + BASE_URL + f"/events/{event['slug']}/bouts", "bouts": kept}, skipped


def schedule_from_card(event, bouts, fighters):
    slug = canonical_slug(event["slug"])
    live = [b for b in bouts if not b.get("isCancelled")]
    rows = []
    for i, bout in enumerate(sorted(live, key=lambda b: b.get("boutOrder") or 0)):   # main event first
        names = []
        for f in bout.get("fighters", []):
            matched = fighters.match(f)
            names.append(matched["name"] if matched else f.get("fighterName"))
        title = bool(bout.get("titleBout"))
        rows.append({"group": "Main card" if (bout.get("cardSection") or "").lower().startswith("main") else
                     (bout.get("cardSection") or "Prelims"), "fighters": names,
                     "division": bout.get("weightClass"), "rounds": 5 if title or i == 0 else 3, "title": title})
    title = event.get("title") or slug
    return {"slug": slug, "name": title.split(":")[0].strip(), "headline": event.get("shortTitle") or title,
            "date": event["eventDate"], "venue": event.get("locationText"), "starts_at": event.get("startsAt"),
            "starts_at_basis": "main card",      # Cito gives the main card's time; picks close four hours earlier
            "source_url": f"https://www.ufc.com/event/{slug}", "schedule_reviewed_on": date.today().isoformat(),
            "schedule_source": "Cito API", "bouts": rows}


def next_version(stem):
    n = 1
    while Path(f"{stem}_v{n}").exists():
        n += 1
    return Path(f"{stem}_v{n}")


def build_results_folder(database):
    from upset.data.historical_results import build
    sources = HISTORICAL_SOURCES + sorted(MAPPINGS.glob(RESULTS_PATTERN), key=lambda p: json.loads(p.read_text())["events"][0]["date"])
    output = next_version(f"data/processed/official_results_{date.today().strftime('%Y_%m_%d')}")
    build(sources, Path(database), output)
    return output


def grade_open_picks(database, results):
    from upset.predictions.published_picks import DEFAULT_ROOT, grade
    official = {e["slug"] for e in json.loads((results / "results.json").read_text())["events"]}
    graded = []
    for folder in sorted(DEFAULT_ROOT.glob("*")):
        if not (folder / "picks.json").exists() or (folder / "graded.json").exists():
            continue
        if json.loads((folder / "picks.json").read_text())["event"]["slug"] in official:
            graded.append((folder.name, grade(folder, database, results=results)["summary"]))
    return graded


def download_odds():
    target = next_version(f"data/raw/ufc_market_odds_{date.today().strftime('%Y_%m_%d')}")
    if shutil.which("kaggle") is None:
        return None, (f"Odds not downloaded: the Kaggle tool is not installed. Download the dataset ZIP from {KAGGLE_PAGE} "
                      f"and save it as {target}/kaggle-odds.zip, then run this again (or once: pip install kaggle).")
    target.mkdir(parents=True)
    done = subprocess.run(["kaggle", "datasets", "download", "-d", KAGGLE_DATASET, "-p", str(target)],
                          capture_output=True, text=True)
    zips = list(target.glob("*.zip"))
    if done.returncode != 0 or not zips:
        return None, "Odds download failed: " + (done.stderr or done.stdout).strip()[-300:]
    zips[0].rename(target / "kaggle-odds.zip")
    return target / "kaggle-odds.zip", None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database", type=Path, default=Path("data/processed/research_2026_11_10_reviewed_v3/upset.sqlite"))
    parser.add_argument("--registry", type=Path, default=Path("data/processed/cito_current_2026_11_10_reviewed_v3/fighter_registry.json"))
    parser.add_argument("--skip-odds", action="store_true")
    parser.add_argument("--base-rating", type=Path, default=Path("data/processed/overall_rating_v5_1_2026_11_10_reviewed_v3"),
                        help="Rating snapshot from the last full refresh; new results are carried forward from it.")
    args = parser.parse_args()
    from dotenv import load_dotenv
    import requests
    load_dotenv(Path(".env"))
    client = Client(os.getenv("CITO_API_KEY"), requests.get, Path("data/raw/quick_update") / date.today().isoformat())
    report = {"ran_at": now_iso()}
    with closing(sqlite3.connect(args.database)) as db:
        latest = db.execute("SELECT MAX(event_date) FROM fights").fetchone()[0]
        fighters = Fighters(db, args.registry)
    events = list_events(client)
    have = {json.loads(p.read_text())["events"][0]["slug"] for p in MAPPINGS.glob(RESULTS_PATTERN)}
    today = date.today().isoformat()
    report["new_results"] = []
    for event in sorted(events, key=lambda e: e["eventDate"]):
        slug = canonical_slug(event["slug"])
        if event.get("status") != "completed" or event["eventDate"] <= latest or slug in have:
            continue
        card, skipped = results_from_card(event, rows_of(client.fetch(f"/events/{event['slug']}/bouts")), fighters)
        if not card["bouts"]:
            report["new_results"].append({"card": slug, "bouts": 0, "left_out": skipped})
            continue
        (MAPPINGS / f"{slug.replace('-', '_')}_official_results.json").write_text(
            json.dumps({"schema_version": 1, "events": [card]}, indent=1, ensure_ascii=False) + "\n")
        report["new_results"].append({"card": slug, "bouts": len(card["bouts"]), "left_out": skipped})
    results = build_results_folder(args.database)
    report["results_folder"] = str(results)
    report["graded"] = grade_open_picks(args.database, results)
    upcoming = sorted((e for e in events if e.get("status") == "scheduled" and e["eventDate"] >= today), key=lambda e: e["eventDate"])
    if upcoming:
        nxt = upcoming[0]
        schedule = schedule_from_card(nxt, rows_of(client.fetch(f"/events/{nxt['slug']}/bouts", fresh=True)), fighters)
        notes = json.loads(EVENTS_FILE.read_text())
        if notes["scheduled"]["slug"] != schedule["slug"] or notes["scheduled"]["bouts"] != schedule["bouts"]:
            if notes["scheduled"]["slug"] == schedule["slug"] and notes["scheduled"].get("starts_at"):
                # Same card, new bouts: keep a start time that was already reviewed.
                schedule["starts_at"] = notes["scheduled"]["starts_at"]
                schedule["starts_at_basis"] = notes["scheduled"].get("starts_at_basis", "first fight")
            notes.setdefault("previous_schedules", []).append(notes["scheduled"])
            notes["scheduled"] = schedule
            EVENTS_FILE.write_text(json.dumps(notes, indent=1, ensure_ascii=False) + "\n")
        report["next_card"] = {"card": schedule["slug"], "date": schedule["date"], "bouts": len(schedule["bouts"])}
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    state.update(historical_results=str(results), updated_at=report["ran_at"])
    rating = args.base_rating
    interim = next_version(f"data/processed/overall_rating_v5_1_interim_{date.today().strftime('%Y_%m_%d')}")
    carried = subprocess.run([sys.executable, "-m", "upset.ratings.interim_v5", "--snapshot", str(args.base_rating),
                              "--results", str(results), "--output", str(interim)], capture_output=True, text=True)
    if carried.returncode == 0:
        rating = interim
        state["rating_snapshot"] = str(interim)
        report["ratings"] = f"carried forward through official results: {interim}"
    else:
        state.pop("rating_snapshot", None)
        report["ratings"] = "Ratings not carried forward: " + (carried.stderr or carried.stdout).strip()[-300:]
    if not args.skip_odds:
        odds, problem = download_odds()
        if odds:
            state["market_archive"] = str(odds)
        report["odds"] = str(odds) if odds else problem
    forecast = next_version(f"data/processed/forecast_v6_{date.today().strftime('%Y_%m_%d')}")
    command = [sys.executable, "-m", "upset.ratings.build_forecast_v6", "--database", str(args.database),
               "--rating-snapshot", str(rating), "--results", str(results), "--output", str(forecast)]
    if state.get("market_archive"):
        command += ["--market-archive", state["market_archive"]]
    rebuilt = subprocess.run(command, capture_output=True, text=True)
    if rebuilt.returncode == 0:
        state["forecast_v6"] = str(forecast)
        report["forecast"] = str(forecast)
    else:
        state.pop("forecast_v6", None)
        report["forecast"] = "Forecast 6.0 not rebuilt, so the site falls back to 5.3. Don't lock picks: " + (
            rebuilt.stderr or rebuilt.stdout).strip()[-300:]
    insights = next_version(f"data/published/insights/insights_{date.today().strftime('%Y_%m_%d')}")
    built = subprocess.run([sys.executable, "-m", "upset.data.insights", "--database", str(args.database),
                            "--bridge", "data/processed/cito_archive_bridge_v2", "--current", str(args.registry.parent),
                            "--archive", "data/raw/cito_archive/cards", "--scoring", "data/processed/round_scoring_2026_11_14_v1",
                            "--rating-snapshot", str(rating),
                            "--forecast-adjustment", "data/processed/forecast_adjustment_2026_11_12_v1",
                            "--market-odds", "data/processed/market_odds_2026_11_10_v3",
                            "--event-names", "data/processed/event_names_2026_11_10_v1", "--output", str(insights)],
                           capture_output=True, text=True)
    if built.returncode == 0:
        state["insights"] = str(insights)
        report["insights"] = str(insights)
    else:
        report["insights"] = "Insights not rebuilt: " + (built.stderr or built.stdout).strip()[-300:]
    STATE.write_text(json.dumps(state, indent=1) + "\n")
    report["cito_requests"] = client.calls
    (client.root / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report, indent=1))
    print("\nDone. Restart UPSET to see it: close the UPSET window, then open Start UPSET.command.")


if __name__ == "__main__":
    sys.exit(main())
