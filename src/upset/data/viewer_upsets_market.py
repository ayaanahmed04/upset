"""Upset Tracker by the betting market: every UFC fight since 2010 that the market's underdog won.

The market is the usual definition of an upset and covers debuts, which the UPSET rating can't
judge well (a debut fighter has no UFC record yet). Each upset also shows what the UPSET forecast
said going in, and how many of them UPSET saw coming.
"""

import json
from datetime import date, timedelta

from upset.data.audit_cito_archive import _name
from upset.data.build_market_odds import american, fair
from upset.data.viewer_events import reviewed_bout

LIST_LIMIT = 60
UPSET_LINE = 0.45  # a clear underdog: under a 45% market chance, about +120 or longer


def side(estimate, fighter, day):
    grade = estimate(fighter["id"], day) if fighter.get("id") else None
    available = grade is not None and grade.get("status") == "available"
    return {"id": fighter.get("id"), "name": fighter["name"],
            "grade": grade["score"] if available else None,
            "prior_bouts": grade.get("bouts", 0) if available else 0}


def results_only_entries(historical, record):
    """Recent cards known only from official results (statistics not imported yet), priced from the line
    frozen with UPSET's locked picks. The locked pick is also what UPSET said before the fight."""
    locked = {}
    for event in (record or {}).get("events", []):
        for pick in event.get("picks", []):
            locked[event["event"]["slug"], frozenset(f["id"] for f in pick["fighters"])] = (pick, event)
    out = []
    for key, bout in (historical or {}).get("bouts", {}).items():
        found = locked.get((bout["event"]["slug"], frozenset(f["id"] for f in bout["fighters"])))
        if found is None or not found[0].get("market") or found[1]["event"]["date"] != bout["date"]:
            continue
        pick, event = found
        order = [f["id"] for f in pick["fighters"]]
        ids = [f["id"] for f in bout["fighters"]]
        flip = order != ids
        m = pick["market"]
        probs = m["probabilities"][::-1] if flip else m["probabilities"]
        odds = m["decimal_odds"][::-1] if flip else m["decimal_odds"]
        forecast = pick["probabilities"][::-1] if flip else pick["probabilities"]
        title = bool(pick.get("title"))
        out.append({"id": key, "bout": {"id": key, "date": bout["date"], "fighters": bout["fighters"], "winner_id": bout["winner_id"],
                                        "outcome": bout["outcome"], "method": bout["method"], "title": title},
                    "market": {"fighter_ids": ids, "probability_a": probs[0], "american": [american(o) for o in odds],
                               "decimal_odds": odds, "basis": m["book"] + " line frozen " + m["observed_at"][:10] + " with the locked picks",
                               "books": 1, "date": bout["date"]},
                    "forecast_a": forecast[0]})
    return out


def matched_scorecards(sheet, bout, order, won):
    """Publish staged round cards only if each named card agrees with its reviewed total."""
    if sheet is None:
        return None
    totals = {_name(name): [int(p) for p in total.split("-")]
              for name, total in zip(bout["judges"], bout["scorecards"], strict=True)}
    judges = sheet["judges"]
    if len(judges) != 3 or {_name(j["name"]) for j in judges} != set(totals):
        raise ValueError("Tracker scorecard judges differ from reviewed totals.")
    output = []
    for judge in judges:
        rounds = judge["rounds"]
        if len(rounds) != bout["round"] or any(
                len(p) != 2 or any(type(n) is not int or not 0 <= n <= 10 for n in p) for p in rounds):
            raise ValueError("Tracker scorecard round rows are incomplete or invalid.")
        oriented = [[p[i] for i in order] for p in rounds]
        total = list(map(sum, zip(*oriented)))
        if total != totals[_name(judge["name"])]:
            raise ValueError("Tracker scorecard round scores disagree with the reviewed total.")
        output.append({"name": judge["name"], "rounds": [p[::1 if won == 0 else -1] for p in oriented]})
    return {"judges": output, "source": sheet["source"], "official_source": bout["scorecard_source"]}


def reviewed_market_entries(historical, reviews):
    """Join published prices by reviewed event, provider bout ID and both fighter names."""
    out = []
    for review in reviews:
        event = historical.get("events", {}).get(review["slug"])
        if event is None:
            continue
        if event["date"] != review["date"]:
            raise ValueError("Tracker odds review date differs from the reviewed event.")
        by_source = {bout["source_bout_id"]: bout for bout in event["bouts"] if "source_bout_id" in bout}
        seen = set()
        for quote in review["bouts"]:
            source_id = quote["source_bout_id"]
            bout = by_source.get(source_id)
            if not bout or source_id in seen:
                raise ValueError("Tracker odds reference an unknown or duplicate bout.")
            seen.add(source_id)
            sides = [_name(f["name"]) for f in bout["fighters"]]
            price_names = list(map(_name, quote["fighters"]))
            if len(set(sides)) != 2 or set(sides) != set(price_names):
                raise ValueError("Tracker odds participants differ from the reviewed result.")
            order = [price_names.index(name) for name in sides]
            lines = [quote["moneyline"][i] for i in order]
            if any(type(odd) is not int or abs(odd) < 100 for odd in lines):
                raise ValueError("Invalid moneyline in the tracker odds review.")
            odds = [1 + (odd / 100 if odd > 0 else 100 / -odd) for odd in lines]
            chance = fair(*odds)
            if chance is None:
                raise ValueError("Tracker odds fail the two-way price check.")
            winner = next((i for i, fighter in enumerate(bout["fighters"])
                           if fighter["id"] == bout.get("winner_id") and fighter["id"]), None)
            if bout.get("identity_pending"):
                winner = sides.index(_name(bout["winner_name"]))
            if winner is None:
                continue
            key = bout.get("id") or f"{event['slug']}:pending:{source_id}"
            result = {**bout, "outcome": "decisive", "winner_side": winner, "event_slug": event["slug"],
                      "title": bool(bout.get("title")), "finish_round": bout["round"], "finish_time": bout["time"],
                      "tracker_scorecards": matched_scorecards(quote.get("scorecards"), bout, order, winner)}
            out.append({"id": key, "bout": result, "forecast_a": None,
                        "market": {"fighter_ids": [f["id"] for f in bout["fighters"]], "probability_a": chance,
                                   "american": [f"{odd:+d}" for odd in lines], "books": 1, "date": event["date"],
                                   "basis": f"{review['book']} pre-fight preview", "source_url": review["source"]}})
    return out


def published_prices(db, market, review):
    """Published closing odds for upsets the odds archive misses, and for a few where its one line was far off.

    Returns ({fight id: entry}, ids listed but not counted). Only upsets were looked up for the missing fights, so
    counting them would inflate the share of fights that end in an upset.
    """
    entries, uncounted = {}, set()
    for row in review["fights"]:
        fid, (win, lose) = row["fight_id"], row["moneyline"]
        found = db.execute("SELECT payload FROM fights WHERE id=?", (fid,)).fetchone()
        bout = found and reviewed_bout(json.loads(found[0]), fid)
        names = bout and [_name(f["name"]) for f in bout["fighters"]]
        if not bout or bout["date"] != row["date"] or set(names) != {_name(row["winner"]), _name(row["loser"])} \
                or bout["fighters"][names.index(_name(row["winner"]))]["id"] != bout["winner_id"]:
            raise ValueError(f"Published odds don't match the reviewed fight: {row['winner']} vs {row['loser']}.")
        if ("replaces" in row) != (fid in market):
            if fid in market:
                continue                                   # the archive has a price now, so keep that one
            raise ValueError(f"No archived line to replace: {row['winner']} vs {row['loser']}.")
        flip = names[0] != _name(row["winner"])
        lines = [lose, win] if flip else [win, lose]
        odds = [1 + (n / 100 if n > 0 else 100 / -n) for n in lines]
        chance = fair(*odds)
        if chance is None or any(type(n) is not int or abs(n) < 100 for n in lines):
            raise ValueError(f"Invalid published odds: {row['winner']} vs {row['loser']}.")
        entries[fid] = {"fighter_ids": [f["id"] for f in bout["fighters"]], "probability_a": chance,
                        "american": [f"{n:+d}" for n in lines], "books": 1, "date": bout["date"],
                        "basis": row["book"], "source_url": row["source"]}
        if fid not in market:
            uncounted.add(fid)
    return entries, uncounted


def add_market_upsets(index, db, snapshot, market, estimate, extra=(), published=None):
    """Adds index["market"]: lists and counts for the market-based tracker. `extra` adds results-only bouts
    (see results_only_entries), `published` reviewed prices (see published_prices)."""
    eligible, upsets = {}, []
    market = dict(market)
    extra_bouts, extra_forecast, uncounted = {}, {}, set()
    if published:
        prices, uncounted = published_prices(db, market, published)
        market.update(prices)
    for item in extra:
        market[item["id"]] = item["market"]
        extra_bouts[item["id"]] = item["bout"]
        extra_forecast[item["id"]] = item["forecast_a"]
    ids = list(market)
    payloads = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        rows = db.execute("SELECT id,payload FROM fights WHERE id IN (%s)" % ",".join("?" * len(chunk)), chunk)
        payloads.update({row["id"]: json.loads(row["payload"]) for row in rows})
    for fid, entry in market.items():
        if fid in extra_bouts:
            bout = extra_bouts[fid]
        elif fid not in payloads:
            continue
        else:
            bout = reviewed_bout(payloads[fid], fid)
        if bout["outcome"] != "decisive":
            continue
        ids_ = [f["id"] for f in bout["fighters"]]
        if ids_ != entry["fighter_ids"]:
            continue
        won = bout.get("winner_side")
        if won is None:
            if bout.get("winner_id") is None:
                continue
            won = ids_.index(bout["winner_id"])
        if fid not in uncounted:
            eligible[fid] = entry
        chance = entry["probability_a"] if won == 0 else 1 - entry["probability_a"]
        if chance >= UPSET_LINE:
            continue
        forecast = snapshot.forecasts.get(fid)
        upset_chance = None
        if extra_forecast.get(fid) is not None:
            upset_chance = extra_forecast[fid] if won == 0 else 1 - extra_forecast[fid]
        elif forecast is not None and bout["winner_id"] in forecast["fighter_ids"] and min(forecast["prior_decisive_bouts"]) >= 1:
            p = forecast["forecast"]
            upset_chance = p if forecast["fighter_ids"][0] == bout["winner_id"] else 1 - p
        day = bout["date"]
        winner = side(estimate, bout["fighters"][won], day)
        loser = side(estimate, bout["fighters"][1 - won], day)
        upsets.append({"id": fid, "date": day, "method": bout["method"], "title": bout["title"],
                       "winner": winner, "opponent": loser, "event_slug": bout.get("event_slug"),
                       "identity_pending": bool(bout.get("identity_pending")),
                       "finish_round": bout.get("finish_round") or bout.get("round"),
                       "finish_time": bout.get("finish_time") or bout.get("time"),
                       "scorecards": bout.get("tracker_scorecards"),
                       "gap": (loser["grade"] - winner["grade"]) if winner["grade"] is not None and loser["grade"] is not None else None,
                       "market_chance": round(chance, 4), "winner_line": entry["american"][won],
                       "favorite_line": entry["american"][1 - won], "market_basis": entry["basis"],
                       "market_source_url": entry.get("source_url"), "forecast_source":
                       "Saved pick" if extra_forecast.get(fid) is not None else "Historical replay" if upset_chance is not None else None,
                       "books": entry["books"], "upset_chance": None if upset_chance is None else round(upset_chance, 4),
                       "upset_saw_it": upset_chance is not None and upset_chance > .5})
    upsets.sort(key=lambda u: (u["date"], u["id"]), reverse=True)
    shocks = sorted(upsets, key=lambda u: (u["market_chance"], u["date"]))
    latest = max((r["date"] for r in eligible.values()), default=None)
    recent_since = (date.fromisoformat(latest) - timedelta(days=364)).isoformat() if latest else None
    wins, chances = {}, {}
    for entry in eligible.values():
        if recent_since and entry["date"] >= recent_since:
            p_a = entry["probability_a"]
            if min(p_a, 1 - p_a) < UPSET_LINE:
                uid = entry["fighter_ids"][0 if p_a < .5 else 1]
                if uid is not None:
                    chances[uid] = chances.get(uid, 0) + 1
    counted = [u for u in upsets if u["id"] not in uncounted]
    for upset in counted:
        if upset["winner"]["id"] is not None and recent_since and upset["date"] >= recent_since:
            wins.setdefault(upset["winner"]["id"], []).append(upset)
    repeat = [{"fighter": rows[0]["winner"], "wins": len(rows), "opportunities": chances.get(uid, len(rows)),
               "recent_results": [{"id": r["id"], "date": r["date"], "opponent": r["opponent"], "winner_chance": r["market_chance"]}
                                  for r in rows]}
              for uid, rows in wins.items() if len(rows) > 1]
    repeat.sort(key=lambda row: (-row["wins"], row["opportunities"], row["fighter"]["name"]))
    index["market"] = {
        "first": min((u["date"] for u in counted), default=None), "latest": latest, "recent_since": recent_since,
        "decided_bouts": len(eligible), "upsets": len(counted), "listed": len(upsets), "upset_line": UPSET_LINE,
        "upset_saw_it": sum(u["upset_saw_it"] for u in counted),
        "with_upset_forecast": sum(u["upset_chance"] is not None for u in counted),
        "shocks": shocks[:LIST_LIMIT], "latest_upsets": upsets[:LIST_LIMIT],
        "title_upsets": [u for u in upsets if u["title"]],
        "saw_it": sorted((u for u in upsets if u["upset_saw_it"]), key=lambda u: (u["market_chance"], u["date"]))[:LIST_LIMIT],
        "saw_it_latest": [u for u in upsets if u["upset_saw_it"]][:LIST_LIMIT],
        "repeat_winners": repeat[:8],
        "recent_shock": min((u for u in upsets if recent_since and u["date"] >= recent_since),
                            key=lambda u: u["market_chance"], default=None),
        "source": "UFC Betting Odds Daily, saved pre-fight lines, reviewed sportsbook previews and published closing odds. "
                  "The bookmaker margin is removed in each case."}
    return index
