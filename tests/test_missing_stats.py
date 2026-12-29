import json
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from upset.data import save_card_stats as S
from upset.data import ufcalendar_fill as F

KEY = "ufcalendar_private_test_key_123"
DATABASE = F.DATABASE
SOURCE = Path("data/mappings/ufc_335_official_results.json")
if not SOURCE.exists():
    pytest.skip("needs the reviewed UFC 335 stats, which aren't in the public copy", allow_module_level=True)
UFC335 = json.loads(SOURCE.read_text())


class Answer:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        return self.body


def pending_copy(slug="ufc-900", day="2026-12-19"):
    """UFC 335 again under another name, without its stats: the answer is known."""
    data = deepcopy(UFC335)
    event = data["events"][0]
    event.update(slug=slug, date=day, stats="pending", source_url=f"https://www.ufc.com/event/{slug}")
    for bout in event["bouts"]:
        bout["id"] = f"ufc:{slug}:{bout['order']}"
        for extra in ("stat_lines", "scoring_estimate", "round_one_review"):
            bout.pop(extra, None)
    return data


class FakeApi:
    """UFCalendar's shape, filled with the reviewed UFC 335 numbers. Corners are swapped on every other bout."""

    def __init__(self, days=("2026-12-12", "2026-12-19")):
        self.calls, self.change, self.fail_after = [], lambda kind, bout, rows: rows, None
        self.days, self.bouts = days, UFC335["events"][0]["bouts"]

    def corners(self, bout):
        return bout["fighters"][::-1] if bout["order"] % 2 else bout["fighters"]

    def rows(self, bout, lines, number=False):
        out = []
        for row in lines:
            uid = row.get("source_fighter_id") or row["fighter_id"]
            row = {k: v for k, v in row.items() if type(v) is int}
            row["control_time_sec"] = row.pop("control_seconds")
            out.append({**row, "fighter_id": "p-" + uid})
        return out

    def __call__(self, url, params=None, headers=None, timeout=None):
        assert headers["Authorization"] == f"Bearer {KEY}" and KEY not in url
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise OSError(f"broken pipe {KEY}")
        path = url.removeprefix(F.BASE + "/")
        self.calls.append(path)
        if path == "events":
            return Answer({"data": [{"slug": f"ufc-x-{d}", "title": "UFC", "starts_at": d + "T22:00:00Z"} for d in self.days]
                           + [{"slug": "dwcs", "title": "Contender Series", "starts_at": self.days[0] + "T01:00:00Z"}]})
        kind, key, *rest = path.split("/")
        if kind == "events" and rest == ["odds"]:
            return Answer({"data": [{"consensus": {"a": 1}}, {"consensus": None}]})
        if kind == "events":
            offset = 100 * self.days.index(key[-10:])
            return Answer({"data": {"card": [
                {"id": offset + b["order"], "result": {"round": b["round"], "time": b["time"]},
                 **{side: {"id": "p-" + f["id"], "name": f["name"]} for side, f in zip(("fighter_a", "fighter_b"), self.corners(b))}}
                for b in self.bouts]}})
        bout = self.bouts[int(key) % 100 - 1]
        if rest == ["scorecards"]:
            return Answer({"data": {"cards": []}}) if bout["method"].startswith("Decision") else Answer({}, 404)
        lines = bout["stat_lines"]["totals" if rest == ["stats"] else "round_rows"]
        return Answer({"data": self.change(rest[0], int(key), self.rows(bout, deepcopy(lines)))})


def client(root, api, **more):
    more.setdefault("sleep", lambda s: None)
    return F.Client(KEY, api, root, today=date(2026, 12, 28), log=lambda t: None, **more)


def start(root, api, data=None, **more):
    results = {Path("ufc_335_official_results.json"): deepcopy(UFC335),
               Path("ufc_900_official_results.json"): data or pending_copy()}
    c = client(root, api, **more)
    return c, *F.run(c, results, log=lambda t: None)


def test_missing_stats_are_filled_with_the_right_fighters_numbers(tmp_path):
    api = FakeApi()
    waits = []
    c, report, candidates = start(tmp_path, api, sleep=waits.append)
    assert report["control"]["share"] == 1 and report["stopped"] is None
    assert report["cards"] == [{"card": "ufc-900", "filled": 13, "of": 13, "left_out": []}]
    (event,) = candidates[Path("ufc_900_official_results.json")]["events"]
    for got, known in zip(event["bouts"], UFC335["events"][0]["bouts"], strict=True):
        for part, key in (("totals", ("fighter_id",)), ("round_rows", ("source_fighter_id", "round_number"))):
            left, right = ({tuple(r[k] for k in key): [r[f] for f in F.STATS] for r in b["stat_lines"][part]} for b in (got, known))
            assert left == right
        assert all("distance_attempted" in r for r in got["stat_lines"]["round_rows"])   # the round panel needs it
    assert event["stats"] != "pending" and event["stats_source"]["name"] == "UFCalendar"
    assert c.used == len(api.calls) < 60 and set(waits) == {6.5} and len(waits) == c.used - 1
    assert not any(KEY in p.read_text() for p in tmp_path.rglob("*.json"))
    assert "stat_lines" not in pending_copy()["events"][0]["bouts"][0]


def test_a_source_that_disagrees_is_not_used(tmp_path):
    api = FakeApi()

    # Self-consistent, but one more takedown attempt in every round than UPSET's reviewed numbers.
    api.change = lambda kind, key, rows: [
        {**r, "takedowns_attempted": r["takedowns_attempted"] + (3 if kind == "stats" else 1)} for r in rows]
    _, report, candidates = start(tmp_path, api)
    assert report["control"]["share"] < F.AGREEMENT and "matched" in report["stopped"]
    assert candidates == {} and len(api.calls) == 6          # listing, one card, two fights


@pytest.mark.parametrize("change,reason", [
    (lambda kind, rows: rows if kind == "stats" else [{**rows[0], "knockdowns": rows[0]["knockdowns"] + 1}, *rows[1:]], "add up"),
    (lambda kind, rows: rows if kind == "stats" else rows[:-1], "round is missing"),
    (lambda kind, rows: [{**r, "control_time_sec": None} for r in rows], "number is missing"),
    (lambda kind, rows: rows[:1] if kind == "stats" else rows, "missing a fighter"),
    (lambda kind, rows: [{**r, "fighter_id": "someone-else"} for r in rows], "don't fit"),
])
def test_a_fight_that_does_not_add_up_is_left_out(tmp_path, change, reason):
    api = FakeApi()
    api.change = lambda kind, key, rows: change(kind, rows) if key == 111 else rows
    _, report, candidates = start(tmp_path, api)
    (card,) = report["cards"]
    assert card["filled"] == 12 and reason in card["left_out"][0]["reason"]
    bouts = candidates[Path("ufc_900_official_results.json")]["events"][0]["bouts"]
    assert ["stat_lines" in b for b in bouts].count(False) == 1 and "stat_lines" not in bouts[10]


def test_a_different_result_or_name_is_left_out(tmp_path):
    data = pending_copy()
    data["events"][0]["bouts"][3]["time"] = "4:11"
    for side in data["events"][0]["bouts"][5]["fighters"]:
        side["name"] += " Somebody"
    _, report, _ = start(tmp_path, FakeApi(), data)
    assert [("ours is" in x["reason"], "not found" in x["reason"]) for x in report["cards"][0]["left_out"]] == [(True, False), (False, True)]


def test_one_different_spelling_still_lands_on_the_right_fighter(tmp_path):
    data = pending_copy()
    bout, known = data["events"][0]["bouts"][9], UFC335["events"][0]["bouts"][9]
    bout["fighters"][1]["name"] = "J. Gordon"
    _, report, candidates = start(tmp_path, FakeApi(), data)
    assert report["cards"][0]["left_out"] == []
    got = candidates[Path("ufc_900_official_results.json")]["events"][0]["bouts"][9]["stat_lines"]["totals"]
    assert [(t["fighter_id"], t["sig_strikes_landed"]) for t in got] == [
        (t["fighter_id"], t["sig_strikes_landed"]) for t in known["stat_lines"]["totals"]]


def test_a_dropped_connection_resumes_without_asking_twice(tmp_path):
    api = FakeApi()
    api.fail_after = 20
    _, report, candidates = start(tmp_path, api)
    assert "OSError" in report["stopped"] and KEY not in report["stopped"]
    assert 0 < report["cards"][0]["filled"] < 13 and candidates
    api.fail_after = None
    c, report, _ = start(tmp_path, api)
    assert report["stopped"] is None and report["cards"][0]["filled"] == 13
    assert len(api.calls) == len(set(api.calls)) == c.used


def test_limits_and_a_bad_key(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "MONTHLY", 12)
    c, report, _ = start(tmp_path / "cap", FakeApi())
    assert c.used == 12 and "used up" in report["stopped"]
    waits, answers = [], iter([Answer({"error": {"code": "rate_limited"}}, 429), Answer({"data": [1]})])
    c = client(tmp_path / "wait", lambda *a, **k: next(answers), sleep=waits.append)
    assert c.fetch("events")["data"] == [1] and waits[0] == 60 and c.used == 1
    for name, answer, words in (("quota", Answer({"error": {"code": "quota_exceeded"}}, 429), "used up"),
                                ("key", Answer({"error": {"code": "unauthorized"}}, 401), "accept the key"),
                                ("tier", Answer({"error": {"code": "tier_required"}}, 403), "tier_required")):
        with pytest.raises(F.Stop, match=words):
            client(tmp_path / name, lambda *a, answer=answer, **k: answer).fetch("events")
        assert not (tmp_path / name / "events.json").exists()


@pytest.mark.skipif(not DATABASE.exists(), reason="needs the local database")
def test_candidates_pass_the_sites_own_loader_and_never_overwrite(tmp_path):
    _, report, candidates = start(tmp_path / "raw", FakeApi())
    out = F.write_candidates(candidates, report, DATABASE, tmp_path / "out")
    assert sorted(p.name for p in out.iterdir()) == ["report.json", "ufc_900_official_results.json"]
    with pytest.raises(ValueError, match="new output"):
        F.write_candidates(candidates, report, DATABASE, out)


def test_nothing_is_asked_when_nothing_is_missing(tmp_path):
    api = FakeApi()
    report, candidates = F.run(client(tmp_path, api), {Path("a"): deepcopy(UFC335)})
    assert not api.calls and not candidates and report["stopped"] is None


def test_the_key_goes_only_into_env(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("CITO_API_KEY=keep-me")
    assert F.add_key(env, lambda prompt: f"  {KEY}\n") == KEY
    assert env.read_text() == f"CITO_API_KEY=keep-me\nUFCALENDAR_API_KEY={KEY}\n"
    assert KEY not in capsys.readouterr().out and env.stat().st_mode & 0o077 == 0
    with pytest.raises(SystemExit, match="already"):
        F.add_key(env, lambda prompt: KEY + "x")
    with pytest.raises(SystemExit, match="look like a key"):
        F.add_key(tmp_path / "other", lambda prompt: "my key")
    assert not (tmp_path / "other").exists()


# ---------------------------------------------------------------- Cito originals

def cito(slug, stats=True):
    bout = {"id": 1, "eventSlug": slug, "status": "completed"}
    return {"": {"event": {"slug": slug}}, "/bouts": [bout],
            "/stats": {"bouts": [bout], "boutStats": [{"boutId": 1}, {"boutId": 1}] if stats else [], "roundStats": [{"boutId": 1}]}}


def test_cito_cards_are_saved_inside_the_window_only_once(tmp_path):
    cards = S.recent_cards("data/mappings", date(2026, 12, 28))
    assert cards == [("2026-12-05", "ufc-fight-night-december-05-2026"), ("2026-12-12", "ufc-335")]
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        slug, _, kind = url.split("/events/")[1].partition("/")
        if slug == "ufc-335":
            return Answer({"success": False, "error": {"code": "HISTORY_WINDOW_EXCEEDED", "type": "x"}}, 403)
        return Answer({"success": True, "data": cito(slug)["/" + kind if kind else ""]})
    quiet = {"sleep": lambda s: None, "log": lambda t: None}
    report = S.save(cards, tmp_path, KEY, get, **quiet)
    assert report == [("ufc-fight-night-december-05-2026", "saved"), ("ufc-335", "too old for the Free plan")]
    assert len(calls) == 4
    assert S.save(cards[:1], tmp_path, KEY, get, **quiet) == [(cards[0][1], "already saved")] and len(calls) == 4


def test_early_cito_numbers_are_fetched_again_once_they_settle(tmp_path):
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        slug, _, kind = url.split("/events/")[1].partition("/")
        return Answer({"success": True, "data": cito(slug)["/" + kind if kind else ""]})
    today = datetime.now(timezone.utc).date()
    card = (today.isoformat(), "ufc-1")
    quiet = {"sleep": lambda s: None, "log": lambda t: None}
    assert S.save([card], tmp_path, KEY, get, today=today, **quiet) == [("ufc-1", "saved")]
    assert S.save([card], tmp_path, KEY, get, today=today + S.timedelta(days=9), **quiet) == [("ufc-1", "already saved")]
    assert S.save([card], tmp_path, KEY, get, today=today + S.timedelta(days=10), **quiet) == [("ufc-1", "saved")]
    assert (tmp_path / "ufc-1.early-1/stats.json").exists() and len(calls) == 6


def test_cito_stats_that_are_not_finished_are_asked_for_again(tmp_path):
    ready = [False]

    def get(url, **kwargs):
        slug, _, kind = url.split("/events/")[1].partition("/")
        return Answer({"success": True, "data": cito(slug, ready[0])["/" + kind if kind else ""]})
    quiet = {"sleep": lambda s: None, "log": lambda t: None}
    assert "retry" in S.save([("2026-12-05", "ufc-1")], tmp_path, KEY, get, **quiet)[0][1]
    ready[0] = True
    assert S.save([("2026-12-05", "ufc-1")], tmp_path, KEY, get, **quiet) == [("ufc-1", "saved")]
    assert (tmp_path / "ufc-1.incomplete-1/stats.json").exists()


# ---------------------------------------------------------------- corrected numbers

CARD = Path("data/raw/cito_cards/ufc-335")


@pytest.mark.skipif(not CARD.exists(), reason="needs the saved Cito card")
def test_corrected_stats_change_only_the_numbers():
    from upset.data.refresh_stat_lines import refresh
    before = deepcopy(UFC335)
    hill = next(b for b in before["events"][0]["bouts"] if b["fighters"][0]["name"] == "Angela Hill")
    hill["stat_lines"]["totals"][0]["sig_strikes_landed"] = 89        # the count published the night of the card
    after, changes = refresh(before, CARD)
    assert ("Angela Hill vs Shanelle Dyer", "Angela Hill", "sig_strikes_landed", 89, 97) in changes
    for old, new in zip(before["events"][0]["bouts"], after["events"][0]["bouts"], strict=True):
        assert {k: v for k, v in old.items() if k != "stat_lines"} == {k: v for k, v in new.items() if k != "stat_lines"}
        assert [t["fighter_id"] for t in new["stat_lines"]["totals"]] == [f["id"] for f in new["fighters"]]
    assert refresh(after, CARD)[1] == []
    wrong = deepcopy(UFC335)
    wrong["events"][0]["bouts"][0]["time"] = "4:59"
    with pytest.raises(ValueError, match="differs from the reviewed"):
        refresh(wrong, CARD)
