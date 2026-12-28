from upset.ratings.age_sensitivity import RULES, pace_before, scenarios


def test_pace_uses_recent_available_rounds_and_never_the_current_bout():
    records = [
        ("2021-02-12", [30, 40]), ("2022-04-10", [30, 30]), ("2022-12-01", None),
        ("2023-01-01", [100, 0]),   # too old for the recent window
        ("2025-04-01", [30, 40]), ("2025-12-01", [40, 40]), ("2026-01-01", [95, 1]),
    ]
    view = pace_before(records, "2026-01-01")
    assert view == {"n": 2, "first": 7, "second": 8, "earlier_second": 7, "sustained": True, "personal": True}
    assert pace_before(records, "2025-12-01") == {"n": 1, "sustained": False, "personal": False}


def test_reversing_the_fighters_preserves_every_age_scenario():
    class Model:
        pivot = 32
        w = {"age_light": -.116, "age_heavy": -.05}

        def heavy(self, *args):
            return False

        def age(self, uid, day):
            return {"old": 41, "young": 27, "unknown": None}[uid]

    history = {"old": [("2024-11-01", [30, 40]), ("2025-05-01", [40, 40])]}
    def run(a, b, p):
        return scenarios(Model(), history, [a, b], "2026-01-01", "Welterweight", p)
    left, right = run("old", "young", .3), run("young", "old", .7)
    for key in (*RULES, "no_direct_age"):
        assert abs(left[key] + right[key] - 1) < 1e-10
    assert left["half"] == left["sustained_pace"] > left["base"]
    assert run("old", "unknown", .3)["sustained_pace"] == .3
