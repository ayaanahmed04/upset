from upset.data import insights as I


def test_majority_of_rounds():
    more, tie = I.majority([0.5, 0.5, 0.5])
    assert abs(more - 0.5) < 1e-12 and tie == 0
    more, tie = I.majority([1.0, 1.0, 0.0])
    assert more == 1.0
    more, tie = I.majority([0.9, 0.1])
    assert abs(tie - (0.81 + 0.01)) < 1e-12 and abs(more - 0.09) < 1e-12


def test_division_groups():
    assert I.division_group("UFC Light Heavyweight Title Bout") == "Light Heavyweight"
    assert I.division_group("Heavyweight Bout") == "Heavyweight"
    assert I.division_group("Women's Strawweight Bout") == "Women"
    assert I.division_group("Catch Weight Bout") is None


def test_age_curves_count_both_fighters():
    from datetime import date
    births = {"a": date(1990, 1, 1), "b": date(2000, 1, 1)}
    fights = [{"day": "2020-06-01", "ids": ["a", "b"], "winner": 0, "weight_class": "Lightweight Bout", "method": "KO/TKO"}]
    out = I.age_curves(births, fights)
    lw = next(d for d in out["divisions"] if d["name"] == "Lightweight")
    assert sum(lw["fights"]) == 2 and lw["older_win_rate"][-1] == 1.0
