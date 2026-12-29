"""Fill in fight stats missing from recent cards, from UFCalendar's free API.

    .venv/bin/python -m upset.data.ufcalendar_fill          (or double-click "Get missing stats.command")

Order, inside one free month (100 requests, 10 a minute):
  1. Test the source. Two UFC 335 fights are compared, number by number, with the stats UPSET already reviewed.
     Under 97% agreement it stops there.
  2. For every results file marked "stats": "pending", fetch each fight's totals and rounds. A fight is accepted only
     if the names, round and clock match the official result, the rounds add up to the totals, and the strikes add up.
  3. Closing odds for the recent cards and the current line for the next one (one request a card).
  4. Judges' round-by-round scorecards for the decisions, with whatever requests are left.

Every response is kept in data/raw/ufcalendar/ and reused, so a second run continues where the first stopped. The
result is a new folder of candidate results files. Nothing live changes: they still need a review.
UFCalendar's terms (read December 28, 2026) allow storing and showing the data, not offering it as a dataset or API.
The key is read from UFCALENDAR_API_KEY in .env and is never printed or saved anywhere else.
"""

import argparse
import getpass
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from upset.data.audit_cito_archive import _name
from upset.data.historical_results import BREAKDOWN, fight_page_stats, official_indexes
from upset.data.viewer_events import ROUND_FIELDS

BASE = "https://api.ufcalendar.com/v1"
RAW = Path("data/raw/ufcalendar")
MAPPINGS = Path("data/mappings")
DATABASE = Path("data/processed/research_2026_11_10_reviewed_v3/upset.sqlite")
SCHEDULE = Path("src/upset/web/research_events.json")
# Two three-round decisions whose numbers were the same in Cito on December 13 and December 28. Others were revised.
CONTROL = ("ufc-335", (("Brandon Moreno", "Charles Johnson"), ("King Green", "Jared Gordon")))
AGREEMENT = .97
MONTHLY = 95                         # the free plan has 100; keep a few in hand
KEY = re.compile(r"[A-Za-z0-9_\-]{16,200}")
RENAMED = {"control_time_sec": "control_seconds"}
STATS = (*ROUND_FIELDS, *BREAKDOWN)
EXTRA = ("total_strikes_landed", "total_strikes_attempted", "reversals",
         *(k.replace("landed", "attempted") for k in BREAKDOWN))


class Stop(Exception):
    """The run has to end here; what was fetched is saved."""


class Client:
    def __init__(self, key, get, root=RAW, *, delay=6.5, sleep=time.sleep, today=None, log=print):
        self.key, self.get, self.root, self.delay, self.sleep, self.log = key, get, Path(root), delay, sleep, log
        self.counter = self.root / f"requests_{(today or date.today()).strftime('%Y_%m')}.json"
        self.used = json.loads(self.counter.read_text())["used"] if self.counter.exists() else 0
        self.started = False

    def left(self):
        return MONTHLY - self.used

    def fetch(self, path, **params):
        query = "&".join(f"{k}={v}" for k, v in params.items())
        saved = self.root / (re.sub(r"[^a-z0-9]+", "-", (path + "-" + query).lower()).strip("-") + ".json")
        if saved.exists():
            return json.loads(saved.read_text())["response"]
        for attempt in range(4):
            if self.left() <= 0:
                raise Stop("this month's free requests are used up. Run it again next month and it will carry on.")
            if self.started:
                self.sleep(self.delay)
            self.started = True
            try:
                answer = self.get(f"{BASE}/{path}", params=params, timeout=30,
                                  headers={"Authorization": f"Bearer {self.key}", "Accept": "application/json"})
            except OSError as error:
                raise Stop(f"the connection failed ({type(error).__name__}). Run it again to carry on.") from None
            try:
                body = answer.json()
            except ValueError:
                body = {}
            error = body.get("error") if isinstance(body, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
            if answer.status_code == 429 and code != "quota_exceeded" and attempt < 3:
                self.sleep(60)       # the per-minute limit; not counted against the month
                continue
            break
        self.root.mkdir(parents=True, exist_ok=True)
        self.used += 1
        self.counter.write_text(json.dumps({"used": self.used}) + "\n")
        if answer.status_code == 401:
            raise Stop("UFCalendar didn't accept the key. Check UFCALENDAR_API_KEY in .env.")
        if code == "quota_exceeded":
            raise Stop("UFCalendar says this month's free requests are used up.")
        if answer.status_code == 404:
            body = {"data": None}
        elif answer.status_code != 200 or not isinstance(body, dict) or "data" not in body:
            raise Stop(f"UFCalendar answered HTTP {answer.status_code} ({code or 'no reason given'}) for {path}.")
        text = json.dumps({"source_url": f"{BASE}/{path}" + ("?" + query if query else ""),
                           "observed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "http_status": answer.status_code, "response": body}, ensure_ascii=False)
        if self.key in text:
            raise Stop("a response repeated the key, so it was not saved.")
        if body["data"] or path.endswith("/scorecards"):     # an empty answer may just be early: ask again next time
            saved.write_text(text + "\n")
        return body


def find_event(events, day):
    near = {day, (date.fromisoformat(day) + timedelta(days=1)).isoformat()}      # starts_at is in UTC
    cards = [e for e in events if "contender" not in (e.get("title") or "").lower()]
    exact = [e for e in cards if (e.get("slug") or "").endswith(day)]
    found = exact or [e for e in cards if (e.get("starts_at") or "")[:10] in near]
    return found[0] if len(found) == 1 else None


def pair(names):
    return frozenset(_name(n) for n in names)


def match_fight(item, card):
    """The provider's bout for one official result: same round and clock, and both names, or one name if the other is
    spelled differently (nobody fights twice on a card)."""
    names = pair(f["name"] for f in item["fighters"])
    found = [f for f in card if names & pair((f["fighter_a"]["name"], f["fighter_b"]["name"]))]
    if len(found) != 1:
        raise ValueError("not found on UFCalendar's card under these names")
    result = found[0].get("result") or {}
    if (result.get("round"), str(result.get("time") or "").lstrip("0")) != (item["round"], item["time"].lstrip("0")):
        raise ValueError(f"their result is R{result.get('round')} {result.get('time')}, ours is R{item['round']} {item['time']}")
    return found[0]


def line(row):
    out = {RENAMED.get(k, k): v for k, v in row.items()}
    if any(type(out.get(k)) is not int or out[k] < 0 for k in STATS):
        raise ValueError("a number is missing")
    return {k: out[k] for k in (*STATS, *EXTRA) if type(out.get(k)) is int}


def stat_lines(item, fight, totals, rounds):
    """The site's stat_lines block for one bout, or ValueError saying what doesn't add up."""
    ours = {_name(f["name"]): f["id"] for f in item["fighters"]}
    ids = {fight[s]["id"]: ours.get(_name(fight[s]["name"])) for s in ("fighter_a", "fighter_b")}
    for key in [k for k, uid in ids.items() if uid is None]:                     # the other spelling: whoever is left
        (ids[key],) = set(ours.values()) - set(ids.values())
    minutes, seconds = map(int, item["time"].split(":"))
    clock = {n: 300 for n in range(1, item["round"])} | {item["round"]: 60 * minutes + seconds}
    by_round = {}
    for row in rounds or []:
        key = ids.get(row.get("fighter_id")), row.get("round_number") or row.get("round")
        if key[0] is None or key[1] not in clock or key in by_round:
            raise ValueError("the rounds don't fit the result")
        by_round[key] = line(row)
        if by_round[key]["control_seconds"] > clock[key[1]]:
            raise ValueError("control time is longer than the round")
    if set(by_round) != {(uid, n) for uid in ids.values() for n in clock}:
        raise ValueError("a round is missing")
    given = {ids.get(row.get("fighter_id")): line(row) for row in totals or []}
    if set(given) != set(ids.values()):
        raise ValueError("the totals are missing a fighter")
    for uid, total in given.items():
        if any(total[k] != sum(by_round[uid, n][k] for n in clock) for k in STATS):
            raise ValueError("the rounds don't add up to the totals")
    order = [f["id"] for f in item["fighters"]]
    block = {"totals": [{"fighter_id": uid, "fight_duration_seconds": sum(clock.values()),
                         "source_time_format": "5 min rounds", **given[uid]} for uid in order],
             "round_rows": [{"source": "ufcalendar", "source_bout_id": str(fight["id"]), "source_fighter_id": uid,
                             "round_number": n, **by_round[uid, n]} for n in clock for uid in order]}
    fight_page_stats({**item, "stat_lines": block})      # the site's own check
    return block


def fetch_lines(client, item, card):
    fight = match_fight(item, card)
    rounds = client.fetch(f"fights/{fight['id']}/rounds")["data"]
    totals = client.fetch(f"fights/{fight['id']}/stats")["data"]
    return fight, stat_lines(item, fight, totals, rounds)


def agreement(ours, theirs):
    """Share of round-by-round numbers that are identical."""
    index = {(r["source_fighter_id"], r["round_number"]): r for r in theirs["round_rows"]}
    pairs = [(row[k], index.get((row["source_fighter_id"], row["round_number"]), {}).get(k))
             for row in ours["round_rows"] for k in STATS if k in row]
    return sum(a == b for a, b in pairs), len(pairs)


def load_results(mappings=MAPPINGS):
    files = {p: json.loads(p.read_text()) for p in sorted(Path(mappings).glob("*_official_results.json"))}
    return {p: d for p, d in files.items() if len(d["events"]) == 1}


def run(client, results, next_card=None, *, control=CONTROL, log=print):
    """Returns (report, {path: candidate results file})."""
    by_slug = {d["events"][0]["slug"]: d["events"][0] for d in results.values()}
    pending = {p: d for p, d in results.items() if d["events"][0].get("stats") == "pending"}
    report = {"control": None, "cards": [], "odds": {}, "scorecards": 0, "stopped": None}
    candidates = {}
    if not pending:
        return report, candidates
    test = by_slug[control[0]]
    days = [d["events"][0]["date"] for d in pending.values()] + [test["date"]]
    last = max([*days, (next_card or {}).get("date") or ""])
    try:
        window = {"org": "ufc", "from": min(days), "to": (date.fromisoformat(last) + timedelta(days=1)).isoformat(), "limit": 50}
        events = client.fetch("events", **window)["data"] or []
        if any(find_event(events, day) is None for day in days):
            events += client.fetch("events", **window, status="completed")["data"] or []
            events = list({e["slug"]: e for e in events}.values())

        def card_of(day):
            event = find_event(events, day)
            if event is None:
                raise Stop(f"UFCalendar has no single UFC card on {day}.")
            return event["slug"], client.fetch(f"events/{event['slug']}")["data"]["card"]

        log("Testing UFCalendar against UFC 335 stats you already have...")
        _, card = card_of(test["date"])
        same = total = 0
        for names in control[1]:
            item = next(b for b in test["bouts"] if pair(f["name"] for f in b["fighters"]) == pair(names))
            try:
                hits, count = agreement(item["stat_lines"], fetch_lines(client, item, card)[1])
            except ValueError as error:
                raise Stop(f"the test fight {' vs '.join(names)} failed: {error}.") from None
            same, total = same + hits, total + count
        report["control"] = {"same": same, "compared": total, "share": round(same / total, 4)}
        if same / total < AGREEMENT:
            raise Stop(f"only {same} of {total} test numbers matched, so nothing else was fetched.")
        log(f"  {same} of {total} numbers identical.")
        decisions = []
        for path, data in sorted(pending.items(), key=lambda x: x[1]["events"][0]["date"]):
            copy = deepcopy(data)
            event = copy["events"][0]
            slug, card = card_of(event["date"])
            entry = {"card": event["slug"], "filled": 0, "of": len(event["bouts"]), "left_out": []}
            report["cards"].append(entry)
            candidates[path] = copy
            event["stats_source"] = {"name": "UFCalendar", "url": f"{BASE}/events/{slug}"}
            for item in event["bouts"]:
                label = " vs ".join(f["name"] for f in item["fighters"])
                log(f"{event['slug']}: {label}")
                try:
                    fight, item["stat_lines"] = fetch_lines(client, item, card)
                except ValueError as error:
                    entry["left_out"].append({"fight": label, "reason": str(error)})
                    continue
                entry["filled"] += 1
                if item["method"].startswith("Decision"):
                    decisions.append(fight["id"])
            if entry["filled"]:
                event["stats"] = "fight and round statistics from UFCalendar" + (
                    "" if entry["filled"] == entry["of"] else f", {entry['filled']} of {entry['of']} bouts")
        log("Saving odds...")
        recent = [e["date"] for e in by_slug.values() if e["date"] >= min(days)]
        for day in sorted({*recent, *([next_card["date"]] if next_card else [])}):
            event = find_event(events, day)
            if event:
                rows = client.fetch(f"events/{event['slug']}/odds")["data"] or []
                report["odds"][day] = sum(bool((r or {}).get("consensus")) for r in rows)
        for n, fight in enumerate(decisions):
            if n == 0:
                log("Saving judges' scorecards...")
            if client.left() <= 0:
                break
            report["scorecards"] += client.fetch(f"fights/{fight}/scorecards")["data"] is not None
    except Stop as stop:
        report["stopped"] = str(stop)
    return report, {p: d for p, d in candidates.items() if any("stat_lines" in b for b in d["events"][0]["bouts"])}


def write_candidates(candidates, report, database, output):
    """Check each file with the site's own loader, then write a new folder."""
    if output.exists():
        raise ValueError("Use a new output folder.")
    with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as db:
        for data in candidates.values():
            official_indexes(db, data)
    output.mkdir(parents=True)
    for path, data in candidates.items():
        (output / path.name).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    (output / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")
    return output


def add_key(env=Path(".env"), ask=getpass.getpass):
    """Store the key in .env without showing it. Keeps every line already there."""
    print("This needs your free UFCalendar key (100 requests a month, no card).\n"
          "Get it here: https://www.ufcalendar.com/account/api\n")
    key = ask("Paste the key and press Return (it stays hidden): ").strip()
    if not KEY.fullmatch(key):
        raise SystemExit("That doesn't look like a key, so nothing was saved. Open this again to retry.")
    old = env.read_text() if env.exists() else ""
    if re.search(r"(?m)^\s*UFCALENDAR_API_KEY\s*=\s*\S", old):
        raise SystemExit("UFCALENDAR_API_KEY is already in .env. Nothing was changed.")
    with env.open("a") as stream:
        stream.write(("" if not old or old.endswith("\n") else "\n") + f"UFCALENDAR_API_KEY={key}\n")
    env.chmod(0o600)
    print("Saved in .env on this Mac.\n")
    return key


def describe(report, output, client):
    lines = []
    if report["control"]:
        lines.append(f"Test against UFC 335: {report['control']['same']} of {report['control']['compared']} numbers identical.")
    for card in report["cards"]:
        lines.append(f"{card['card']}: stats for {card['filled']} of {card['of']} fights.")
        lines += [f"    left out {x['fight']}: {x['reason']}" for x in card["left_out"]]
    if report["odds"]:
        lines.append("Odds: " + ", ".join(f"{day} ({n} fights)" for day, n in report["odds"].items()))
    if report["scorecards"]:
        lines.append(f"Judges' round scores: {report['scorecards']} decisions.")
    if report["stopped"]:
        lines.append("Stopped early: " + report["stopped"])
    if output:
        lines.append(f"Ready to review in {output}. The site hasn't changed.")
    lines.append(f"Requests used this month: {client.used} of 100.")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database", type=Path, default=DATABASE)
    args = parser.parse_args()
    import requests
    from dotenv import load_dotenv
    load_dotenv(Path(".env"))
    results = load_results()
    if not any(d["events"][0].get("stats") == "pending" for d in results.values()):
        print("No recent card is missing its stats.")
        return
    key = os.getenv("UFCALENDAR_API_KEY")
    if not key:
        if not sys.stdin.isatty():
            raise SystemExit("UFCALENDAR_API_KEY is missing from .env.")
        key = add_key()
    client = Client(key, requests.get)
    print("This takes about 10 minutes, because the free plan allows 10 requests a minute.\n")
    report, candidates = run(client, results, json.loads(SCHEDULE.read_text()).get("scheduled"),
                             log=lambda text: print(text, flush=True))
    output = None
    if candidates:
        n, stem = 1, f"data/processed/ufcalendar_stats_{date.today().strftime('%Y_%m_%d')}"
        while Path(f"{stem}_v{n}").exists():
            n += 1
        output = write_candidates(candidates, report, args.database, Path(f"{stem}_v{n}"))
    print("\n" + describe(report, output, client))


if __name__ == "__main__":
    main()
