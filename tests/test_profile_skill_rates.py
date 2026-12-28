import pytest

from upset.data.profile_skill_rates import fit, ranked


def test_defense_distinguishes_avoidance_from_exposure():
    # Same attacker, same 50% landing rate, very different volumes, plus a defender who makes 75% miss.
    rows = []
    for _ in range(20):
        for defender, hits, attempts in [
            ("high", 100, 200),
            ("low", 10, 20),
            ("avoids", 10, 40),
            ("untested", 0, 0),
        ]:
            rows.append(
                (
                    "2020-01-01",
                    "opponent",
                    defender,
                    "Flyweight",
                    {"sig_strikes_landed": hits, "sig_strikes_attempted": attempts},
                )
            )
    model = fit(rows, "striking")
    assert (
        model.defense["avoids"][0]
        > max(model.defense[d][0] for d in ["high", "low"]) + 0.2
    )
    assert abs(model.defense["high"][0] - model.defense["low"][0]) < 0.1
    assert "untested" not in model.defense


def test_knockdowns_use_lands_and_uncertain_ranks_move_inward():
    def sample(name, knockdowns, lands, ko_wins):
        return (
            "2020-01-01",
            name,
            "opponent",
            "Flyweight",
            {"knockdowns": knockdowns, "sig_strikes_landed": lands, "ko_wins": ko_wins},
        )

    rows = [sample("power", 2, 50, 0), sample("volume", 2, 200, 7)] * 10
    model = fit(rows, "knockdowns")
    assert model.offense["power"][0] > model.offense["volume"][0]
    assert model.offense["volume"][2] == 2000
    ranks = ranked([-1, 0, 1], [0.1, 0.1, 0.1])
    assert ranks[2][0] > ranked([-1, 0, 1], [0.1, 0.1, 4.0])[2][0] > 50
    assert ranked([0, 0], [1, 1])[0][0] == 50
    assert ranks[0][0] + ranks[2][0] == pytest.approx(100)
