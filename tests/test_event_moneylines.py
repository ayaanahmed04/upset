from upset.data.upcoming_market import attach_published_moneylines


def test_published_prices_follow_display_order_with_or_without_fighter_ids():
    event = {"slug": "ufc-335", "date": "2026-12-12", "starts_at": "2026-12-12T22:00:00Z",
             "bouts": [{"fighters": [{"name": "Chris Ewert", "id": None}, {"name": "Damian Pinas", "id": "pinas"}],
                        "forecast": {"status": "unavailable"}},
                       {"fighters": [{"name": "Chris Ewert"}, {"name": "Late Replacement"}]}]}
    offer = {"date": event["date"], "published_at": "2026-12-12T18:00:00Z", "book": "DraftKings",
             "source_url": "https://example.com/published-prices",
             "bouts": [{"fighters": ["Damian Pinas", "Chris Ewert"], "american": [-1000, 650]}]}
    sources = {event["slug"]: offer}

    updated = attach_published_moneylines(event, sources)

    assert updated["market_source"]["published_at"] == offer["published_at"]
    assert updated["bouts"][0]["market"] == {"book": "DraftKings", "american": ["+650", "-1000"]}
    assert updated["bouts"][0]["forecast"] == {"status": "unavailable"}
    assert "market" not in updated["bouts"][1]
    assert "market" not in event["bouts"][0]
    assert attach_published_moneylines({**event, "slug": "different-card"}, sources)["bouts"] == event["bouts"]
    assert attach_published_moneylines({**event, "date": "2026-12-19"}, sources)["bouts"] == event["bouts"]

    offer["published_at"] = event["starts_at"]
    assert attach_published_moneylines(event, sources) is event
