import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from upset.data import quick_update as Q

DATABASE = Path("data/processed/research_2026_11_10_reviewed_v3/upset.sqlite")
REGISTRY = Path("data/processed/cito_current_2026_11_10_reviewed_v3/fighter_registry.json")
CARD = Path("data/raw/cito_current/ufc-fight-night-august-29-2026")
needs_card = pytest.mark.skipif(not CARD.exists() or not DATABASE.exists(), reason="needs the saved card and the local database")


def saved(name):
    return json.loads((CARD / name).read_text())["response"]["data"]


def test_slugs_and_card_filter():
    assert Q.canonical_slug("cryptocom-ufc-331") == "ufc-331"
    assert Q.canonical_slug("ufc-fight-night-november-21-2026") == "ufc-fight-night-november-21-2026"
    assert Q.is_ufc_card({"title": "UFC Fight Night: Prochazka vs Stirling"})
    assert not Q.is_ufc_card({"title": "Dana White's Contender Series 2026: Week 3"})


@needs_card
def test_results_from_a_saved_card_match_the_database():
    event, bouts = saved("event.json"), saved("bouts.json")
    with closing(sqlite3.connect(DATABASE)) as db:
        fighters = Q.Fighters(db, REGISTRY)
        card, skipped = Q.results_from_card(event, bouts, fighters)
        stored = {}
        for fid, payload in db.execute("SELECT id,payload FROM fights WHERE event_date=?", (event["eventDate"],)):
            p = json.loads(payload)
            res = p.get("reviewed_result") or p
            stored[frozenset((p["upset_fighter_1_id"], p["upset_fighter_2_id"]))] = (res.get("winner_name"), res.get("result_round"))
    assert card["slug"] == "ufc-fight-night-august-29-2026" and card["kind"] == "recent"
    assert len(card["bouts"]) + len(skipped) == len([b for b in bouts if not b.get("isCancelled")])
    assert [b["order"] for b in card["bouts"]] == list(range(1, len(card["bouts"]) + 1))
    assert card["bouts"][-1]["fighters"][0]["name"] in ("Song Yadong", "Umar Nurmagomedov")   # main event last
    agree = 0
    for bout in card["bouts"]:
        key = frozenset(f["id"] for f in bout["fighters"])
        assert key in stored
        winner = next((f["name"] for f in bout["fighters"] if f["id"] == bout["winner_id"]), None)
        agree += (winner, bout["round"]) == stored[key]
    assert agree == len(card["bouts"])


@needs_card
def test_schedule_from_a_card_puts_the_main_event_first():
    event, bouts = saved("event.json"), saved("bouts.json")
    with closing(sqlite3.connect(DATABASE)) as db:
        schedule = Q.schedule_from_card(event, bouts, Q.Fighters(db, REGISTRY))
    assert schedule["bouts"][0]["rounds"] == 5 and set(schedule["bouts"][0]["fighters"]) == {"Song Yadong", "Umar Nurmagomedov"}
    assert all(len(b["fighters"]) == 2 for b in schedule["bouts"])


def test_client_saves_and_reuses_responses(tmp_path):
    calls = []

    class Response:
        status_code = 200

        def json(self):
            return {"data": [{"title": "UFC 999"}]}

    def get(url, headers, timeout):
        calls.append(url)
        return Response()
    client = Q.Client("secret-key", get, tmp_path, delay=0, sleep=lambda s: None)
    assert Q.rows_of(client.fetch("/events?page=1&limit=50")) == [{"title": "UFC 999"}]
    client.fetch("/events?page=1&limit=50")
    assert len(calls) == 1
    assert "secret-key" not in next(tmp_path.glob("*.json")).read_text()
