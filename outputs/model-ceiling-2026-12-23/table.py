"""Build one leak-free row per UFC fight: every input uses only earlier dates.

Run from the project root: python3 outputs/model-ceiling-2026-12-23/table.py <output.pkl>
Rows are oriented by a hash of the fight id, never by corner (corner order leaks the winner before 2010).
"""
import gzip, hashlib, json, math, pickle, sys
from collections import defaultdict
from datetime import date
from itertools import groupby
from pathlib import Path
sys.path.insert(0, "src")
from upset.ratings.data import load_bouts
from upset.ratings.v5_research import load_v4, v4_prior, method_kind

P = Path("data/processed")
DB = P / "research_2026_11_10_reviewed_v3/upset.sqlite"
V5 = P / "overall_rating_v5_1_2026_11_10_reviewed_v3/forecasts.jsonl"
V53 = P / "forecast_adjustment_2026_11_19_v1/forecasts.jsonl"
ODDS = P / "market_odds_2026_11_10_v3/odds.json"
CAREER = Path("outputs/career-longevity-2026-12-12/career-inputs.json.gz")
ORDER = ["Strawweight", "Flyweight", "Bantamweight", "Featherweight", "Lightweight", "Welterweight",
         "Middleweight", "Light Heavyweight", "Heavyweight"]
yrs = lambda a, b: (date.fromisoformat(b) - date.fromisoformat(a)).days / 365.25
lg = lambda p: math.log(min(max(p, 1e-4), 1 - 1e-4) / (1 - min(max(p, 1e-4), 1 - 1e-4)))
RATE = dict(sl=("sig_strikes_landed", 3.6), sa=("sig_strikes_attempted", 8.2), td=("takedowns_landed", .1),
            ta=("takedowns_attempted", .27), kd=("knockdowns", .022), sub=("submission_attempts", .035),
            gr=("ground_landed", .45), di=("distance_landed", 2.6), ct=("control_seconds", 13.))


def extend(bouts, v5, v53, odds, prof):
    """Results-only cards after Nov 7 (no fight stats yet), with the prices frozen in the locked picks, plus the next card."""
    res = json.load(open(P / "official_results_2026_12_13_v1/results.json"))
    states = defaultdict(list)
    for r in map(json.loads, open(P / "overall_rating_v5_1_interim_2026_12_13_v1/ratings.jsonl")):
        states[r["fighter_id"]].append((r["event_date"], r["forecast"]["strength"], r["forecast"]["variance"]))
    lastdiv = {}
    for b in bouts:
        for u in b["fighter_ids"]:
            lastdiv[u] = b["division"] or lastdiv.get(u)
    price, locked = {}, {}
    for c in ("ufc-334-r2", "ufc-fight-night-november-21-2026", "ufc-335"):
        d = Path("data/published/picks") / c
        pk, gr = (json.load(open(d / n)) for n in ("picks.json", "graded.json"))
        for b, r in zip(pk["picks"], gr["results"]):
            ids = [f["id"] for f in b["fighters"]]
            m = b.get("market") or r.get("published_market")
            locked[frozenset(ids)] = (ids[0], b["probabilities"][0])
            if m:
                price[frozenset(ids)] = (ids[0], m["probabilities"][0])
    todo = [(e["date"], b) for e in res["events"] if e["date"] > "2026-11-07" for b in e["bouts"]]
    names = {}
    for u, p in prof.items():
        names.setdefault(p["name"], []).append(u)
    for b in json.load(open("src/upset/web/research_events.json"))["scheduled"]["bouts"]:
        ids = [max(names.get(n, [None]), key=lambda u: len(states[u])) for n in b["fighters"]]
        if None not in ids:
            todo.append(("2027-01-16", dict(id="next:" + ids[0], fighters=[dict(id=u) for u in ids], division=b["division"], method=None)))
    for day, b in todo:
        ids = [f["id"] for f in b["fighters"]]
        if any(u not in prof for u in ids):
            print("skipped, not in reviewed database:", day, [f.get("name") for f in b["fighters"]]); continue
        div = b.get("division") if b.get("division") not in (None, "Catchweight") else None
        div = div or lastdiv.get(ids[0]) or lastdiv.get(ids[1])
        method = b.get("method") or ""
        grp = "ko" if method.startswith("KO") else "sub" if method.startswith("Sub") else "decision" if "Decision" in method else "other"
        mins = ((b.get("round") or 3) - 1) * 300 + (int(b["time"].split(":")[0]) * 60 + int(b["time"].split(":")[1]) if b.get("time") else 300)
        bouts.append(dict(fight_id=b["id"], event_date=day, division=div, fighter_ids=ids, winner_id=b.get("winner_id"),
                          method_group=grp, result_method=method, stats=None, duration_seconds=mins))
        st = []
        for u in ids:
            past = [x for x in states[u] if x[0] < day]
            st.append((past[-1][1], min(.2, past[-1][2])) if past else (0., .2))
        g = 1 / math.sqrt(1 + 3 * (st[0][1] + st[1][1]) / math.pi ** 2)
        f = 1 / (1 + math.exp(-g * (st[0][0] - st[1][0])))
        n = [sum(1 for x in bouts[:-1] if x["event_date"] < day and u in x["fighter_ids"] and x["winner_id"]) for u in ids]
        v5[b["id"]] = dict(forecast=f, fighter_ids=ids, prior_decisive_bouts=n, y=None if b.get("winner_id") is None else int(b["winner_id"] == ids[0]))
        k = frozenset(ids)
        lk = locked.get(k) if day < "2027" else None
        v53[b["id"]] = f if lk is None else (lk[1] if lk[0] == ids[0] else 1 - lk[1])
        if k in price and day < "2027":
            a, q = price[k]
            odds[b["id"]] = dict(fighter_ids=ids, probability_a=q if a == ids[0] else 1 - q, basis="locked picks", date=day)


def main(out):
    import sqlite3
    bouts, meta = load_bouts(DB, "2026-11-08")
    prof = {}
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as db:
        for uid, p in db.execute("select id, profile from fighters"):
            prof[uid] = json.loads(p)
    v4 = load_v4(P / "overall_rating_v4_2026_11_10_reviewed_v3/ratings.jsonl")
    v5 = {r["fight_id"]: r for r in map(json.loads, open(V5))}
    v53 = {r["fight_id"]: r["forecast"] for r in map(json.loads, open(V53))}
    odds = json.load(open(ODDS))
    career = json.load(gzip.open(CAREER))
    if len(sys.argv) > 2:
        extend(bouts, v5, v53, odds, prof)
    print("bout keys", list(bouts[0]), len(bouts))
    H = defaultdict(lambda: dict(n=0, w=0, l=0, streak=0, mins=0., last=None, ko_l=0, sub_l=0, fin_w=0, last_ko=None,
                                 r5=0, div=None, recent=[], own=defaultdict(float), opp=defaultdict(float), wt=0., cwt=0., first=None))

    def side(uid, day, div):
        h, p = H[uid], prof[uid]
        f = {}
        dob = p.get("date_of_birth")
        f["age"] = yrs(dob, day) if dob else None
        f["height"], f["reach"] = p.get("height_inches"), p.get("reach_inches")
        f["stance"] = p.get("stance")
        for k in ("n", "w", "l", "streak", "mins", "ko_l", "sub_l", "fin_w"):
            f[k] = h[k]
        f["off"] = yrs(h["last"], day) if h["last"] else None
        f["since_ko"] = yrs(h["last_ko"], day) if h["last_ko"] else None
        f["ufc_years"] = yrs(h["first"], day) if h["first"] else 0.
        rec = h["recent"][-3:]
        f["form3"] = sum(rec) / 3 if rec else 0.
        for k, (_, avg) in RATE.items():
            c = h["cwt"] if k == "ct" else h["wt"]
            f["o_" + k] = (h["own"][k] + 12 * avg) / (c + 12) / avg
            f["d_" + k] = (h["opp"][k] + 12 * avg) / (c + 12) / avg
        out_days = [d for d, _ in career["outside"].get(uid, []) if d < day]
        f["pre_pro"] = len(out_days)
        f["pro_years"] = yrs(min(out_days), day) if out_days else f["ufc_years"]
        f["divchg"] = 0
        if div and h["div"]:
            a, b = (x.removeprefix("Women's ") for x in (div, h["div"]))
            if a in ORDER and b in ORDER:
                f["divchg"] = ORDER.index(a) - ORDER.index(b)
        pr = v4_prior(v4, uid, day)
        f["v4"] = None if pr is None else [pr[2].get(k) or 0. for k in ("striking", "wrestling", "grappling")]
        return f

    rows = []
    for day, batch in groupby(bouts, key=lambda b: b["event_date"]):
        batch = list(batch)
        for b in batch:
            fid, ids = b["fight_id"], list(b["fighter_ids"])
            q = v5[fid]
            flip = int(hashlib.sha256(fid.encode()).hexdigest(), 16) & 1
            o = odds.get(fid)
            m = None
            if o and set(o["fighter_ids"]) == set(ids):
                m = o["probability_a"] if o["fighter_ids"][0] == ids[0] else 1 - o["probability_a"]
            assert q["fighter_ids"] == ids
            y = None if b["winner_id"] is None else int(b["winner_id"] == ids[0])
            assert y == q["y"]
            f1, f3 = q["forecast"], v53[fid]
            if flip:
                ids = ids[::-1]
                m = None if m is None else 1 - m
                y = None if y is None else 1 - y
                f1, f3 = 1 - f1, 1 - f3
            div = b.get("division")
            st0 = b["stats"] or [{"fight_duration_seconds": 900}] * 2
            st0 = st0[::-1] if flip else st0      # post-fight: used only to update later ratings
            mn = max(st0[0]["fight_duration_seconds"] / 60, 1.)
            dd = lambda k: (st0[0].get(k) or 0) - (st0[1].get(k) or 0)
            perf = [dd("sig_strikes_landed") / (mn + 5), dd("knockdowns"), dd("takedowns_landed") / (mn + 5) * 5,
                    dd("control_seconds") / 60 / (mn + 5), dd("submission_attempts") / (mn + 5) * 5]
            rows.append(dict(perf=perf, fid=fid, day=day, ids=ids, names=[prof[u]["name"] for u in ids], y=y, market=m,
                             basis=o["basis"] if m is not None else None, v51=f1, v53=f3, div=div, kind=method_kind(b),
                             elig=min(q["prior_decisive_bouts"]) >= 1, s=[side(u, day, div) for u in ids]))
        for b in batch:
            ids = b["fighter_ids"]
            st = b.get("stats") or b.get("fighter_stats")
            for i, uid in enumerate(ids):
                h = H[uid]
                h["n"] += 1
                h["first"] = h["first"] or day
                h["last"] = day
                if b.get("division"):
                    h["div"] = b["division"]
                if b["winner_id"] is not None:
                    won = b["winner_id"] == uid
                    h["w" if won else "l"] += 1
                    h["streak"] = max(h["streak"], 0) + 1 if won else min(h["streak"], 0) - 1
                    h["recent"].append(1 if won else -1)
                    if b["method_group"] in ("ko", "sub"):
                        if won:
                            h["fin_w"] += 1
                        else:
                            h[b["method_group"] + "_l"] += 1
                            if b["method_group"] == "ko":
                                h["last_ko"] = day
                if st:
                    own, opp = st[i], st[1 - i]
                    mins = own["fight_duration_seconds"] / 60
                    h["mins"] += mins
                    for key in ("wt", "cwt"):
                        h[key] *= .85
                    for d in (h["own"], h["opp"]):
                        for k in RATE:
                            d[k] *= .85
                    h["wt"] += mins
                    if own.get("control_seconds") is not None and opp.get("control_seconds") is not None:
                        h["cwt"] += mins
                    for k, (c, _) in RATE.items():
                        h["own"][k] += own.get(c) or 0
                        h["opp"][k] += opp.get(c) or 0
    pickle.dump(rows, open(out, "wb"))
    print(len(rows), sum(r["market"] is not None for r in rows), sum(r["elig"] for r in rows))
    print(rows[-1])


main(sys.argv[1])
