import json
import sqlite3
from contextlib import closing

import pytest

from upset.ratings.forecast_adjust import ForecastAdjustment
from upset.ratings.resume_research import DB, RATING, ROOT, aligned_price, json_lines, wrestling_pairs


def test_no_fight_day_or_future_history():
    model = ForecastAdjustment.__new__(ForecastAdjustment)
    model.histories = {"a": [["2020-03-01", {"prior_market": .4}], ["2020-04-01", {"prior_market": -.1}]]}
    assert model.history_before("a", "2020-03-01") == {}
    assert model.history_before("unknown", "2020-05-01") == {}
    assert model.history_before("a", "2020-04-01") == {"prior_market": .4}


def test_workload_uses_the_wrestlers_own_attempts_and_only_complete_pairs():
    wrestler = {"takedowns_attempted": 4, "takedowns_landed": 2, "sig_strikes_attempted": 25}
    other = {"takedowns_attempted": 0, "control_seconds": 12, "sig_strikes_attempted": 42}
    later = {"sig_strikes_attempted": 17, "control_seconds": 120}
    lines = [{"minutes": 5, "rows": [wrestler, other]}, {"minutes": 5, "rows": [later, other]},
             {"minutes": 1, "rows": [other, later]}]
    assert wrestling_pairs(lines, 0) == {"pairs": 1, "before": 25, "after": 17}
    assert not wrestling_pairs(lines, 1)


def test_price_requires_both_identities_and_date():
    entry = {"fighter_ids": ["b", "a"], "date": "2020-04-01", "probability_a": .8}
    assert aligned_price(entry, ["a", "b"], entry["date"]) == pytest.approx(.2)
    assert aligned_price(entry, ["a", "b"], "2020-03-25") is None
    assert aligned_price(entry, ["a", "c"], entry["date"]) is None


@pytest.mark.skipif(not (ROOT / "forecast_adjustment_2026_11_19_v1").exists(), reason="local build required")
def test_replay_matches_served_probability_in_both_corner_orders():
    adj = ForecastAdjustment(ROOT / "forecast_adjustment_2026_11_19_v1", DB, RATING)
    with closing(sqlite3.connect(DB)) as db:
        divisions = {fid: json.loads(payload).get("weight_class") for fid, payload in db.execute("SELECT id,payload FROM fights")}
    for r in json_lines(RATING / "forecasts.jsonl"):
        a, b = r["fighter_ids"]
        day, fid = r["event_date"], r["fight_id"]
        p, _ = adj.explain(r["forecast"], a, b, day, divisions[fid])
        reverse, _ = adj.explain(1-r["forecast"], b, a, day, divisions[fid])
        assert p == pytest.approx(adj.adjusted[fid], abs=1e-5), fid
        assert p + reverse == pytest.approx(1, abs=1e-9)
