from itertools import product

import pytest

from upset.ratings.build_round_matchup import observed_round
from upset.ratings.round_matchup import (
    CONTROL_A,
    CONTROL_B,
    FINISH_A,
    MIXED,
    RANGE,
    RoundMatchup,
    Tendencies,
)


def test_fight_score_integrates_finishes_and_majority_of_surviving_rounds():
    model = RoundMatchup(
        {"league": {}, "score_weights": [0.7, 0, 0], "finish_weights": [1, 0]}
    )
    for n in (3, 5):
        p = 0.63
        forecast = model.forecast(Tendencies(), Tendencies(), p, n)
        # Uniform population prior: two finish categories out of six, and a constant
        # completed-round success rate. Enumerate the decision scorecards independently.
        survive = (2 / 3) ** n
        q = 1 / (1 + ((1 - p) / p) ** 0.7)
        decision_a = sum(
            q ** sum(bits) * (1 - q) ** (n - sum(bits))
            for bits in product((0, 1), repeat=n)
            if 2 * sum(bits) > n
        )
        assert forecast["decision"] == pytest.approx(survive)
        assert forecast["win_a"] == pytest.approx(
            (1 - survive) * p + survive * decision_a
        )
        assert [row["reach"] for row in forecast["rounds"]] == pytest.approx(
            [(2 / 3) ** i for i in range(n)]
        )


def test_cutoff_and_control_persistence_respect_corner_order():
    params = {
        "league": {},
        "score_weights": [0.7, 2, 0.2],
        "finish_weights": [0.8, 1],
        "evaluation_from": "2019",
        "data_through": "2026-01-01",
    }
    repeat = [(CONTROL_A, 0), (CONTROL_A, 0), (RANGE, 2.5)]
    response = [(CONTROL_B, 0), (RANGE, -1), (FINISH_A, 0)]
    history = {
        "a": [["2022-01-01", repeat], ["2026-01-01", response]],
        "b": [["2023-03-01", response]],
    }
    model = RoundMatchup(params, history)
    assert model.compare(("a", "b"), "2023-03-01", 0.65) is None
    a, b = [model.profile(u, "2026-01-01") for u in ("a", "b")]
    assert a.bouts == b.bouts == 1
    for n in (3, 5):
        f, r = model.forecast(a, b, 0.65, n), model.forecast(b, a, 0.35, n)
        assert f["win_a"] + r["win_a"] == pytest.approx(1)
        for left, right in zip(f["rounds"], r["rounds"]):
            assert left["score_or_finish_a"] + right[
                "score_or_finish_a"
            ] == pytest.approx(1)
            assert left["states_if_completed"]["control_a"] == pytest.approx(
                right["states_if_completed"]["control_b"]
            )
            assert left["score_a_at_range"] + right[
                "score_a_at_range"
            ] == pytest.approx(1)
            for lc, rc in zip(left["after_control"], reversed(right["after_control"])):
                assert lc["repeat"] == pytest.approx(rc["repeat"])
                assert lc["score_a_at_range"] + rc["score_a_at_range"] == pytest.approx(
                    1
                )
    assert (
        model.raw(a, b, 3, 2, CONTROL_A)[CONTROL_A]
        > model.raw(b, a, 3, 2, CONTROL_A)[CONTROL_A]
    )


def test_open_rounds_distinguish_distance_from_mixed_activity():
    def line(control, distance):
        return {
            "minutes": 5,
            "rows": [
                {
                    "control_seconds": c,
                    "distance_landed": 1,
                    "distance_attempted": d,
                    "sig_strikes_attempted": 10,
                }
                for c, d in zip(control, distance)
            ],
        }

    assert observed_round(line((70, 10), (6, 8)))[0] == CONTROL_A
    assert observed_round(line((15, 18), (6, 8)))[0] == RANGE
    assert observed_round(line((15, 18), (2, 5)))[0] == MIXED
    assert observed_round(line((None, 18), (2, 5))) is None
