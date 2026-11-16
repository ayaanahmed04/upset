from upset.ratings import interim_v5 as I

MANIFEST = {"model": {"v0": .4, "tau2": .03, "w_finish": 1., "w_close": .6},
            "forecast_model": {"v0": .2, "tau2": 0., "w_finish": 1., "w_close": .6},
            "scale": {"points_per_unit": 6.5, "center_strength": .28, "skill_center": .1, "center_score": 80,
                      "floor": 60, "cap": 99, "provisional_below": 5},
            "stars": {"levels": [{"stars": 5.0, "min_score": 92, "label": "Champion level"},
                                 {"stars": 3.0, "min_score": 78, "label": "Solid UFC level"}],
                      "bottom": {"stars": 2.0, "label": "Lower tier"}}}


def row(uid, strength, score, day="2026-06-01", bouts=6):
    return {"fighter_id": uid, "event_date": day, "strength": strength, "skills_term": .1, "variance": .1, "bouts": bouts,
            "score": score, "peak": score, "contributions": {"skills": 0.}, "division": "Heavyweight",
            "parts": [{"key": "results", "score": 80, "metrics": {"decisive_ufc_bouts": 5}}],
            "forecast": {"strength": strength, "variance": .1}}


def bout(winner, loser, method="Decision - Unanimous", day="2026-11-14"):
    return {"id": "ufc:x:1", "date": day, "method": method, "winner_id": winner,
            "fighters": [{"id": winner}, {"id": loser}]}


def test_winner_rises_loser_falls_and_winner_ends_level():
    rows = [row("fav", 1.0, 85), row("dog", .2, 80)]
    new = {r["fighter_id"]: r for r in I.carry_forward(rows, [bout("dog", "fav")], MANIFEST)}
    assert new["dog"]["strength"] > .2 and new["fav"]["strength"] < 1.0
    assert new["dog"]["score"] >= new["fav"]["score"]                     # pass rule
    assert new["dog"]["last_outcomes"] == ["win"] and new["dog"]["change"] == new["dog"]["score"] - 80
    assert new["dog"]["skills_term"] == .1                                 # skills wait for the stats


def test_draws_change_nothing_and_close_decisions_count_less():
    rows = [row("a", .5, 81), row("b", .5, 81)]
    draw = {**bout("a", "b"), "winner_id": None}
    assert I.carry_forward(rows, [draw], MANIFEST) == []
    split = {r["fighter_id"]: r for r in I.carry_forward(rows, [bout("a", "b", "Decision - Split")], MANIFEST)}
    clear = {r["fighter_id"]: r for r in I.carry_forward(rows, [bout("a", "b")], MANIFEST)}
    assert 0 < split["a"]["strength"] - .5 < clear["a"]["strength"] - .5
