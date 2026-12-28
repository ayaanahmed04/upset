import json
import sqlite3
from datetime import date

from upset.data import profile_skill_rates as rates
from upset.data.power_finishes import matched_detail


def test_finish_requires_matching_fighters_winner_and_clock():
    day = date(2025, 6, 14)
    result = {"winner_name": "Red", "result_round": 2, "result_time": "2:10"}
    raw = {
        "method": "KO/TKO",
        "resultRound": 2,
        "resultTime": "2:10",
        "methodDetails": "Elbows",
        "winnerFighterSlug": "r",
        "fighters": [
            {"fighterName": "Blue", "fighterSlug": "b"},
            {"fighterName": "Red", "fighterSlug": "r"},
        ],
    }

    def check(record, days=(day,)):
        return matched_detail(day, {"red", "blue"}, result, days, record)

    assert check(raw) == "elbows"
    for change in (
        {"resultTime": "2:11"},
        {"winnerFighterSlug": "b"},
        {"fighters": raw["fighters"][:1]},
        {"method": "DQ"},
        {"methodDetails": None},
        {"isCancelled": True},
    ):
        assert check(raw | change) is None
    assert check(raw, [date(2025, 6, 10)]) is None


def test_finish_without_knockdown_unclassified_ko_and_overturned_result():
    db = sqlite3.connect(":memory:")
    db.execute("create table fights(id,event_date,fighter_1,fighter_2,payload)")
    db.execute("create table stats(fight_id,fighter_id,payload)")

    def bout(fid, a, method, reviewed=None):
        payload = {
            "result_method": method,
            "weight_class": "Lightweight Bout",
            "reviewed_result": reviewed,
        }
        db.execute(
            "insert into fights values(?,?,?,?,?)",
            (fid, "2022-01-01", a, "opponent", json.dumps(payload)),
        )
        for uid in (a, "opponent"):
            stats = {
                "fight_duration_seconds": 260,
                "knockdowns": 0,
                "sig_strikes_landed": 40,
            }
            db.execute("insert into stats values(?,?,?)", (fid, uid, json.dumps(stats)))

    bout("win", "finisher", "KO/TKO")
    bout("dec", "control", "Decision - Split")
    bout("injury", "control", "KO/TKO")
    bout("amended", "control", "KO/TKO", {"result_method": "No Contest"})
    labels = {"win": {"winner": "finisher"}, "amended": {"winner": "control"}}
    rows = rates.observations(db, labels)
    kd = rates.fit(rows, "knockdowns")
    finish = rates.fit(rows, "strike_finishes", rates.FINISH_SETTINGS)
    effects, counts = rates.power_profiles(
        rows, kd, finish, ["finisher", "control", "opponent"]
    )
    assert counts["finisher"] == {
        "finishes": 1,
        "classified": 1,
        "excluded": 0,
        "knockdowns": 0,
        "landed": 40,
        "bouts_used": 1,
    }
    assert counts["control"]["classified"] == 1 and counts["control"]["excluded"] == 2
    assert counts["opponent"]["classified"] == 2 and counts["opponent"]["finishes"] == 0
    assert effects["finisher"][0] > effects["control"][0]
    assert all("strike_finish" not in side for *_, side in rates.observations(db))
    db.close()
