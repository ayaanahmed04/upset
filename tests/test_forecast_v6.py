import json
import math
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from upset.predictions import published_picks as P
from upset.ratings import build_forecast_v6 as B
from upset.ratings import forecast_v6 as V

STATE = json.loads(Path("data/published/current.json").read_text()) if Path("data/published/current.json").exists() else {}
RELEASE = Path(STATE.get("forecast_v6", "missing"))
DATABASE = B.DEFAULTS["database"]
PROFILES = {u: {"born": born, "height": 70., "reach": 71., "stance": "Orthodox"}
            for u, born in (("a", "1990-01-01"), ("b", "1985-06-01"), ("c", "1998-03-01"), ("d", None))}
LINES = {k: 5 for k, _ in V.RATE.values()}


def fight(day, a, b, y, market=.6, **more):
    return {"id": f"{day}{a}{b}", "day": day, "ids": [a, b], "division": "Lightweight", "market": market, "y": y,
            "kind": "decision", "method": "decision", "stats": [{**LINES, "sig_strikes_landed": 40}, LINES],
            "seconds": 900, "v51": .55, "reviewed": True, **more}


def history():
    return [fight("2018-01-06", "a", "b", 1), fight("2018-06-02", "c", "d", 0, market=None),
            fight("2019-02-09", "b", "c", 0, kind="finish", method="ko"), fight("2019-09-07", "a", "d", 1, market=.8)]


def run(fights):
    return B.replay([dict(f) for f in fights], PROFILES, {"a": ["2012-05-05"]}, {"a": (["2018-01-06"], [[.4, .1, -.2]])})


def test_later_fights_and_a_fights_own_outcome_never_reach_its_inputs():
    full = run(history())[1]
    assert np.array_equal(run(history()[:3])[1], full[:3])
    changed = history()
    changed[2].update(market=.05, y=1, kind="other", stats=None)
    _, x, _, _ = run(changed)
    assert np.array_equal(x[:3], full[:3]) and not np.array_equal(x[3], full[3])


def test_fights_on_one_date_do_not_inform_each_other():
    same_day = [*history(), fight("2020-01-04", "a", "c", 1), fight("2020-01-04", "a", "b", 0)]
    _, x, _, _ = run(same_day)
    assert np.allclose(x[5], run([*history(), same_day[5]])[1][4], atol=0)


def test_a_result_moves_a_linked_fighter_who_did_not_fight():
    engine = run(history()[:1])[0]
    before = engine.joint.mu[engine.joint.index["b"]]
    engine = run([history()[0], fight("2018-03-03", "a", "c", 1, market=.9)] )[0]
    assert engine.joint.mu[engine.joint.index["b"]] > before      # a got stronger, so losing to a looks better


def test_swapping_corners_reverses_every_input_and_the_forecast():
    engine = run(history())[0]
    x, context = engine.features(("a", "c"), "2020-05-05", "Lightweight", .6, (None, [.1, .2, .3]))
    y, other = engine.features(("c", "a"), "2020-05-05", "Lightweight", .4, ([.1, .2, .3], None))
    assert np.allclose(x, -y) and np.allclose(context, other)
    rng = np.random.default_rng(0)
    rows, extra = rng.normal(size=(300, len(V.COLUMNS))), rng.normal(size=(300, len(V.CONTEXT)))
    won = (rows[:, 0] + rng.normal(size=300) > 0).astype(float)
    market = np.where(rng.random(300) < .8, 1 / (1 + np.exp(-rows[:, 0])), np.nan)
    model = json.loads(json.dumps({"linear": V.fit_linear(rows, won, market), "trees": V.fit_trees(rows, extra, won, market)}))
    assert np.allclose(V.score_rows(model, rows, extra), -V.score_rows(model, -rows, extra))
    assert np.corrcoef(V.score_rows(model, rows, extra), rows[:, 0])[0, 1] > .8


def test_saved_state_gives_the_same_inputs(tmp_path):
    engine = run(history())[0]
    V.save_state(tmp_path, engine, {"a": [.4, .1, -.2]})
    loaded, skills = V.load_state(tmp_path)
    for pair in (("a", "c"), ("b", "d")):
        args = pair, "2020-05-05", "Welterweight", .6, [skills.get(u) for u in pair]
        for old, new in zip(engine.features(*args), loaded.features(*args)):
            assert np.allclose(old, new, atol=1e-6)


def test_blend_moves_between_the_two_forecasts():
    assert V.blend(.5, .7, [1, 0]) == pytest.approx(.7)
    assert .5 < V.blend(.5, .7, [.8, .4]) < .7
    assert V.fair_pair(["-150", "+130"]) == pytest.approx(.6 / (.6 + 100 / 230))


@pytest.mark.skipif(not (RELEASE / "manifest.json").exists(), reason="local build required")
def test_release_serves_a_consistent_forecast():
    served = V.ForecastV6(RELEASE, DATABASE, STATE["rating_snapshot"])
    ids = list(served.engine.joint.index)[-12:]
    for a, b in zip(ids[::2], ids[1::2]):
        p, factors = served.predict(a, b, "2027-01-16", .57, "Lightweight")
        q, _ = served.predict(b, a, "2027-01-16", .43, "Lightweight")
        assert p + q == pytest.approx(1, abs=1e-9)
        assert .5 + sum(s["effect"] for s in factors["steps"]) == pytest.approx(p, abs=3e-4)
    with pytest.raises(ValueError):
        served.predict(ids[0], ids[1], served.latest, .5)
    assert served.model_for("2027-01-16")["trained_through"] < "2027-01-01"
    test = served.manifest["metrics"]["test"]
    assert test["upset"]["bouts"] == 3177 and test["upset"]["log_loss"] < .637 - .004
    assert test["upset_priced"]["log_loss"] > test["market"]["log_loss"]      # the site must keep saying so


# ---------------------------------------------------------------- seasons and locks

NOW = datetime(2027, 1, 15, 12, tzinfo=timezone.utc)


def card(**more):
    forecast = {"status": "available", "probabilities": [.45, .55], "revision": "6.0", "blend": [.8, .4]}
    return {"slug": "ufc-900", "name": "UFC 900", "date": "2027-01-16", "starts_at": "2027-01-16T22:00:00+00:00",
            "status": "scheduled", "market_source": {"book": "Book", "published_at": "2027-01-14T18:00:00+00:00", "source_url": "https://x"},
            "bouts": [{"fighters": [{"id": "a", "name": "One"}, {"id": "b", "name": "Two"}], "forecast": forecast,
                       "market": {"american": ["-200", "+170"]}},
                      {"fighters": [{"id": "c", "name": "Three"}, {"id": "d", "name": "Four"}], "forecast": forecast}], **more}


@pytest.fixture
def root(tmp_path, monkeypatch):
    shutil.copy("data/published/seasons.json", tmp_path / "seasons.json")
    monkeypatch.setattr(P, "fetch_json", lambda url: {"latest_bout": "2026-12-12"} if url.endswith("/meta") else card())
    return tmp_path / "picks"


def test_lock_saves_both_forecasts_and_its_season(root):
    _, payload, _ = P.freeze("http://x", "ufc-900", root, now=NOW)
    first, second = payload["picks"]
    assert payload["season"] == 2 and first["pick"] == "b" and first["with_market"]["pick"] == "a"
    assert first["with_market"]["probabilities"][0] == pytest.approx(V.blend(.45, first["market"]["probabilities"][0], [.8, .4]), abs=1e-4)
    assert "with_market" not in second                              # no saved price, no market forecast
    record = P.load_record(root)
    assert [(s["season"], s["cards"]) for s in record["seasons"]] == [(2, 1), (1, 0)]


@pytest.mark.parametrize("start,basis", [("2026-11-18T16:00:00+00:00", None), (None, None), ("2027-01-15T14:00:00+00:00", "main card")])
def test_lock_refuses_a_wrong_missing_or_passed_start(root, monkeypatch, start, basis):
    monkeypatch.setattr(P, "fetch_json", lambda url: {} if url.endswith("/meta") else card(starts_at=start, starts_at_basis=basis))
    with pytest.raises(SystemExit):
        P.freeze("http://x", "ufc-900", root, now=NOW)


def test_first_season_stays_whole():
    record = P.load_record()
    season = next(s for s in record["seasons"] if s["season"] == 1)
    # Every pick stays. The November 21 card was published after it started, so it shows beside the record, not in it.
    whole, counted = season["summary_with_late"], season["summary"]
    assert (whole["correct"], whole["graded"], season["cards"] + season["late_cards"]) == (14, 29, 3)
    assert (counted["correct"], counted["graded"], season["cards"], season["late_cards"]) == (10, 20, 2, 1)
    late = [e for e in record["events"] if e.get("published_after_start")]
    assert [e["event"]["date"] for e in late] == ["2026-11-21"] and late[0]["summary"]["graded"] == 9
    assert season["missed_cards"] and season["closed_reason"]


def test_line_move_needs_a_later_price_from_the_same_book():
    at = lambda hours, p, book="B": {"probabilities": [p, 1 - p], "book": book, "observed_at": (NOW + timedelta(hours=hours)).isoformat()}
    pick = {"probabilities": [.6, .4], "market": at(0, .5)}
    assert P.line_move(pick, at(5, .55))["toward_upset"] == .05
    assert P.line_move(pick, at(5, .45))["toward_upset"] == -.05
    assert P.line_move(pick, at(-5, .55)) is None and P.line_move(pick, at(5, .55, "C")) is None


def test_summary_scores_the_two_forecasts_apart():
    row = {"status": "graded", "correct": False, "log_loss": .8, "market": {"correct": True, "log_loss": .5},
           "with_market": {"correct": True, "log_loss": .6}, "line_move": {"toward_upset": .02}}
    out = P.summarize([({}, row), ({}, {"status": "void"})])
    assert (out["correct"], out["with_market_correct"], out["with_market_log_loss"], out["line_moves_toward_upset"]) == (0, 1, .6, 1)
    assert math.isclose(out["upset_log_loss_on_market_bouts"], .8)
