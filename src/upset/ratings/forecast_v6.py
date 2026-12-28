"""UPSET forecast 6.0: one strength rating per fighter learned from past results, margins and past odds.

Two forecasts come out of it:

* UPSET            never reads the betting price of the fight it predicts.
* UPSET + market   blends that forecast with the fight's current price, using weights fitted on earlier years.

How UPSET works:
  1. A joint filter keeps every fighter's strength and how all strengths move together. Each past fight updates it
     with that fight's odds, its result and how one-sided it was; opponents of opponents move too.
  2. That strength, the v5.1 rating forecast, skill ratings, fight stats, age, form and size go into the average of
     a ridge logistic regression and small boosted trees. Both are trained mostly on past market chances, which are
     a far less noisy target than single results.
  3. Every January 1 the second step is refitted on all earlier fights. A fight in year Y uses the year-Y model.

Settings were chosen on 2014-2018 and declared before 2019 onward was scored (outputs/model-ceiling-2026-12-23).
Every fight on a date is predicted before any fight on that date updates anything. `Engine.features` is the only
code that builds inputs, for the historical replay and for upcoming fights alike.
"""

import gzip
import hashlib
import json
import math
from bisect import bisect_left
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

VERSION = "upset_forecast_v6"
REVISION = "6.0"
FIRST_FORECAST_YEAR = 2014          # earlier fights keep their 5.3 value: there is too little history to train on
TRAIN_FROM = "2010"
JOINT_FROM = "2001"
LABEL = ("UPSET forecast · learns from past fights, margins and past odds · never reads this fight’s odds · "
         "walk-forward tested")
JOINT = json.loads("""{"V0": 0.39548241954270213, "tau2": 0.05882402318710898, "sm2": 0.26278819720476204,
"qf": 0.0037027186277800426, "kf": 0.5274667301419977, "kd": 0.3930457782371042, "al": 0.10621529294226016,
"ah": 0.14470786803895927, "m0": -0.05507636185894571,
"wp": [0.031644562657759355, 0.03271335966577399, -0.0034444362863037484, 0.0707632829293981, -0.021537161087241876]}""")
RESULTS = json.loads("""{"V0": 0.3938870106718969, "tau2": 0.34950191467064523, "sm2": 0.07829638552512651,
"qf": 0.14989350151501954, "kf": 0.48049453776531936, "kd": 0.3985613215773287, "al": 0.12570672037349437,
"ah": 0.10611025344343633, "m0": 0.0020019068827176103}""")
ORDER = ("Strawweight", "Flyweight", "Bantamweight", "Featherweight", "Lightweight", "Welterweight",
         "Middleweight", "Light Heavyweight", "Heavyweight")
# stat -> (source count, league average per minute); averages only set the shrinkage target
RATE = dict(sl=("sig_strikes_landed", 3.6), sa=("sig_strikes_attempted", 8.2), td=("takedowns_landed", .1),
            ta=("takedowns_attempted", .27), kd=("knockdowns", .022), sub=("submission_attempts", .035),
            gr=("ground_landed", .45), di=("distance_landed", 2.6), ct=("control_seconds", 13.))
COLUMNS = ("joint_g", "jres", "rs", "v51", "age32", "age32h", "agey", "age", "age36", "reach", "height", "n", "mins",
           "wr", "form3", "streak", "off", "koL", "subL", "rko", "fin", "pre", "proy", "up", "down", "south",
           *(p + k for k in RATE for p in ("net_", "def_")), "mtd", "v4s", "v4w", "v4g", "nov")
CONTEXT = ("least_fights", "most_fights", "heavy", "women", "longest_layoff", "uncertainty")
HISTORY = ("joint_g", "jres", "rs")
SKILL = ("v51", "v4s", "v4w", "v4g", "mtd", *(p + k for k in RATE for p in ("net_", "def_")))
STEPS = (("history", "Earlier results and odds"), ("skills", "Skill ratings and fight stats"),
         ("record", "Form, experience and size"), ("age", "Age"))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sigmoid(x):
    return 1 / (1 + math.exp(-max(-30., min(30., x))))


def logit(p, edge=1e-4):
    p = min(max(p, edge), 1 - edge)
    return math.log(p / (1 - p))


def fair_pair(lines):
    """First fighter's chance from two American lines, with the bookmaker's margin removed."""
    implied = [100 / (100 + n) if n > 0 else -n / (100 - n) for n in map(int, lines)]
    return implied[0] / sum(implied)


def years(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days / 365.25


def is_heavy(division):
    return "Heavy" in (division or "")


class Joint:
    """Strengths with a full covariance matrix, so one result also moves linked fighters."""

    def __init__(self, ids, settings, use_odds=True):
        self.q, self.use_odds = settings, use_odds
        self.index = {uid: i for i, uid in enumerate(ids)}
        n = len(self.index)
        self.mu = np.full(n, float(settings["m0"]))
        self.cov = np.eye(n) * settings["V0"]
        self.last = np.zeros(n, dtype=np.int64)       # ordinal date of the last fight, 0 = none yet
        self.margin = np.array(settings["wp"], dtype=float)

    def age_term(self, ages, heavy):
        rate = self.q["ah"] if heavy else self.q["al"]
        a, b = (-rate * max(0., (age or 30) - 32) for age in ages)
        return a - b

    def predict(self, pair, day, ages, heavy):
        """Strength difference in log odds and its variance. Changes nothing."""
        if any(uid not in self.index for uid in pair):
            return 0., 2 * self.q["V0"]
        a, b = (self.index[uid] for uid in pair)
        today = date.fromisoformat(day).toordinal()
        idle = sum(max(0, today - self.last[i]) for i in (a, b) if self.last[i])
        return (float(self.mu[a] - self.mu[b]) + self.age_term(ages, heavy),
                float(self.cov[a, a] + self.cov[b, b] - 2 * self.cov[a, b]) + self.q["tau2"] * idle / 365.25)

    def update_day(self, day, fights):
        today = date.fromisoformat(day).toordinal()
        for fight in fights:
            for uid in fight["ids"]:
                i = self.index[uid]
                if self.last[i] and self.last[i] < today:
                    self.cov[i, i] += self.q["tau2"] * (today - self.last[i]) / 365.25
                self.last[i] = today
        for fight in fights:
            a, b = (self.index[uid] for uid in fight["ids"])
            shift = self.age_term(fight["ages"], fight["heavy"])
            if self.use_odds and fight["market"] is not None:
                error = logit(fight["market"], .02) - (self.mu[a] - self.mu[b] + shift)
                c = self.cov[a] - self.cov[b]
                spread = c[a] - c[b] + self.q["sm2"]
                near = np.nonzero(np.abs(c) > 1e-4)[0]
                c = c[near]
                self.mu[near] += c * (error / spread)
                self.cov[np.ix_(near, near)] -= np.outer(c, c / spread)
            if fight["y"] is not None:
                chance = sigmoid(self.mu[a] - self.mu[b] + shift)
                weight = (self.q["kf"] if fight["kind"] == "finish"
                          else self.q["kd"] * (.5 if fight["kind"] in ("close", "other") else 1))
                move = weight * (fight["y"] - chance) + float(self.margin @ np.clip(fight["margin"], -3, 3))
                c = self.cov[a] - self.cov[b]
                self.mu += c * (2 * move / (c[a] - c[b]))
            for i in (a, b):
                self.cov[i, i] += self.q["qf"]


class ResultsOnly:
    """A plain one-fighter-at-a-time rating from results and age. No odds."""

    def __init__(self, settings):
        self.q, self.mu, self.var, self.last = settings, {}, {}, {}

    def parts(self, uid, day, age, heavy):
        q = self.q
        gap = max(0, years(self.last[uid], day)) if uid in self.last else 0
        term = -(q["ah"] if heavy else q["al"]) * max(0, (age or 30) - 32)
        return self.mu.get(uid, q["m0"]), min(q["V0"] * 1.5, self.var.get(uid, q["V0"]) + q["tau2"] * gap), term

    def predict(self, pair, day, ages, heavy):
        (ma, _, ga), (mb, _, gb) = (self.parts(u, day, age, heavy) for u, age in zip(pair, ages))
        return ma + ga - mb - gb

    def update_day(self, day, fights):
        before = [[self.parts(u, day, age, f["heavy"]) for u, age in zip(f["ids"], f["ages"])] for f in fights]
        for f, ((ma, va, ga), (mb, vb, gb)) in zip(fights, before):
            if f["y"] is not None:
                q = self.q
                weight = q["kf"] if f["kind"] == "finish" else q["kd"] * (.5 if f["kind"] in ("close", "other") else 1)
                move = 2 * weight * (f["y"] - sigmoid(ma + ga - mb - gb))
                ma, mb = ma + move * va / (va + vb), mb - move * vb / (va + vb)
            for uid, m, v in zip(f["ids"], (ma, mb), (va, vb)):
                self.mu[uid], self.var[uid], self.last[uid] = m, v + self.q["qf"], day


def blank():
    return dict(n=0, w=0, l=0, streak=0, mins=0., last=None, ko_l=0, sub_l=0, fin_w=0, last_ko=None, div=None,
                recent=[], own=defaultdict(float), opp=defaultdict(float), wt=0., cwt=0., first=None)


class Engine:
    """Everything known about fighters up to a date, and the one place inputs are computed."""

    def __init__(self, profiles, outside, fighter_ids):
        self.profiles, self.outside = profiles, outside
        self.history = defaultdict(blank)
        self.joint = Joint(fighter_ids, JOINT)
        self.no_odds = Joint(fighter_ids, JOINT, use_odds=False)
        self.results = ResultsOnly(RESULTS)

    def age(self, uid, day):
        born = self.profiles.get(uid, {}).get("born")
        return years(born, day) if born else None

    def side(self, uid, day, division, skill):
        h, p = self.history.get(uid) or blank(), self.profiles.get(uid, {})
        out = {k: h[k] for k in ("n", "w", "l", "streak", "mins", "ko_l", "sub_l", "fin_w")}
        out.update(age=self.age(uid, day), height=p.get("height"), reach=p.get("reach"), stance=p.get("stance"),
                   off=years(h["last"], day) if h["last"] else None,
                   since_ko=years(h["last_ko"], day) if h["last_ko"] else None,
                   form3=sum(h["recent"][-3:]) / 3, skill=skill)
        for k, (_, average) in RATE.items():
            minutes = h["cwt"] if k == "ct" else h["wt"]
            out["o_" + k] = (h["own"][k] + 12 * average) / (minutes + 12) / average
            out["d_" + k] = (h["opp"][k] + 12 * average) / (minutes + 12) / average
        turned_pro = [d for d in self.outside.get(uid, ()) if d < day]
        out["pre_pro"] = len(turned_pro)
        out["pro_years"] = years(min(turned_pro), day) if turned_pro else years(h["first"], day) if h["first"] else 0.
        out["divchg"] = 0
        if division and h["div"]:
            now, then = (d.removeprefix("Women's ") for d in (division, h["div"]))
            if now in ORDER and then in ORDER:
                out["divchg"] = ORDER.index(now) - ORDER.index(then)
        return out

    def features(self, pair, day, division, v51, skills, ages=None):
        """(inputs that flip sign when the corners swap, context that does not)."""
        a, b = (self.side(u, day, division, s) for u, s in zip(pair, skills))
        if ages is not None:
            a["age"], b["age"] = ages
        heavy, women = is_heavy(division), "Women" in (division or "")
        both = (a["age"], b["age"])
        d, var = self.joint.predict(pair, day, both, heavy) if day >= JOINT_FROM else (0., 2 * JOINT["V0"])
        d0 = self.no_odds.predict(pair, day, both, heavy)[0] if day >= JOINT_FROM else 0.
        lo = math.log1p

        def gap(fn):
            return fn(a) - fn(b)

        past32 = gap(lambda s: max(0, (s["age"] or 30) - 32))
        f = dict(joint_g=d / math.sqrt(1 + 3 * var / math.pi ** 2), jres=d0,
                 rs=self.results.predict(pair, day, both, heavy), v51=logit(v51),
                 age32=past32 * (not heavy), age32h=past32 * heavy,
                 agey=gap(lambda s: max(0, 27 - (s["age"] or 30))),
                 age=a["age"] - b["age"] if a["age"] and b["age"] else 0.,
                 age36=gap(lambda s: max(0, (s["age"] or 30) - 36)))
        for k in ("reach", "height"):
            f[k] = a[k] - b[k] if a[k] and b[k] else 0.
        f.update(n=gap(lambda s: lo(s["n"])), mins=gap(lambda s: lo(s["mins"])),
                 wr=gap(lambda s: (s["w"] + 1.5) / (s["w"] + s["l"] + 3)), form3=gap(lambda s: s["form3"]),
                 streak=float(gap(lambda s: min(6, max(-4, s["streak"])))),
                 off=gap(lambda s: max(0, min(3, s["off"] if s["off"] is not None else .4) - .75)),
                 koL=gap(lambda s: s["ko_l"] / (s["n"] + 2)), subL=gap(lambda s: s["sub_l"] / (s["n"] + 2)),
                 rko=gap(lambda s: float(s["since_ko"] is not None and s["since_ko"] < .6)),
                 fin=gap(lambda s: s["fin_w"] / (s["n"] + 2)), pre=gap(lambda s: lo(s["pre_pro"])),
                 proy=gap(lambda s: lo(max(0, s["pro_years"]))), up=gap(lambda s: float(s["divchg"] > 0)),
                 down=gap(lambda s: float(s["divchg"] < 0)), south=gap(lambda s: float(s["stance"] == "Southpaw")))
        for k in RATE:
            f["net_" + k] = gap(lambda s: math.log(s["o_" + k] + .1))
            f["def_" + k] = gap(lambda s: math.log(s["d_" + k] + .1))
        f["mtd"] = gap(lambda s: math.log(s["o_td"] + .1)) - gap(lambda s: math.log(s["d_td"] + .1))
        sa, sb = a["skill"] or (0., 0., 0.), b["skill"] or (0., 0., 0.)
        f.update(zip(("v4s", "v4w", "v4g"), (x - y for x, y in zip(sa, sb))))
        f["nov"] = gap(lambda s: float(s["n"] <= 2))
        context = (min(a["n"], b["n"]), max(a["n"], b["n"]), heavy, women, max(s["off"] or .4 for s in (a, b)), var)
        return np.array([f[c] for c in COLUMNS], float), np.array(context, float)

    def update_day(self, day, fights):
        """Learn from every fight on one date. Call only after the whole date has been predicted."""
        for f in fights:
            f["ages"] = [self.age(u, day) for u in f["ids"]]
            f["heavy"] = is_heavy(f["division"])
            own, opp = f["stats"] or ({}, {})
            minutes = max(f["seconds"] / 60, 1.) if f["stats"] else 15.
            lead = lambda k: (own.get(k) or 0) - (opp.get(k) or 0)
            f["margin"] = [lead("sig_strikes_landed") / (minutes + 5), lead("knockdowns"),
                           lead("takedowns_landed") / (minutes + 5) * 5, lead("control_seconds") / 60 / (minutes + 5),
                           lead("submission_attempts") / (minutes + 5) * 5]
        if day >= JOINT_FROM:
            self.joint.update_day(day, fights)
            self.no_odds.update_day(day, fights)
        self.results.update_day(day, fights)
        for f in fights:
            for i, uid in enumerate(f["ids"]):
                h = self.history[uid]
                h["n"] += 1
                h["first"], h["last"] = h["first"] or day, day
                h["div"] = f["division"] or h["div"]
                if f["y"] is not None:
                    won = f["y"] == 1 - i
                    h["w" if won else "l"] += 1
                    h["streak"] = max(h["streak"], 0) + 1 if won else min(h["streak"], 0) - 1
                    h["recent"] = [*h["recent"][-2:], 1 if won else -1]
                    if f["method"] in ("ko", "sub"):
                        if won:
                            h["fin_w"] += 1
                        else:
                            h[f["method"] + "_l"] += 1
                            if f["method"] == "ko":
                                h["last_ko"] = day
                if f["stats"]:
                    own, opp = f["stats"][i], f["stats"][1 - i]
                    minutes = f["seconds"] / 60
                    h["mins"] += minutes
                    for table in (h["own"], h["opp"]):
                        for k in RATE:
                            table[k] *= .85
                    h["wt"] = h["wt"] * .85 + minutes
                    timed = own.get("control_seconds") is not None and opp.get("control_seconds") is not None
                    h["cwt"] = h["cwt"] * .85 + (minutes if timed else 0)
                    for k, (count, _) in RATE.items():
                        h["own"][k] += own.get(count) or 0
                        h["opp"][k] += opp.get(count) or 0


# ---------------------------------------------------------------- the two trained parts, stored as plain JSON

def fit_linear(x, y, market, share=.7, ridge=60., unpriced=.35):
    from scipy.optimize import minimize
    scale = x.std(0) + 1e-9
    z, priced = x / scale, ~np.isnan(market)
    target = np.where(priced, share * np.nan_to_num(market) + (1 - share) * y, y)
    weight = np.where(priced, 1., unpriced)

    def loss(b):
        s = z @ b
        return ((weight * (np.logaddexp(0, s) - target * s)).sum() + ridge * b @ b / 2,
                z.T @ (weight * (1 / (1 + np.exp(-s)) - target)) + ridge * b)

    done = minimize(loss, np.zeros(x.shape[1]), jac=True, method="L-BFGS-B")
    return [float(v) for v in done.x / scale]


def fit_trees(x, context, y, market):
    from sklearn.ensemble import HistGradientBoostingRegressor
    priced = ~np.isnan(market)
    clipped = np.clip(np.nan_to_num(market, nan=.5), .03, .97)
    target = np.where(priced, np.log(clipped / (1 - clipped)), (y - .5) * 1.6)
    weight = np.where(priced, 1., .15)
    model = HistGradientBoostingRegressor(max_iter=400, learning_rate=.03, max_leaf_nodes=4, min_samples_leaf=60,
                                          l2_regularization=20, random_state=0)
    model.fit(np.r_[np.c_[x, context], np.c_[-x, context]], np.r_[target, -target], np.r_[weight, weight])
    trees = []
    for (tree,) in model._predictors:
        n = tree.nodes
        trees.append([[int(r["feature_idx"]), float(r["num_threshold"]), int(r["left"]), int(r["right"])]
                      if not r["is_leaf"] else [float(r["value"])] for r in n])
    return {"base": float(np.ravel(model._baseline_prediction)[0]), "trees": trees}


def tree_sum(trees, rows):
    out = np.full(len(rows), trees["base"])
    for tree in trees["trees"]:
        spot = np.zeros(len(rows), dtype=int)
        feature = np.array([n[0] if len(n) == 4 else -1 for n in tree])
        cut = np.array([n[1] if len(n) == 4 else 0. for n in tree])
        left, right = (np.array([n[k] if len(n) == 4 else i for i, n in enumerate(tree)], dtype=int) for k in (2, 3))
        value = np.array([n[0] if len(n) == 1 else 0. for n in tree])
        while True:
            inner = np.nonzero(feature[spot] >= 0)[0]
            if not len(inner):
                break
            at = spot[inner]
            spot[inner] = np.where(rows[inner, feature[at]] <= cut[at], left[at], right[at])
        out += value[spot]
    return out


def score_rows(model, x, context):
    """Log odds for the first fighter. Swapping corners gives exactly the opposite answer."""
    x, context = np.atleast_2d(x), np.atleast_2d(context)
    linear = x @ np.array(model["linear"])
    trees = (tree_sum(model["trees"], np.c_[x, context]) - tree_sum(model["trees"], np.c_[-x, context])) / 2
    return (linear + trees) / 2


def fit_blend(market_logit, own_logit, y):
    from scipy.optimize import minimize
    x, start = np.c_[market_logit, own_logit], np.array([1., 0.])
    sign = 2 * y - 1
    done = minimize(lambda w: np.logaddexp(0, -sign * (x @ w)).sum() + .5 * ((w - start) ** 2).sum(), start)
    return [round(float(v), 4) for v in done.x]


def blend(p_own, p_market, weights):
    return sigmoid(weights[0] * logit(p_market) + weights[1] * logit(p_own))


# ---------------------------------------------------------------- serving

class ForecastV6:
    """Serves one built release on top of the v5.1 rating snapshot and the 5.3 layer.

    Upcoming matchups and past UFC fights from 2014 on use 6.0. A made-up matchup at a past date keeps 5.3, because
    6.0 stores fighters' strengths as of the last fight only.
    """

    def __init__(self, folder, database, rating_snapshot):
        folder = Path(folder)
        self.manifest = json.loads((folder / "manifest.json").read_text())
        if self.manifest.get("version") != VERSION:
            raise ValueError("Not a 6.0 forecast release.")
        inputs = self.manifest["inputs"]
        db_manifest = json.loads((Path(database).parent / "manifest.json").read_text())
        if inputs["database_sha256"] != db_manifest["database_sha256"]:
            raise ValueError("Forecast 6.0 was built for another database. Rebuild it (upset.ratings.build_forecast_v6).")
        if inputs["rating_manifest_sha256"] != digest(Path(rating_snapshot) / "manifest.json"):
            raise ValueError("Forecast 6.0 was built for another rating snapshot. Rebuild it (upset.ratings.build_forecast_v6).")
        for name, expected in self.manifest["output_sha256"].items():
            if digest(folder / name) != expected:
                raise ValueError(f"Forecast 6.0 file {name} fails its hash check.")
        self.revision, self.latest = self.manifest["revision"], self.manifest["latest_event"]
        self.models = json.loads(gzip.decompress((folder / "models.json.gz").read_bytes()))
        self.past = {r["fight_id"]: r["forecast"] for r in map(json.loads, (folder / "forecasts.jsonl").open())}
        self.engine, self.skills = load_state(folder)

    def model_for(self, day):
        return self.models[min(day[:4], max(self.models))]

    def division(self, a, b):
        """For a matchup with no scheduled weight class, use the fighters' last ones when they agree."""
        last = [(self.engine.history.get(u) or blank())["div"] or "" for u in (a, b)]
        if last[0] == last[1]:
            return last[0] or None
        return "Heavyweight" if all(map(is_heavy, last)) else None

    def predict(self, a, b, day, v51, division=None):
        if day <= self.latest:
            raise ValueError("Forecast 6.0 serves dates after its last fight only.")
        division, pair = division or self.division(a, b), (a, b)
        model, skills = self.model_for(day), [self.skills.get(u) for u in pair]
        x, context = self.engine.features(pair, day, division, v51, skills)
        same_age, _ = self.engine.features(pair, day, division, v51, skills, ages=(30, 30))
        keep = lambda names: same_age * np.array([c in names for c in COLUMNS])
        stages = np.array([keep(HISTORY), keep(HISTORY + SKILL), same_age, x])
        values = [.5, *(sigmoid(v) for v in score_rows(model, stages, np.repeat(context[None], 4, 0)))]
        steps = [{"key": k, "label": label, "effect": round(values[i + 1] - values[i], 4)}
                 for i, (k, label) in enumerate(STEPS)]
        return values[-1], {"steps": steps, "ages": [None if (s := self.engine.age(u, day)) is None else int(s) for u in pair]}

    def with_market(self, forecast, p_market, day, source=None):
        """Add UPSET + market. The UPSET forecast itself is left as it was."""
        if (not forecast or forecast.get("status") != "available" or forecast.get("revision") != self.revision
                or not 0 < p_market < 1):
            return forecast
        weights = self.model_for(day)["blend"]
        p = blend(forecast["probabilities"][0], p_market, weights)
        return {**forecast, "with_market": {"probabilities": [round(p, 4), round(1 - p, 4)], "weights": weights,
                                            "market": round(p_market, 4), **({"source": source} if source else {})}}

    def apply(self, snapshot):
        for fid, item in snapshot.forecasts.items():
            if fid in self.past:
                item.setdefault("forecast_v5_3", item["forecast"])
                item["forecast"] = self.past[fid]
        metrics, evaluation = self.manifest["metrics"], snapshot.evaluation["metrics"]
        for name in ("test", "recent"):
            evaluation["v5_forecast"][name] = {**evaluation["v5_forecast"].get(name, {}), **metrics[name]["upset"]}
        base_matchup = snapshot.matchup

        def matchup(a, b, division=None):
            out = base_matchup(a, b, division=division)
            ids, day = (a.get("fighter_id"), b.get("fighter_id")), a.get("before")
            if out.get("status") != "available" or not all(ids) or not day or day <= self.latest:
                return out
            v51 = out["factors"]["v5_1"]
            p, factors = self.predict(*ids, day, v51, division)
            ratio = max(p, 1 - p) / max(1e-9, min(p, 1 - p))
            factors["v5_1"] = v51
            out.update(probabilities=[p, 1 - p], favorite=None if abs(p - .5) < .01 else (0 if p > .5 else 1),
                       odds="even" if ratio < 1.05 else f"{ratio:.1f}-to-1", factors=factors, revision=self.revision,
                       record={"since_2019": metrics["test"]["upset"], "since_2025": metrics["recent"]["upset"]},
                       market_check=metrics["market_check"], label=LABEL)
            return out

        snapshot.matchup, snapshot.forecast_v6 = matchup, self
        return snapshot


def save_state(folder, engine, skills):
    fighters = {}
    for uid, h in engine.history.items():
        r = engine.results
        fighters[uid] = {"profile": engine.profiles.get(uid, {}), "outside": engine.outside.get(uid, []),
                         "skill": skills.get(uid), "results": [r.mu[uid], r.var[uid], r.last[uid]],
                         "history": {**h, "own": dict(h["own"]), "opp": dict(h["opp"])}}
    order = list(engine.joint.index)
    body = json.dumps({"fighters": fighters, "joint_order": order}, separators=(",", ":"), sort_keys=True).encode()
    (folder / "state.json.gz").write_bytes(gzip.compress(body, mtime=0))
    np.savez_compressed(folder / "strengths.npz", mu=engine.joint.mu, cov=engine.joint.cov.astype(np.float32),
                        last=engine.joint.last, mu_no_odds=engine.no_odds.mu)


def load_state(folder):
    state = json.loads(gzip.decompress((folder / "state.json.gz").read_bytes()))
    fighters = state["fighters"]
    engine = Engine({u: f["profile"] for u, f in fighters.items()}, {u: f["outside"] for u, f in fighters.items()}, ())
    for uid, f in fighters.items():
        engine.history[uid] = {**f["history"], "own": defaultdict(float, f["history"]["own"]),
                               "opp": defaultdict(float, f["history"]["opp"])}
        engine.results.mu[uid], engine.results.var[uid], engine.results.last[uid] = f["results"]
    with np.load(folder / "strengths.npz") as saved:
        mu, cov, last, plain = (saved[k] for k in ("mu", "cov", "last", "mu_no_odds"))
    index = {u: i for i, u in enumerate(state["joint_order"])}
    for filt, values in ((engine.joint, mu), (engine.no_odds, plain)):
        filt.index, filt.mu, filt.cov, filt.last = index, values, cov, last
    return engine, {u: f["skill"] for u, f in fighters.items()}


def skill_before(rows, day):
    """Latest dated skill ratings strictly before a day. rows: (sorted days, values)."""
    days, values = rows
    i = bisect_left(days, day)
    return values[i - 1] if i else None
