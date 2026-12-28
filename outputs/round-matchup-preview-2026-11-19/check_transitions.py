"""Score round-two transitions conditional on round-one control and completing round two."""

import json
from collections import defaultdict

from upset.ratings.age_sensitivity import REFERENCE
from upset.ratings.build_round_matchup import gather
from upset.ratings.resume_research import ROOT
from upset.ratings.round_matchup import CONTROL_A, CONTROL_B, RANGE, RoundMatchup


def evaluate():
    folder = ROOT / "round_matchup_2026_11_19_v1"
    manifest = json.loads((folder / "manifest.json").read_text())
    model = RoundMatchup.load(folder, manifest["database_sha256"], REFERENCE)
    cases = defaultdict(list)
    games, _ = gather()
    for game in games:
        if (
            not game["fmt"]
            or game["day"] < model.parameters["evaluation_from"]
            or game["p"] is None
            or len(game["seq"]) < 2
        ):
            continue
        first, second = [s for s, _ in game["seq"][:2]]
        if first not in (CONTROL_A, CONTROL_B) or second >= 4:
            continue
        a, b = [model.profile(uid, game["day"]) for uid in game["ids"]]
        if not a.bouts or not b.bouts:
            continue
        fmt = game["fmt"]
        pred = model.transition(a, b, fmt, 2, first, game["p"])
        league = model.population(fmt, 2, first)
        for key, target in (("repeat", first), ("range", RANGE)):
            cases[fmt, key].append(
                (
                    int(second == target),
                    pred[target] / sum(pred[:4]),
                    league[target] / sum(league[:4]),
                )
            )
    report = {}
    for (fmt, key), rows in cases.items():
        n = len(rows)
        obs, est, league = [sum(col) / n for col in zip(*rows)]
        report[f"{fmt}_rounds_{key}"] = {
            "bouts": n,
            "observed": obs,
            "predicted": est,
            "league": league,
            "brier_model": sum((p - y) ** 2 for y, p, _ in rows) / n,
            "brier_league": sum((q - y) ** 2 for y, _, q in rows) / n,
        }
    return report


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2, sort_keys=True))
