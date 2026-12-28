"""Research round forecast. Advance probability over the score and previous round state."""

import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from upset.ratings.build_forecast_adjustment import digest
from upset.ratings.v5_adjustments_research import logit, sigmoid

CONTROL_A, CONTROL_B, RANGE, MIXED, FINISH_A, FINISH_B = range(6)
START = 6
FLIP = [1, 0, 2, 3, 5, 4, 6]
VERSION = "round_matchup_v1"
STATES = ("control_a", "control_b", "range", "mixed", "finish_a", "finish_b")


def prior(league, length, n, previous):
    """Back off sparse transition cells to the same format and round."""
    common = np.array(league.get(f"0/{n}/*", [0] * 6), dtype=float) + 0.5
    pooled = (
        np.array(league.get(f"{length}/{n}/*", [0] * 6)) + 24 * common / common.sum()
    )
    local = np.array(league.get(f"{length}/{n}/{previous}", [0] * 6))
    counts = local + 24 * pooled / pooled.sum()
    return counts / counts.sum()


class Tendencies:
    def __init__(self):
        self.observed = defaultdict(lambda: np.zeros(6))
        self.expected = defaultdict(lambda: np.zeros(6))
        self.range_margins = defaultdict(list)
        self.after_control_margins = defaultdict(list)
        self.bouts = 0

    def add(self, sequence, model):
        self.bouts += 1
        previous = START
        for n, (state, margin) in enumerate(sequence, 1):
            phase = min(n, 4)
            for key in ((0, previous), (phase, previous)):
                self.observed[key][state] += 1
                self.expected[key] += model.population(0, n, previous)
            if state == RANGE:
                self.range_margins[phase].append(margin)
                self.after_control_margins[previous].append(margin)
            previous = state

    def multiplier(self, n, previous):
        # Compare observed transition counts with opportunities in prior rounds.
        # Pseudocounts keep a single unusual round from defining a fighter.
        phase = min(n, 4)
        general = (self.observed[0, previous] + 6) / (self.expected[0, previous] + 6)
        return (self.observed[phase, previous] + 6 * general) / (
            self.expected[phase, previous] + 6
        )

    def distance_margin(self, n, previous):
        values = self.range_margins[min(n, 4)]
        total = sum(sum(v) for v in self.range_margins.values())
        count = sum(map(len, self.range_margins.values()))
        career = total / (count + 4)
        phase = (sum(values) + 4 * career) / (len(values) + 4)
        recent_state = self.after_control_margins[previous]
        return (sum(recent_state) + 6 * phase) / (len(recent_state) + 6)


class RoundMatchup:
    def __init__(self, parameters, history=None):
        self.parameters = parameters
        self.history = history or {}
        self._population = {}

    def population(self, length, n, previous):
        key = (length, n, previous)
        if key not in self._population:
            self._population[key] = prior(self.parameters["league"], *key)
        return self._population[key]

    def profile(self, uid, before):
        t = Tendencies()
        for day, sequence in self.history.get(uid, []):
            if day >= before:
                break
            t.add(sequence, self)
        return t

    def raw(self, a, b, length, n, previous):
        league = self.population(length, n, previous)
        ratios = a.multiplier(n, previous) * b.multiplier(n, FLIP[previous])[FLIP[:6]]
        weighted = league * np.sqrt(ratios)
        return weighted / weighted.sum()

    @staticmethod
    def score_features(p, state, range_edge):
        return [
            logit(p),
            int(state == CONTROL_A) - int(state == CONTROL_B),
            range_edge if state == RANGE else 0.0,
        ]

    def transition(self, a, b, length, n, previous, p):
        chances = self.raw(a, b, length, n, previous)
        stopping = chances[FINISH_A] + chances[FINISH_B]
        share = sigmoid(
            np.dot(
                self.parameters["finish_weights"],
                [logit(p), logit(chances[FINISH_A] / stopping)],
            )
        )
        chances[FINISH_A], chances[FINISH_B] = stopping * share, stopping * (1 - share)
        return chances

    def forecast(self, a, b, p, length):
        if length not in (3, 5):
            raise ValueError("Expected three or five scheduled rounds.")
        path = {(START, 0): 1.0}
        wins_by_finish = 0.0
        rounds = []
        for n in range(1, length + 1):
            reach = sum(path.values())
            range_score_mass = 0.0
            points_a = 0.0
            next_path = defaultdict(float)
            mass = np.zeros(6)
            conditional = {
                prev: self.transition(a, b, length, n, prev, p)
                for prev in {s for s, _ in path}
            }
            scoring_by_previous = {}
            for prev in conditional:
                edge = a.distance_margin(n, prev) - b.distance_margin(n, FLIP[prev])
                scoring_by_previous[prev] = [
                    sigmoid(
                        np.dot(
                            self.parameters["score_weights"],
                            self.score_features(p, state, edge),
                        )
                    )
                    for state in range(4)
                ]
            for (prev, score), prob in path.items():
                scoring = scoring_by_previous[prev]
                distribution = conditional[prev]
                mass += prob * distribution
                for state, q in enumerate(scoring):
                    proceeding = prob * distribution[state]
                    points_a += proceeding * q
                    if state == RANGE:
                        range_score_mass += proceeding * q
                    next_path[state, score + 1] += proceeding * q
                    next_path[state, score] += proceeding * (1 - q)
            wins_by_finish += mass[FINISH_A]
            completed = sum(mass[:4])
            row = {
                "round": n,
                "reach": reach,
                "score_or_finish_a": (points_a + mass[FINISH_A]) / reach,
                "states_if_completed": dict(zip(STATES[:4], mass[:4] / completed)),
                "finish_if_reached": sum(mass[4:]) / reach,
                "score_a_at_range": range_score_mass / mass[RANGE],
                "after_control": [],
            }
            if n > 1:
                for s in (CONTROL_A, CONTROL_B):
                    dist = conditional[s]
                    row["after_control"].append(
                        {
                            "repeat": dist[s] / sum(dist[:4]),
                            "return_to_range": dist[RANGE] / sum(dist[:4]),
                            "score_a_at_range": scoring_by_previous[s][RANGE],
                        }
                    )
            rounds.append(row)
            path = next_path
        wins_by_decision = sum(
            prob for (_, score), prob in path.items() if score * 2 > length
        )
        return {
            "scheduled_rounds": length,
            "win_a": wins_by_finish + wins_by_decision,
            "decision": sum(path.values()),
            "rounds": rounds,
        }

    def compare(self, ids, before, p):
        if before < self.parameters["evaluation_from"]:
            return None
        a, b = [self.profile(uid, before) for uid in ids]
        if not a.bouts or not b.bouts:
            return None
        return {
            "history_bouts": [a.bouts, b.bouts],
            "data_through": self.parameters["data_through"],
            "formats": {str(n): self.forecast(a, b, p, n) for n in (3, 5)},
        }

    @classmethod
    def load(cls, folder, database_sha256, forecast_folder):
        folder = Path(folder)
        meta = json.loads((folder / "manifest.json").read_text())
        if (
            meta["version"] != VERSION
            or meta["database_sha256"] != database_sha256
            or digest(Path(forecast_folder) / "manifest.json")
            != meta["forecast_sha256"]
        ):
            raise ValueError("Round model belongs to another release.")
        for name in ("parameters.json", "history.json", "evaluation.json"):
            if digest(folder / name) != meta["outputs"][name]:
                raise ValueError("Round model hash differs: " + name)
        return cls(
            json.loads((folder / "parameters.json").read_text()),
            json.loads((folder / "history.json").read_text()),
        )
