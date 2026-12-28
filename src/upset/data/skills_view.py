"""Skill profiles for the site: where a fighter sits among active UFC fighters on eight skills,
with an uncertainty band, plus the fighters whose skill profile is most similar.

Source: the multi-skill model (src/upset/ratings/multiskill_research.py). Every skill is
opponent-adjusted and built only from recorded UFC fights. Descriptive, not a prediction.
"""

import json
import math
from pathlib import Path

from upset.data import profile_skill_rates as rates

# Each skill blends related measurements from the model (side, key, weight), so one narrow stat does not
# decide it: power counts knockdowns and KO/TKO wins, submissions count attempts and submission wins.
SKILLS = [([("offense", "str", 1)], "Striking volume", "Strikes landed at range, adjusted for opponents' defense"),
          ([("defense", "str", 1)], "Striking defense", "How few strikes opponents land at range"),
          ([("offense", "kd", .5), ("offense", "ko", .5)], "Knockout power", "Knockdowns scored and KO/TKO wins, adjusted for opponents' durability"),
          ([("defense", "ko", .5), ("defense", "kd", .5)], "Durability", "How hard this fighter is to drop or stop"),
          ([("offense", "td", 1)], "Takedowns", "Takedowns landed, adjusted for opponents' takedown defense"),
          ([("defense", "td", 1)], "Takedown defense", "How few takedowns opponents complete"),
          ([("offense", "ctrl", 1)], "Control", "Time spent in control on the ground or against the fence"),
          ([("offense", "sub", .5), ("offense", "subwin", .5)], "Submission threat", "Submission attempts and submission wins, adjusted for opponents")]
# "Fights most like" compares what fighters do more than how good they are: offense counts most.
STYLE = [(1.0, [("offense", "str", 1)]), (.7, [("offense", "clinch", 1)]), (1.0, [("offense", "gnd", 1)]),
         (1.0, [("offense", "kd", .5), ("offense", "ko", .5)]), (1.2, [("offense", "td", 1)]), (1.2, [("offense", "ctrl", 1)]),
         (1.0, [("offense", "sub", .5), ("offense", "subwin", .5)]), (.6, [("defense", "str", 1)]), (.6, [("defense", "td", 1)]),
         (.5, [("defense", "ko", .5), ("defense", "kd", .5)])]
DIVISION_STEP = 0.6         # distance added per weight class apart; two or more classes apart come last
MIN_FIGHTS = 3
SIMILAR_MIN_FIGHTS = 5      # only suggest fighters whose own profile is well measured
DIVISIONS = ["strawweight", "flyweight", "bantamweight", "featherweight", "lightweight", "welterweight",
             "middleweight", "light heavyweight", "heavyweight"]


def division_index(label):
    text = (label or "").lower()
    if "light heavyweight" in text:
        return DIVISIONS.index("light heavyweight")
    return next((i for i, name in enumerate(DIVISIONS) if name in text), None)


class SkillProfiles:
    def __init__(self, path, women=frozenset(), divisions=None, db=None, finishes=None, recent_rows=()):
        self.women = women
        self.divisions = divisions or {}
        data = json.loads(Path(path).read_text())
        self.fighters = {uid: f for uid, f in data.items() if f["fights"] >= MIN_FIGHTS}
        self.scale = {}
        for side in ("offense", "defense"):
            for key in next(iter(self.fighters.values()))[side]:
                values = [f[side][key][0] for f in self.fighters.values()]
                mean = sum(values) / len(values)
                self.scale[(side, key)] = (mean, math.sqrt(sum((v - mean) ** 2 for v in values) / len(values)) or 1.0)
        models = {}
        power, evidence = {}, {}
        self.grade_version = 2
        if db is not None:
            rows = rates.observations(db, finishes) + list(recent_rows)
            models = {key: rates.fit(rows, key) for key in rates.FIELDS}
            if finishes:
                fit = rates.fit(rows, "strike_finishes", rates.FINISH_SETTINGS)
                if fit is not None and models["knockdowns"] is not None:
                    power, evidence = rates.power_profiles(rows, models["knockdowns"], fit, self.fighters)
                    self.grade_version = 3
        self.skills = {uid: [] for uid in self.fighters}
        adjusted = {
            1: ("striking", "defense", "Significant strikes avoided per opponent attempt, adjusted for opponent accuracy and weight class"),
            2: ("knockdowns", "offense", "Knockdowns per significant strike landed, adjusted for opponent durability and weight class"),
            3: ("knockdowns", "defense", "Resistance to knockdowns per significant strike absorbed, adjusted for opponent power and weight class"),
            5: ("takedowns", "defense", "Takedowns stopped per opponent attempt, adjusted for opponent wrestling and weight class"),
        }
        for i, (parts, label, about) in enumerate(SKILLS):
            counts = [None] * len(self.fighters)
            if i == 2 and power:
                about = ("How often a fighter wins by strikes, with knockdowns per significant strike landed "
                         "as a second signal. Both account for opponents and weight class")
                means, deviations, counts = zip(*(power[uid] for uid in self.fighters))
            elif i in adjusted and models.get(adjusted[i][0]) is not None:
                key, role, about = adjusted[i]
                model = models[key]
                effects = getattr(model, role)
                means, deviations, counts = zip(*(effects.get(uid, (0., model.prior_sd, 0))
                                                  for uid in self.fighters))
            else:
                means = [self._blend(f, parts) for f in self.fighters.values()]
                deviations = [self._blend(f, parts, 1) - mean for f, mean in zip(self.fighters.values(), means)]
            for uid, (point, low, high), count in zip(self.fighters, rates.ranked(means, deviations), counts):
                self.skills[uid].append({"label": label, "about": about, "percentile": int(point),
                                         "low": int(low), "high": int(high), "opportunities": count})
                if i == 2 and power:
                    self.skills[uid][-1]["evidence"] = evidence[uid]
        self.shape = {uid: [k["percentile"] for k in skills] for uid, skills in self.skills.items()}
        self.style = {uid: [w * self._blend(f, parts) for w, parts in STYLE] for uid, f in self.fighters.items()}

    def _z(self, f, side, key, shift=0.0):
        mean, spread = self.scale[(side, key)]
        return (f[side][key][0] + shift * f[side][key][1] - mean) / spread

    def _blend(self, f, parts, shift=0.0):
        """Weighted mix of standardized measurements (each in league standard deviations)."""
        return sum(weight * self._z(f, side, key, shift) for side, key, weight in parts)

    def _similar(self, uid, f):
        mine_div = division_index(self.divisions.get(uid))
        scored = []
        for other, g in self.fighters.items():
            if other == uid or g["fights"] < SIMILAR_MIN_FIGHTS or (other in self.women) != (uid in self.women):
                continue
            their_div = division_index(self.divisions.get(other))
            apart = abs(mine_div - their_div) if mine_div is not None and their_div is not None else 9
            shape = math.dist(self.shape[uid], self.shape[other]) / 2.83          # 0 = same skill scores, 100 = opposite
            style = math.dist(self.style[uid], self.style[other])                # in league standard deviations
            scored.append((apart > 1, style + shape / 12 + DIVISION_STEP * min(apart, 1), shape, other))
        scored.sort()
        scored = sorted(scored[:3], key=lambda row: row[2])      # show the closest skill match first
        return [{"id": other, "name": self.fighters[other]["name"],
                 "division": (self.divisions.get(other) or "").replace("Women's ", "") or None,
                 "match": max(0, round(100 - shape))}
                for _, _, shape, other in scored[:3]]

    def profile(self, uid):
        f = self.fighters.get(uid)
        if f is None:
            return {"status": "unavailable",
                    "message": f"Skill profiles cover fighters with {MIN_FIGHTS}+ UFC fights who fought in the last two years."}
        return {"status": "available", "fights": f["fights"], "compared_with": len(self.fighters), "skills": self.skills[uid], "grade_version": self.grade_version,
                "similar": self._similar(uid, f),
                "label": "Opponent-adjusted skills from recorded UFC fights, ranked among active fighters. "
                         "Ranks account for uncertainty in both fighters. Ranges are approximate."}
