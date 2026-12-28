from upset.data.viewer_events import ROUND_FIELDS, SCHEDULE, events_index, paired_rounds


def test_recent_official_cards_join_completed_cards_in_date_order():
    def card(slug, day, status, **extra):
        return {"slug": slug, "date": day, "status": status, "bouts": [], **extra}

    paired = card("nov-7", "2026-11-07", "archived")
    gane = card("ufc-334", "2026-11-14", "results_only", kind="recent", reviewed_bouts=13)
    qatar = card("qatar", "2026-11-21", "results_only", kind="recent", reviewed_bouts=11, pending_bouts=1)
    first = card("ufc-1", "1993-11-12", "results_only")
    official = {event["slug"]: event for event in (first, gane, qatar)}
    result = events_index({paired["slug"]: paired}, official)

    assert [event["slug"] for event in result["archived"]] == ["qatar", "ufc-334", "nov-7"]
    assert result["archived"][0]["pending_bouts"] == 1
    assert result["archived"][1]["reviewed_bouts"] == 13
    assert [event["slug"] for event in result["historical"]] == ["ufc-1"]
    assert result["scheduled"]["slug"] == SCHEDULE["slug"]
    assert all("bouts" not in event for event in result["archived"] + result["historical"])
    assert all("bouts" in event for event in official.values())


def test_completed_schedule_is_not_advertised_and_paired_card_takes_precedence():
    slug = SCHEDULE["slug"]
    official = {slug: {"slug": slug, "date": SCHEDULE["date"], "kind": "recent", "status": "results_only"}}
    assert events_index({}, official)["scheduled"] is None
    paired = {slug: {"slug": slug, "date": SCHEDULE["date"], "status": "archived"}}
    assert events_index(paired, official)["archived"] == [paired[slug]]


def test_rounds_are_aligned_to_fighter_identity_and_totals():
    fight = {"source_fighter_1_id": "provider-a", "source_fighter_2_id": "provider-b",
             "upset_fighter_1_id": "a", "upset_fighter_2_id": "b", "result_round": 1}
    first = dict.fromkeys(ROUND_FIELDS, 0) | {"sig_strikes_landed": 7, "sig_strikes_attempted": 10}
    second = dict.fromkeys(ROUND_FIELDS, 0) | {"sig_strikes_landed": 9, "sig_strikes_attempted": 11}
    a = {**first, "round_number": 1, "source_fighter_id": "provider-a", "upset_fighter_id": "a"}
    b = {**second, "round_number": 1, "source_fighter_id": "provider-b", "upset_fighter_id": "b"}
    assert paired_rounds(fight, [b, a], [first, second]) == [{"round": 1, "stats": [first, second]}]
    assert paired_rounds(fight, [a], [first, second]) == []
    assert paired_rounds(fight, [a, {**b, "upset_fighter_id": "a"}], [first, second]) == []
    assert paired_rounds(fight, [a, b], [{**first, "sig_strikes_landed": 6}, second]) == []
