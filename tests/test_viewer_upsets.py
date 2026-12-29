import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from upset.data.viewer_upsets import build_upset_index
from upset.data.viewer_upsets_market import add_market_upsets, reviewed_market_entries


def test_tracker_uses_pre_bout_grades_and_reviewed_decisions():
    class Snapshot:
        metadata = {"display_curve": {"reference_before": "2019-01-01"}, "latest_event": "2026-11-07"}

        def estimate(self, database, report):
            uid, day = report["id"], report["before"]
            assert report["window"] == 0
            return {"status": "available", "bouts": 4 if uid == "rookie" else 8,
                    "score": 80 if uid in ("lower", "equal") else 90,
                    "event_date": day if uid == "same-day" else "2025-01-01"}

    def fight(key, day, one, two, winner, *, amended=False):
        row = {"source": "fixture", "source_bout_id": key, "event_date": day,
               "fighter_1_name": one, "fighter_2_name": two, "upset_fighter_1_id": one,
               "upset_fighter_2_id": two, "winner_name": winner, "result_method": "KO/TKO"}
        if amended:
            row["reviewed_result"] = {"winner_name": None, "result_method": "No Contest"}
        return key, day, json.dumps(row)

    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE fights (id TEXT, event_date TEXT, payload TEXT)")
        db.executemany("INSERT INTO fights VALUES (?,?,?)", [
            fight("first", "2026-09-01", "lower", "higher", "lower"),
            fight("second", "2026-10-01", "higher", "lower", "lower"),
            fight("loss", "2026-11-01", "lower", "higher", "higher"),
            fight("tie", "2026-11-02", "lower", "equal", "lower"),
            fight("overturned", "2026-11-03", "lower", "higher", "lower", amended=True),
            fight("insufficient", "2026-11-04", "lower", "rookie", "lower"),
            fight("same-date", "2026-11-05", "lower", "same-day", "lower"),
        ])
        tracker = build_upset_index(db, None, Snapshot(), None)
    assert tracker["eligible_bouts"] == 4
    assert tracker["upset_count"] == 2
    assert [row["id"] for row in tracker["biggest"]] == ["second", "first"]
    assert tracker["biggest"][0]["gap"] == 10
    repeat, = tracker["repeat_winners"]
    assert (repeat["fighter"]["id"], repeat["wins"], repeat["opportunities"]) == ("lower", 2, 3)


def test_tracker_matches_source_prices_for_unlinked_results_without_guessing_identity():
    slug, day = "ufc-test", "2026-12-05"
    bout = {"source_bout_id": "123", "fighters": [{"id": None, "name": name}
            for name in ("Favorite", "Winner")], "date": day, "identity_pending": True,
            "winner_name": "Winner", "method": "KO/TKO", "round": 2, "time": "0:44"}
    history = {"events": {slug: {"slug": slug, "date": day, "bouts": [bout]}}}
    quote = {"source_bout_id": "123", "fighters": ["Winner", "Favorite"], "moneyline": [250, -310]}
    review = {"slug": slug, "date": day, "book": "Example", "source": "https://example.com/preview", "bouts": [quote]}
    index = {}
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE fights (id TEXT, payload TEXT)")
        add_market_upsets(index, db, SimpleNamespace(forecasts={}), {}, None, reviewed_market_entries(history, [review]))
    market = index["market"]
    row, = market["latest_upsets"]
    assert market["decided_bouts"] == market["upsets"] == 1
    assert row["market_chance"] == pytest.approx(.2742)
    assert row["winner"]["name"] == "Winner" and row["winner"]["id"] is None
    assert row["identity_pending"] and row["event_slug"] == slug and row["upset_chance"] is None
    assert market["repeat_winners"] == []
    quote["fighters"][1] = "A different fighter"
    with pytest.raises(ValueError, match="participants differ"):
        reviewed_market_entries(history, [review])


def test_published_odds_fill_gaps_without_changing_the_upset_rate():
    def fight(key, day, one, two, winner):
        return key, json.dumps({"source": "fixture", "source_bout_id": key, "event_date": day, "fighter_1_name": one, "fighter_2_name": two,
                                "upset_fighter_1_id": one, "upset_fighter_2_id": two, "winner_name": winner, "result_method": "KO/TKO"})

    line = {"fighter_ids": ["Champ", "Dog"], "probability_a": .8465, "american": ["-750", "+525"], "books": 1, "date": "2015-11-14", "basis": "archived line"}
    row = {"book": "Published closing odds", "source": "https://example.com"}
    review = {"fights": [
        {**row, "fight_id": "gap", "date": "2025-01-18", "winner": "Veteran", "loser": "Prospect", "moneyline": [750, -1200]},
        {**row, "fight_id": "off", "date": "2015-11-14", "winner": "Dog", "loser": "Champ", "moneyline": [830, -1400], "replaces": "one archived line (+525)"}]}
    index = {}
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE fights (id TEXT, payload TEXT)")
        db.executemany("INSERT INTO fights VALUES (?,?)", [fight("gap", "2025-01-18", "Prospect", "Veteran", "Veteran"), fight("off", "2015-11-14", "Champ", "Dog", "Dog")])
        snapshot, market = SimpleNamespace(forecasts={}), {"off": line}
        add_market_upsets(index, db, snapshot, market, lambda *_: None, published=review)
        listed = index["market"]
        assert [(u["id"], u["winner_line"], u["favorite_line"]) for u in listed["shocks"]] == [("off", "+830", "-1400"), ("gap", "+750", "-1200")]
        assert (listed["decided_bouts"], listed["upsets"], listed["listed"]) == (1, 1, 2)      # the gap was only looked up because it was an upset
        assert market["off"] is line and listed["shocks"][1]["market_source_url"] == "https://example.com"
        review["fights"][0]["winner"], review["fights"][0]["loser"] = "Prospect", "Veteran"
        with pytest.raises(ValueError, match="don't match"):
            add_market_upsets({}, db, snapshot, market, lambda *_: None, published=review)
