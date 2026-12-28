"""An official debut result can be visible before its source identities are admitted."""

import copy
import sqlite3

import pytest

from upset.data.historical_results import official_indexes


def source():
    return {"schema_version": 1, "events": [{
        "slug": "ufc-test", "date": "2026-11-21", "kind": "recent",
        "name": "UFC Fight Night", "headline": "Test",
        "source_url": "https://www.ufc.com/event/ufc-test", "bouts": [],
        "pending_results": [{"fighters": [{"name": "New Winner"}, {"name": "New Opponent"}],
                             "winner_name": "New Winner", "method": "KO/TKO", "round": 1, "time": "3:50"}],
    }]}


def index(payload):
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE fights (event_date TEXT)")
        db.execute("INSERT INTO fights VALUES ('2026-11-07')")
        db.execute("CREATE TABLE fighters (id TEXT, name TEXT, profile TEXT)")
        return official_indexes(db, payload)


def test_pending_result_is_visible_without_entering_histories():
    payload = source()
    original = copy.deepcopy(payload)
    result = index(payload)
    event = result["events"]["ufc-test"]
    assert event["reviewed_bouts"] == 0 and event["pending_bouts"] == 1
    assert event["bouts"][0]["winner_name"] == "New Winner"
    assert event["bouts"][0]["identity_pending"]
    assert all(side["id"] is None for side in event["bouts"][0]["fighters"])
    assert result["bouts"] == {} and result["by_fighter"] == {}
    assert payload == original


@pytest.mark.parametrize("problem", ["linked", "winner", "clock"])
def test_pending_results_cannot_bypass_identity_review(problem):
    payload = source()
    bout = payload["events"][0]["pending_results"][0]
    if problem == "linked":
        bout["fighters"][0]["id"] = "unreviewed-id"
    elif problem == "winner":
        bout["winner_name"] = "Someone Else"
    else:
        bout["time"] = "3:99"
    with pytest.raises(ValueError, match="Pending results"):
        index(payload)
