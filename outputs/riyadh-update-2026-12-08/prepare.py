"""Assemble reviewed Riyadh results and UFC 335 schedule from cached Cito data."""
import json
import sqlite3
from collections import Counter
from pathlib import Path

from upset.data.export_cito_current_archive import normalize_completed_bout
from upset.data.quick_update import Fighters, rows_of
from upset.data.viewer_events import ROUND_FIELDS

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/quick_update/2026-12-08-review"
DB = ROOT / "data/processed/research_2026_11_10_reviewed_v3/upset.sqlite"
REG = ROOT / "data/processed/cito_current_2026_11_10_reviewed_v3/fighter_registry.json"
STAGE = Path("/private/tmp/upset-riyadh-2026-12-08")
SLUG = "ufc-fight-night-december-05-2026"
UFC = "https://www.ufc.com"
CARD = UFC + "/event/" + SLUG
SCORECARDS = UFC + "/news/ufc-saudi-arabia-official-scorecards-adesanya-vs-kopylov"
PRELIMS = UFC + "/news/ufc-saudi-arabia-prelim-results-adesanya-vs-kopylov"
RECAP = UFC + "/news/ufc-saudi-arabia-results-adesanya-vs-kopylov"
SCHEDULE = UFC + "/news/how-watch-and-stream-ufc"
BREAKDOWN = ("head_landed", "body_landed", "leg_landed", "distance_landed", "clinch_landed", "ground_landed")

# Bout order, result clocks and judges' totals verified against the UFC card and recaps.
EXPECTED = [
    ("roman-kopylov", "Decision - Unanimous", 5, "5:00", [49, 48, 48]),
    ("ian-machado-garry", "KO/TKO", 4, "3:48", []),
    ("luke-riley", "Decision - Unanimous", 3, "5:00", [29, 29, 29]),
    ("levan-chokheli", "Decision - Split", 3, "5:00", [28, 29, 30]),
    ("mairon-santos", "KO/TKO", 2, "0:44", []),
    ("magomed-tuchalov", "Decision - Split", 3, "5:00", [28, 29, 29]),
    ("uran-satybaldiev", "KO/TKO", 2, "4:03", []),
    ("abdul-hussein", "Decision - Unanimous", 3, "5:00", [29, 29, 29]),
    ("elves-brener", "KO/TKO", 2, "4:01", []),
    ("matthieu-letho-duclos", "Decision - Unanimous", 3, "5:00", [29, 29, 29]),
    ("jafel-filho", "Submission", 1, "3:23", []),
    ("pavel-andrusca", "Decision - Split", 3, "5:00", [28, 29, 29]),
    ("jun-yong-park", "Decision - Split", 3, "5:00", [28, 29, 29]),
    ("anvarbek-daniyalbekov", "Decision - Unanimous", 3, "5:00", [30, 30, 30]),
]
DEBUT_PROOFS = {key: UFC + "/athlete/" + key for key in ("ivan-gnizditskiy", "anvarbek-daniyalbekov")}


def captures(name):
    return json.loads((RAW / f"{name}.json").read_text())["response"]


def matchup(b):
    assert {f["corner"] for f in b["fighters"]} == {"red", "blue"}
    return sorted(b["fighters"], key=lambda f: f["corner"] != "red")


def pack_stats(sides, matched, totals, rounds):
    links = {side["fighterId"]: record["id"] for side,record in zip(sides, matched, strict=True)}
    by_id = {s["source_fighter_id"]:s for s in totals}
    return {
        "totals": [{"fighter_id": links[f["fighterId"]],
                    **{k: by_id[f["fighterId"]][k] for k in (*ROUND_FIELDS, *BREAKDOWN, "fight_duration_seconds")}}
                   for f in sides],
        "round_rows": [{"source_fighter_id": links[r["source_fighter_id"]], "round_number": r["round_number"],
                        **{k:r[k] for k in ROUND_FIELDS}} for r in rounds],
    }


def write(path, value):
    with path.open("x") as stream:
        json.dump(value,stream,indent=2,ensure_ascii=False)
        stream.write("\n")


def main():
    listings = {e["slug"]:e for e in rows_of(captures("events-page-1-limit-50"))}
    assert listings[SLUG]["status"] == "completed"
    assert listings["ufc-335"]["status"] == "scheduled"
    with sqlite3.connect(DB.as_uri() + "?mode=ro&immutable=1",uri=True) as db:
        fighters = Fighters(db,REG)
    riyadh = {"slug":SLUG,"name":"UFC Fight Night","headline":"Adesanya vs Kopylov","date":"2026-12-05",
              "kind":"recent","stats":"fight pages only","source_url":CARD,"recap_url":RECAP,
              "prelim_recap_url":PRELIMS,"scorecard_source":SCORECARDS,"venue":"The Venue, Riyadh, Saudi Arabia",
              "starts_at":"2026-12-05T15:00:00Z","reviewed_on":"2026-12-08",
              "source":"UFC results cross-checked against Cito bout, total and round data",
              "bouts":[],"pending_results":[]}
    bouts = sorted(rows_of(captures("events-"+SLUG+"-bouts")),key=lambda b:b["boutOrder"])
    review = []
    for b, expected in zip(bouts, EXPECTED, strict=True):
        assert (b["winnerFighterSlug"],b["method"],b["resultRound"],b["resultTime"]) == expected[:4]
        canonical, totals, rounds = normalize_completed_bout(b,listings[SLUG],b["boutStats"],b["roundStats"])
        sides = matchup(b)
        names = [s["fighterName"] for s in sides]
        matched = [fighters.match(s) for s in sides]
        winner = [s["fighterSlug"] for s in sides].index(b["winnerFighterSlug"])
        assert canonical["winner_name"] == names[winner]
        for side, match in zip(sides,matched,strict=True):
            if match and side["fighterId"] not in fighters.cito:
                assert side["fighterSlug"] in DEBUT_PROOFS and match["name"]==side["fighterName"]
        row = {"group":b["cardSection"],"division":b["weightClass"],"scheduled_rounds":b["scheduledRounds"],
               "winner_name":names[winner],"method":b["method"],"round":b["resultRound"],
               "time":b["resultTime"],"source_bout_id":str(b["id"])}
        if b.get("scorecards"):
            scorecards,judges = [],[]
            for sheet in b["scorecards"]:
                scores = {s["fighterSlug"]:s["score"] for s in sheet["scores"]}
                scorecards.append([scores[s["fighterSlug"]] for s in sides])
                judges.append(sheet["judge"])
            assert sorted(s[winner] for s in scorecards)==sorted(expected[4]), names
            assert sum(s[winner]>s[1-winner] for s in scorecards)==(2 if b["method"].endswith("Split") else 3)
            row.update(scorecards=[f"{a}-{z}" for a,z in scorecards], judges=judges,scorecard_source=SCORECARDS)
        else:
            assert not expected[4]
        if all(matched):
            row.update(fighters=[{k: m[k] for k in ("id","name","source_fighter_id")} for m in matched],
                       winner_id=matched[winner]["id"],stat_lines=pack_stats(sides,matched,totals,rounds))
            riyadh["bouts"].append(row)
        else:
            row.update(fighters=[{"name":n,"provider_fighter_id":s["fighterId"]} for n,s in zip(names,sides)])
            riyadh["pending_results"].append(row)
        review.append({"pair":names,"winner":names[winner],"method":b["method"],"decision_cards":row.get("scorecards"),
                       "linked":all(matched),"reconciled_rounds":len(rounds)//2})
    riyadh["bouts"].reverse()
    for i,b in enumerate(riyadh["bouts"],1):
        b.update(order=i,id=f"ufc:{SLUG}:{i}")
    assert len(riyadh["bouts"])==12 and len(riyadh["pending_results"])==2
    write(ROOT/"data/mappings/ufc_fight_night_december_05_2026_official_results.json",
          {"schema_version":1,"events":[riyadh]})
    schedule = {"slug":"ufc-335","name":"UFC 335","headline":"Oliveira vs Lopes","date":"2026-12-12",
                "venue":"T-Mobile Arena, Las Vegas","starts_at":"2026-12-12T22:00:00Z","source_url":UFC+"/event/ufc-335",
                "schedule_source":SCHEDULE,"schedule_reviewed_on":"2026-12-08","bouts":[]}
    order = ["Charles Oliveira", "Alex Pereira", "Brandon Moreno", "King Green", "Damian Pinas",
             "Kyler Phillips", "Chase Hooper", "Chris Gutierrez", "Quentin Pasley", "Jacqueline Cavalcanti",
             "Malcolm Wellmaker", "Angela Hill", "Roque Conceicao"]
    for b, first in zip(sorted(rows_of(captures("events-ufc-335-bouts")),key=lambda b:b["boutOrder"]),order,strict=True):
        sides = matchup(b)
        assert not b["isCancelled"] and sides[0]["fighterName"]==first
        names = [(fighters.match(s) or {"name":s["fighterName"]})["name"] for s in sides]
        schedule["bouts"].append({"group":b["cardSection"],"fighters":names,
                                  "division":"Catchweight" if b["weightClass"]=="Catch Weight" else b["weightClass"],
                                  "rounds":b["scheduledRounds"],"title":first=="Charles Oliveira"})
    assert [b["rounds"] for b in schedule["bouts"][:3]] == [5,5,3]
    notes_path = STAGE/"src/upset/web/research_events.json"
    notes = json.loads(notes_path.read_text())
    notes.setdefault("previous_schedules",[]).append(notes["scheduled"])
    notes["scheduled"] = schedule
    notes_path.write_text(json.dumps(notes,indent=1,ensure_ascii=False)+"\n")
    write(Path(__file__).with_name("review.json"),{"results":review,"schedule":schedule,"identity_sources":DEBUT_PROOFS,
        "notes":["Daniyalbekov's third 30-26 is in UFC's prelim recap, while the scorecards article headline lists three 30-27.",
                 "The UFC weigh-in and event identify Rodrigues vs Duclos as middleweight.",
                 "No December 5 pre-fight lock was found. The November 25 research snapshot is preserved."],
        "riyadh": {"result_links": [CARD,RECAP,PRELIMS,SCORECARDS], "paired_stat_rows":sum(x["reconciled_rounds"]*2 for x in review)}})

if __name__=="__main__":
    main()
