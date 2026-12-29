"""Published UPSET picks: freeze a scheduled card's forecasts before the fights, grade them after.

Each frozen card lives in its own folder under data/published/picks/<event slug>/:

    picks.json     what UPSET said before the card. Written once, never edited.
    manifest.json  the SHA-256 fingerprint of picks.json and when it was frozen.
    graded.json    the results, written after the card. picks.json is not touched.

Cards belong to a season (data/published/seasons.json). A season is closed, never deleted: its cards, misses and
missed locks stay on the Track Record. From Season 2 each fight with a price also carries "with_market", the
UPSET + market forecast, graded separately from UPSET's own pick.

Anyone can check a pick was not changed afterwards: hash picks.json and compare it with the
fingerprint shown on the site (and, once the folder is committed, with the Git history).

Usage:
    python -m upset.predictions.published_picks freeze --slug ufc-334      (with UPSET running; the rest comes from
        data/published/current.json, or pass --market, --rating-snapshot and --forecast)
    python -m upset.predictions.published_picks grade --slug ufc-334 \
        --database data/processed/research_<next release>/upset.sqlite
"""

import argparse
import csv
import hashlib
import io
import itertools
import json
import math
import re
import sqlite3
import unicodedata
import zipfile
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

VERSION = "upset_published_picks_v1"
GRADE_VERSION = "upset_published_grades_v1"
DEFAULT_ROOT = Path("data/published/picks")
LIVE_RELEASE = Path("data/published/current.json")      # what Start UPSET.command serves; fills in options left out
SEASONS_VERSION = "upset_seasons_v1"
# Cito gives the main card's time, so a card scheduled from it closes for picks this long before that.
PRELIMS_ALLOWANCE = timedelta(hours=4)
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,80}")
MARKET_BOOKS = ("BetOnline.ag", "Pinnacle")  # BetOnline.ag first: the same book as the v5 market check.
RULES = ("A pick is the fighter UPSET gave the higher chance. It is graded right when that fighter wins. "
         "Draws, no contests and bouts that were cancelled or changed are not graded. Log loss scores the "
         "probability itself: lower is better, and always picking 50% scores 0.693.")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(moment):
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def fetch_json(url):
    with urlopen(url, timeout=60) as response:
        return json.loads(response.read())


def dump(value):
    return (json.dumps(value, indent=1, ensure_ascii=False) + "\n").encode()


def load_seasons(root=DEFAULT_ROOT):
    """Season list kept beside the picks folder; empty when there is none."""
    path = Path(root).parent / "seasons.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    if data.get("version") != SEASONS_VERSION:
        raise ValueError("Unknown seasons file.")
    return sorted(data["seasons"], key=lambda s: s["first_card"])


def season_of(card_date, seasons):
    """The latest season that had started by this card's date."""
    return next((s["season"] for s in reversed(seasons) if card_date >= s["first_card"]), None)


def lock_deadline(event):
    """When picks close. Refuses a start time that can't belong to this card (UFC.com also lists ticket presales)."""
    if not event.get("starts_at"):
        raise SystemExit("This card has no start time, so a lock can't be shown to be on time. Add starts_at first.")
    start = parse_time(event["starts_at"])
    if abs(start.date() - date.fromisoformat(event["date"])) > timedelta(days=1):
        raise SystemExit(f"Start time {event['starts_at']} does not match the card date {event['date']}. Fix starts_at first.")
    return start - PRELIMS_ALLOWANCE if event.get("starts_at_basis") == "main card" else start


# ---------------------------------------------------------------- market reference

def normal(name):
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())


def same_person(a, b):
    """Exact token match, allowing reordered or joined name parts (Heili Alateng = Alatengheili)."""
    ta, tb = normal(a).split(), normal(b).split()
    if not ta or not tb:
        return False
    if sorted(ta) == sorted(tb):
        return True
    joined_a, joined_b = "".join(ta), "".join(tb)
    return any("".join(p) == joined_a for p in itertools.permutations(tb) if len(tb) <= 3) or \
        any("".join(p) == joined_b for p in itertools.permutations(ta) if len(ta) <= 3)


def no_vig(odds_a, odds_b):
    inverse = [1 / odds_a, 1 / odds_b]
    total = sum(inverse)
    if not 1.0 <= total <= 1.15:
        return None
    return [inverse[0] / total, inverse[1] / total]


def market_rows(path, first_day, last_day):
    with zipfile.ZipFile(path) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".csv"))
        with archive.open(name) as stream:
            for row in csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8")):
                if first_day <= row["event_date"] <= last_day and row["source"] in MARKET_BOOKS:
                    yield row


def market_reference(path, card_date, bouts, frozen_at):
    """Latest pre-freeze no-vig moneyline per bout from the CC0 daily odds archive."""
    first, last = card_date.isoformat(), (card_date + timedelta(days=1)).isoformat()
    rows = [row for row in market_rows(path, first, last) if parse_time(row["adding_date"]) <= frozen_at]
    captured = max((row["adding_date"] for row in rows), key=parse_time, default=None)
    found = {}
    for index, fighters in bouts.items():
        best = None
        for row in rows:
            straight = same_person(row["fighter_1"], fighters[0]) and same_person(row["fighter_2"], fighters[1])
            swapped = same_person(row["fighter_1"], fighters[1]) and same_person(row["fighter_2"], fighters[0])
            if not (straight or swapped):
                continue
            try:
                odds = [float(row["odds_1"]), float(row["odds_2"])]
            except ValueError:
                continue
            if min(odds) <= 1.01:
                continue
            fair = no_vig(*odds)
            if fair is None:
                continue
            if swapped:
                odds, fair = odds[::-1], fair[::-1]
            rank = (-MARKET_BOOKS.index(row["source"]), parse_time(row["adding_date"]))
            if best is None or rank > best[0]:
                best = (rank, {"probabilities": [round(fair[0], 4), round(fair[1], 4)],
                               "decimal_odds": odds, "book": row["source"],
                               "observed_at": row["adding_date"]})
        if best:
            found[index] = best[1]
    source = {"name": "UFC Betting Odds Daily (Kaggle, CC0 public domain)",
              "url": "https://www.kaggle.com/datasets/jerzyszocik/ufc-betting-odds-daily-dataset",
              "file_sha256": digest(Path(path).read_bytes()), "captured_through": captured,
              "method": "Latest " + " or ".join(MARKET_BOOKS) + " moneyline seen before the freeze; "
                        "bookmaker margin removed proportionally. Shown for comparison, not advice."}
    return found, source


def posted_price(american_lines, source):
    implied = [100 / (100 + n) if n > 0 else -n / (100 - n) for n in map(int, american_lines)]
    return {"probabilities": [round(p / sum(implied), 4) for p in implied], "american": list(american_lines),
            "book": source["book"], "observed_at": source["published_at"], "source_url": source["source_url"]}


def market_pick(pick, weights):
    """UPSET + market: this fight's UPSET chance and saved price, combined with the release's fixed weights."""
    from upset.ratings.forecast_v6 import blend
    p = round(blend(pick["probabilities"][0], pick["market"]["probabilities"][0], weights), 4)
    side = 0 if p >= .5 else 1
    return {"probabilities": [p, round(1 - p, 4)], "weights": weights, "pick": pick["fighters"][side]["id"],
            "pick_name": pick["fighters"][side]["name"]}


# ---------------------------------------------------------------- freeze

def freeze(api, slug, root=DEFAULT_ROOT, market=None, rating_snapshot=None, now=None,
           forecast_adjustment=None, folder_name=None, supersedes=None):
    """Freeze a scheduled card. To re-lock a card before it starts, write a new folder (folder_name) that
    names the earlier lock in `supersedes`; the earlier lock is kept untouched and listed as replaced."""
    if not SLUG.fullmatch(slug) or (folder_name is not None and not SLUG.fullmatch(folder_name)):
        raise SystemExit("Use the event slug from the site, for example ufc-334.")
    folder = Path(root) / (folder_name or slug)
    replaced = None
    if supersedes is not None:
        old_manifest, old = load_frozen(Path(root) / supersedes)
        if old["event"]["slug"] != slug:
            raise SystemExit(f"{supersedes} is a lock for {old['event']['slug']}, not {slug}.")
        if (Path(root) / supersedes / "graded.json").exists():
            raise SystemExit(f"{supersedes} is already graded; a graded lock cannot be replaced.")
        replaced = {"folder": supersedes, "frozen_at": old["frozen_at"], "picks_sha256": old_manifest["picks_sha256"],
                    "forecast_revision": (old.get("model") or {}).get("forecast_revision")}
    elif folder_name is not None and folder_name != slug:
        raise SystemExit("A folder name other than the event slug is only for a re-lock (pass supersedes).")
    if folder.exists():
        raise SystemExit(f"{folder} already exists. Published picks are never overwritten.")
    now = now or utc_now()
    meta = fetch_json(api.rstrip("/") + "/api/meta")
    event = fetch_json(api.rstrip("/") + "/api/event?slug=" + quote(slug))
    if event.get("status") != "scheduled":
        raise SystemExit("Only a scheduled card can be frozen.")
    if lock_deadline(event) <= now:
        raise SystemExit("This card has already started; picks must be frozen before the first fight.")
    season = season_of(event["date"], load_seasons(root))

    picks, skipped, label, record, forecast_revision, blends, posted = [], [], None, None, None, {}, {}
    for order, bout in enumerate(event["bouts"]):
        fighters = [{"id": fighter.get("id"), "name": fighter["name"]} for fighter in bout["fighters"]]
        forecast = bout.get("forecast") or {}
        if forecast.get("status") != "available" or not all(f["id"] for f in fighters):
            skipped.append({"order": order, "fighters": fighters,
                            "reason": "Not enough UFC fights to forecast" if forecast else "No forecast"})
            continue
        blends[len(picks)] = forecast.get("blend")
        label, record = forecast.get("label", label), forecast.get("record", record)
        forecast_revision = forecast.get("revision") or forecast_revision
        p = [round(float(x), 4) for x in forecast["probabilities"]]
        favorite = 0 if p[0] >= p[1] else 1
        if (bout.get("market") or {}).get("american") and event.get("market_source"):
            posted[len(picks)] = posted_price(bout["market"]["american"], event["market_source"])
        picks.append({"order": order, "group": bout.get("group"), "division": bout.get("division"),
                      "title": bool(bout.get("title")), "rounds": bout.get("rounds"), "fighters": fighters,
                      "probabilities": p, "pick": fighters[favorite]["id"], "pick_name": fighters[favorite]["name"],
                      "rating_gap": forecast.get("rating_gap"), "provisional": bool(forecast.get("provisional")),
                      "inactive": bool(forecast.get("stale"))})
    if not picks:
        raise SystemExit("No bout on this card has a forecast to publish.")

    market_source = None
    if market:
        found, market_source = market_reference(market, date.fromisoformat(event["date"]),
                                                {i: [f["name"] for f in pick["fighters"]] for i, pick in enumerate(picks)}, now)
        for i, quote_ in found.items():
            picks[i]["market"] = quote_
    for i, pick in enumerate(picks):
        if "market" not in pick and i in posted:             # a dated sportsbook page saved for this card
            pick["market"] = posted[i]
        if blends.get(i) and pick.get("market"):
            pick["with_market"] = market_pick(pick, blends[i])

    model = {"name": "UPSET forecast", "label": label, "record_before_publishing": record,
             "data_through": meta.get("latest_bout"), "forecast_revision": forecast_revision}
    if rating_snapshot:
        manifest_path = Path(rating_snapshot) / "manifest.json"
        snapshot_manifest = json.loads(manifest_path.read_text())
        model.update({"snapshot": Path(rating_snapshot).name, "revision": snapshot_manifest.get("revision"),
                      "snapshot_manifest_sha256": digest(manifest_path.read_bytes())})
    if forecast_adjustment:
        manifest_path = Path(forecast_adjustment) / "manifest.json"
        model["forecast_adjustment"] = {"folder": Path(forecast_adjustment).name,
                                       "revision": json.loads(manifest_path.read_text()).get("revision"),
                                       "manifest_sha256": digest(manifest_path.read_bytes())}

    payload = {"version": VERSION, "frozen_at": iso(now),
               "event": {key: event.get(key) for key in ("slug", "name", "headline", "date", "venue", "starts_at", "starts_at_basis",
                                                        "source_url", "schedule_reviewed_on")},
               "model": model, "rules": RULES, "picks": picks, "not_picked": skipped,
               "market_source": market_source}
    if season is not None:
        payload["season"] = season
    if replaced:
        payload["supersedes"] = replaced
    body = dump(payload)
    folder.mkdir(parents=True)
    (folder / "picks.json").write_bytes(body)
    manifest = {"version": VERSION, "slug": folder.name, "event_slug": slug, "frozen_at": iso(now), "picks_sha256": digest(body),
                "picks_bytes": len(body), "tool": "src/upset/predictions/published_picks.py"}
    if replaced:
        manifest["supersedes"] = replaced
    (folder / "manifest.json").write_bytes(dump(manifest))
    return folder, payload, manifest


# ---------------------------------------------------------------- grade

def load_frozen(folder):
    folder = Path(folder)
    manifest = json.loads((folder / "manifest.json").read_text())
    body = (folder / "picks.json").read_bytes()
    if manifest.get("version") != VERSION or digest(body) != manifest.get("picks_sha256"):
        raise ValueError(f"{folder}/picks.json does not match its fingerprint.")
    return manifest, json.loads(body)


def score(p_winner):
    p = min(max(p_winner, 1e-6), 1 - 1e-6)
    return -math.log(p), (1 - p) ** 2


def grade(folder, database, now=None, regrade=False, results=None, closing_market=None):
    """Grade against the database, or against reviewed official results (a results-only folder built by
    upset.data.historical_results) when the card's statistics have not been imported yet. closing_market is a later
    odds archive: it records whether each line moved toward UPSET between the lock and the last price before the card."""
    from upset.data.viewer_events import reviewed_bout

    folder = Path(folder)
    manifest, picks = load_frozen(folder)
    target = folder / "graded.json"
    if target.exists():
        if not regrade:
            raise SystemExit(f"{target} exists. Pass --regrade to grade again; the old file is kept.")
        target.rename(folder / ("graded-" + utc_now().strftime("%Y%m%dT%H%M%SZ") + ".json"))
    card = date.fromisoformat(picks["event"]["date"])
    if results is not None:
        official = json.loads((Path(results) / "results.json").read_text())
        manifest_r = json.loads((Path(results) / "manifest.json").read_text())
        if manifest_r["results_sha256"] != digest((Path(results) / "results.json").read_bytes()):
            raise ValueError(f"{results}/results.json does not match its manifest.")
        event = next((e for e in official["events"] if e["slug"] == picks["event"]["slug"]), None)
        if event is None:
            raise SystemExit(f"{results} has no official results for {picks['event']['slug']}.")
        bouts = [{"id": b["id"], "fighters": b["fighters"], "winner_id": b["winner_id"], "method": b["method"],
                  "round": b["round"], "time": b["time"],
                  "outcome": b.get("result", "decisive")} for b in event["bouts"]]
    else:
        with closing(sqlite3.connect(database)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT id,payload FROM fights WHERE event_date BETWEEN ? AND ?",
                              ((card - timedelta(days=1)).isoformat(), (card + timedelta(days=1)).isoformat())).fetchall()
        bouts = [reviewed_bout(json.loads(row["payload"]), row["id"]) for row in rows]
    by_pair = {frozenset(f["id"] for f in bout["fighters"]): bout for bout in bouts}
    from importlib.resources import files
    from upset.data.upcoming_market import attach_published_moneylines
    published = json.loads(files("upset").joinpath("web/ufc_event_moneylines.json").read_text())
    priced = attach_published_moneylines({**picks["event"], "bouts": picks["picks"]}, published)
    benchmark = {p["order"]: p["market"] for p in priced["bouts"] if (p.get("market") or {}).get("american")}
    closing_prices = {}
    if closing_market:
        cutoff = lock_deadline(picks["event"])
        closing_prices, _ = market_reference(closing_market, card, {p["order"]: [f["name"] for f in p["fighters"]] for p in picks["picks"]}, cutoff)
    graded_rows = []
    for pick in picks["picks"]:
        ids = [f["id"] for f in pick["fighters"]]
        bout = by_pair.get(frozenset(ids))
        row = {"order": pick["order"], "fighters": ids}
        if bout is None:
            row["status"] = "pending" if not bouts else "not_held"
        elif bout["outcome"] != "decisive":
            row.update(status="void", outcome=bout["outcome"], fight_id=bout["id"])
        else:
            won = ids.index(bout["winner_id"])
            log_loss, brier = score(pick["probabilities"][won])
            row.update(status="graded", fight_id=bout["id"], winner_id=bout["winner_id"], method=bout["method"],
                       round=bout["round"], time=bout["time"], correct=bout["winner_id"] == pick["pick"],
                       log_loss=round(log_loss, 5), brier=round(brier, 5),
                       upset=pick["probabilities"][won] < .5)
            market = pick.get("market")
            if market is None and pick["order"] in benchmark:
                source = priced["market_source"]
                lines = [int(n) for n in benchmark[pick["order"]]["american"]]
                implied = [100 / (100+n) if n > 0 else -n / (100-n) for n in lines]
                market = {"probabilities": [p / sum(implied) for p in implied], **source}
                row["published_market"] = market
            if market:
                m_loss, m_brier = score(market["probabilities"][won])
                row["market"] = {"correct": market["probabilities"][won] > .5,
                                 "log_loss": round(m_loss, 5), "brier": round(m_brier, 5)}
            if pick.get("with_market"):
                b_loss, b_brier = score(pick["with_market"]["probabilities"][won])
                row["with_market"] = {"correct": pick["with_market"]["pick"] == bout["winner_id"],
                                      "log_loss": round(b_loss, 5), "brier": round(b_brier, 5)}
            line = line_move(pick, closing_prices.get(pick["order"]))
            if line:
                row["line_move"] = line
        graded_rows.append(row)
    payload = {"version": GRADE_VERSION, "slug": picks["event"]["slug"], "picks_sha256": manifest["picks_sha256"],
               "graded_at": iso(now or utc_now()), "database": Path(database).parent.name,
               "database_sha256": digest(Path(database).read_bytes()), "results": graded_rows,
               "summary": summarize([(p, r) for p, r in zip(picks["picks"], graded_rows)])}
    if results is not None:
        payload["official_results"] = {"folder": Path(results).name, "results_sha256": manifest_r["results_sha256"]}
    target.write_bytes(dump(payload))
    return payload


def line_move(pick, last):
    """Points the market moved toward UPSET's number after the lock (negative: away from it)."""
    if not last or not pick.get("market") or last["book"] != pick["market"].get("book"):
        return None
    if parse_time(last["observed_at"]) <= parse_time(pick["market"]["observed_at"]):
        return None
    then, now_ = pick["market"]["probabilities"][0], last["probabilities"][0]
    toward = 1 if pick["probabilities"][0] > then else -1
    return {"last_price": last, "toward_upset": round(toward * (now_ - then), 4)}


def summarize(pairs):
    graded = [r for _, r in pairs if r.get("status") == "graded"]
    priced = [r for r in graded if r.get("market")]
    out = {"picks": len(pairs), "graded": len(graded),
           "pending": sum(r.get("status") == "pending" for _, r in pairs),
           "void": sum(r.get("status") in ("void", "not_held") for _, r in pairs),
           "correct": sum(r["correct"] for r in graded),
           "log_loss": round(sum(r["log_loss"] for r in graded) / len(graded), 4) if graded else None,
           "market_bouts": len(priced)}
    if priced:
        out.update(upset_correct_on_market_bouts=sum(r["correct"] for r in priced),
                   market_correct=sum(r["market"]["correct"] for r in priced),
                   upset_log_loss_on_market_bouts=round(sum(r["log_loss"] for r in priced) / len(priced), 4),
                   market_log_loss=round(sum(r["market"]["log_loss"] for r in priced) / len(priced), 4))
    blended = [r for r in priced if r.get("with_market")]
    if blended:
        out.update(with_market_bouts=len(blended), with_market_correct=sum(r["with_market"]["correct"] for r in blended),
                   with_market_log_loss=round(sum(r["with_market"]["log_loss"] for r in blended) / len(blended), 4))
    moved = [r["line_move"]["toward_upset"] for r in graded if r.get("line_move")]
    if moved:
        out.update(line_moves=sum(m != 0 for m in moved), line_moves_toward_upset=sum(m > 0 for m in moved))
    return out


# ---------------------------------------------------------------- record for the site

def load_record(root=DEFAULT_ROOT):
    """Every published card, newest first, with grades when they exist. Bad fingerprints are reported, not hidden."""
    root = Path(root)
    events, pairs, seasons = [], [], load_seasons(root)
    for folder in sorted(p for p in root.glob("*") if p.is_dir() and SLUG.fullmatch(p.name)) if root.exists() else []:
        try:
            manifest, picks = load_frozen(folder)
        except (ValueError, OSError, json.JSONDecodeError) as error:
            events.append({"slug": folder.name, "error": str(error)})
            continue
        graded = None
        if (folder / "graded.json").exists():
            graded = json.loads((folder / "graded.json").read_text())
            if graded.get("picks_sha256") != manifest["picks_sha256"]:
                graded = None
        results = {r["order"]: r for r in graded["results"]} if graded else {}
        rows = [{**pick, "result": results.get(pick["order"], {"status": "pending"})} for pick in picks["picks"]]
        events.append({"slug": folder.name, "season": picks.get("season") or season_of(picks["event"]["date"], seasons),
                       "event": picks["event"], "frozen_at": picks["frozen_at"],
                       "published_after_start": bool(picks["event"].get("starts_at") and
                           parse_time(picks["frozen_at"]) >= parse_time(picks["event"]["starts_at"])),
                       "sha256": manifest["picks_sha256"], "model": picks["model"], "rules": picks["rules"],
                       "market_source": picks.get("market_source"), "picks": rows,
                       "not_picked": picks["not_picked"], "graded_at": graded and graded["graded_at"],
                       "summary": summarize([(p, r["result"]) for p, r in zip(picks["picks"], rows)]),
                       "supersedes": picks.get("supersedes"), "_picks": picks["picks"]})
    # A re-locked card counts once: the replaced lock stays on file and is listed under the lock that replaced it.
    replaced = {e["supersedes"]["folder"]: e for e in events if e.get("supersedes")}
    kept = []
    for e in events:
        if e["slug"] in replaced:
            replaced[e["slug"]].setdefault("replaces", []).append(
                {"slug": e["slug"], "frozen_at": e.get("frozen_at"), "sha256": e.get("sha256"),
                 "forecast_revision": (e.get("model") or {}).get("forecast_revision") or (e.get("model") or {}).get("revision"),
                 "error": e.get("error")})
        else:
            kept.append(e)
    # A card published after its start is shown with its grades but is not a real prediction, so no total counts it.
    # Each season still reports what the total was with it.
    by_season, with_late = defaultdict(list), defaultdict(list)
    for e in kept:
        if not e.get("error"):
            rows = [(pick, row["result"]) for pick, row in zip(e["_picks"], e["picks"])]
            with_late[e["season"]] += rows
            if not e["published_after_start"]:
                by_season[e["season"]] += rows
    pairs = [pair for group in by_season.values() for pair in group]
    for e in kept:
        e.pop("_picks", None)
    kept.sort(key=lambda e: (e.get("event") or {}).get("date", ""), reverse=True)
    return {"events": kept, "summary": summarize(pairs),
            "seasons": [{**s, "summary": summarize(by_season[s["season"]]),
                         "summary_with_late": summarize(with_late[s["season"]]),
                         "cards": sum(e.get("season") == s["season"] and not e["published_after_start"]
                                      for e in kept if not e.get("error")),
                         "late_cards": sum(e.get("season") == s["season"] and e["published_after_start"]
                                           for e in kept if not e.get("error"))} for s in reversed(seasons)]}


def picks_file(root, slug):
    if not SLUG.fullmatch(slug):
        raise KeyError(slug)
    path = Path(root) / slug / "picks.json"
    if not path.is_file():
        raise KeyError(slug)
    return path.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("freeze", help="Freeze a scheduled card's forecasts.")
    f.add_argument("--api", default="http://127.0.0.1:8768")
    f.add_argument("--slug", required=True)
    f.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    f.add_argument("--market", type=Path, help="CC0 daily odds archive (zip) for a market reference.")
    f.add_argument("--rating-snapshot", type=Path)
    f.add_argument("--forecast", "--forecast-adjustment", dest="forecast_adjustment", type=Path, help="Forecast release folder the server used (its fingerprint is recorded in the lock).")
    f.add_argument("--folder", help="Re-lock only: new folder name, e.g. ufc-334-r2.")
    f.add_argument("--supersedes", help="Re-lock only: the earlier lock's folder. It is kept and listed as replaced.")
    g = sub.add_parser("grade", help="Grade a frozen card against a newer database.")
    g.add_argument("--slug", required=True)
    g.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    g.add_argument("--database", type=Path, required=True)
    g.add_argument("--regrade", action="store_true")
    g.add_argument("--results", type=Path, help="Reviewed official results folder, for a card whose stats are not imported yet.")
    g.add_argument("--closing-market", type=Path, help="Later odds archive, to record which way each line moved after the lock.")
    args = parser.parse_args()
    if args.command == "freeze":
        live = json.loads(LIVE_RELEASE.read_text()) if LIVE_RELEASE.exists() else {}
        for option, key in (("rating_snapshot", "rating_snapshot"), ("forecast_adjustment", "forecast_v6"), ("market", "market_archive")):
            if getattr(args, option) is None and live.get(key):
                setattr(args, option, Path(live[key]))
        folder, payload, manifest = freeze(args.api, args.slug, args.root, args.market, args.rating_snapshot,
                                           forecast_adjustment=args.forecast_adjustment, folder_name=args.folder,
                                           supersedes=args.supersedes)
        print(f"Froze {len(payload['picks'])} picks for {payload['event']['name']} at {manifest['frozen_at']}")
        print(f"Fingerprint (SHA-256 of {folder}/picks.json): {manifest['picks_sha256']}")
        for pick in payload["picks"]:
            side = [f["id"] for f in pick["fighters"]].index(pick["pick"])
            m = pick.get("market")
            names = " vs ".join(f["name"] for f in pick["fighters"])
            print(f"  {names:<40} pick {pick['pick_name']:<22} {pick['probabilities'][side]:.0%}"
                  + (f"   with market: {pick['with_market']['pick_name']} {max(pick['with_market']['probabilities']):.0%}" if pick.get("with_market") else "")
                  + (f"   market {m['probabilities'][side]:.0%} ({m['book']}, {m['observed_at'][:16]})" if m else "   no market match"))
    else:
        payload = grade(args.root / args.slug, args.database, regrade=args.regrade, results=args.results,
                        closing_market=args.closing_market)
        print(json.dumps(payload["summary"], indent=1))


if __name__ == "__main__":
    main()
