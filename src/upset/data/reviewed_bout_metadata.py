"""Evidence-backed research metadata overlays; frozen source rows stay intact.

Title designations were reviewed October 6, 2026 UTC against official UFC evidence.
Five scheduled/observed rounds alone never establish a title fight.
"""

TITLE_SOURCE = "https://www.ufc.com/news/ufc-328-official-scorecards-chimaev-vs-strickland-judges"

REVIEWED_TITLE_BOUTS = {
    ("cito", "70f1621080b3435c"): {
        "event_date": "2026-05-09",
        "fighter_ids": frozenset(("78da7aae-3d1c-4b1e-9ce3-e91bccccf7b6",
                                  "59b863b8-106c-40e8-93cd-270d7194ecb6")),
        "division": "Middleweight",
        "source_url": TITLE_SOURCE,
        "event": "UFC 328",
    },
    ("cito", "c85b530861145935"): {
        "event_date": "2026-05-09",
        "fighter_ids": frozenset(("b43fda44-3d56-40d4-bb1b-1644586119fb",
                                  "45505fe3-2b68-42cc-8a29-8c71b5280f07")),
        "division": "Flyweight",
        "source_url": TITLE_SOURCE,
        "event": "UFC 328",
    },
    ("cito", "5727d5be8c373346"): {
        "event_date": "2026-06-14",
        "fighter_ids": frozenset(("c99a0733-de10-41a0-9e32-c0df4f214cef",
                                  "bb826765-47c1-4238-9c17-f77e59518192")),
        "division": "Heavyweight",
        "source_url": "https://www.ufc.com/news/official-weigh-results-ufc-freedom-250",
        "event": "UFC Freedom 250",
    },
    ("cito", "7208e40818401e88"): {
        "event_date": "2026-06-14",
        "fighter_ids": frozenset(("678d50b2-742c-44e4-b833-d560794ba84c",
                                  "7a1b1eb6-1471-4f85-987c-d77c340947eb")),
        "division": "Lightweight",
        "source_url": "https://www.ufc.com/news/official-weigh-results-ufc-freedom-250",
        "event": "UFC Freedom 250",
    },
}


def reviewed_title_evidence(fight):
    entry = REVIEWED_TITLE_BOUTS.get((fight["source"], fight["source_bout_id"]))
    if entry is None:
        return None
    if (fight["event_date"] != entry["event_date"]
            or frozenset((fight["upset_fighter_1_id"], fight["upset_fighter_2_id"])) != entry["fighter_ids"]
            or fight.get("weight_class") not in (entry["division"], f"UFC {entry['division']} Title Bout")):
        raise ValueError("Reviewed title-bout metadata does not match this dated matchup.")
    return {"source_url": entry["source_url"], "reviewed_at": "2026-10-06",
            "reason": f"Official {entry['event']} evidence identifies this championship bout."}


# UFCStats uses the same Draw/NC marker for both results. These four
# ambiguous method labels were checked against the dated UFC results.
REVIEWED_RESULT_TYPES = {
    "821960adf5bfa15c": ("2023-10-21", "nc", "https://www.ufc.com/event/ufc-294"),
    "6390c8e74630473e": ("2025-10-25", "nc", "https://www.ufc.com/event/ufc-321"),
    "db8df615610f3632": ("1995-04-07", "draw", "https://www.ufc.com/event/ufc-5"),
    "640d52630f4f8a61": ("2023-04-22", "nc", "https://www.ufc.com/athlete/jared-gordon"),
}

# The remaining "Could Not Continue" and "Other" results, typed on December 28, 2026 from the saved Cito
# cards, which record a no contest (or a draw) for both fighters in every one of these bouts.
SECOND_SOURCE_RESULT_TYPES = {
    ("kaggle_ufc_1994_2026", "3932f8e9a74f3d11"): ("1995-09-08", "draw"),  # Ken Shamrock vs Oleg Taktarov
    ("kaggle_ufc_1994_2026", "2aa175f3ebffcdf2"): ("2005-10-07", "nc"),  # Alessio Sakara vs Ron Faircloth
    ("kaggle_ufc_1994_2026", "53343bd123bcf651"): ("2007-06-23", "nc"),  # Gray Maynard vs Rob Emerson
    ("kaggle_ufc_1994_2026", "7e27d9f37c217b63"): ("2012-08-04", "nc"),  # Phil Davis vs Wagner Prado
    ("kaggle_ufc_1994_2026", "7601245171a28da1"): ("2013-01-19", "nc"),  # Iuri Alcantara vs Pedro Nobre
    ("kaggle_ufc_1994_2026", "6b30fe49b6df63de"): ("2013-08-28", "nc"),  # Roger Bowling vs Abel Trujillo
    ("kaggle_ufc_1994_2026", "b25662d83e6d4c3b"): ("2013-10-26", "nc"),  # Ross Pearson vs Melvin Guillard
    ("kaggle_ufc_1994_2026", "ceac6997d22f2f3b"): ("2014-04-11", "nc"),  # Rani Yahya vs Johnny Bedford
    ("kaggle_ufc_1994_2026", "da3210cd829fceb7"): ("2014-12-12", "nc"),  # KJ Noons vs Daron Cruickshank
    ("kaggle_ufc_1994_2026", "28255055879685bc"): ("2015-02-28", "nc"),  # Roman Salazar vs Norifumi Yamamoto
    ("kaggle_ufc_1994_2026", "633fbb0894c002d2"): ("2015-12-10", "nc"),  # Antonio Carlos Junior vs Kevin Casey
    ("kaggle_ufc_1994_2026", "b2857e799319f931"): ("2015-12-19", "nc"),  # Cole Miller vs Jim Alers
    ("kaggle_ufc_1994_2026", "9d4b2767f6630fc9"): ("2016-12-30", "nc"),  # Alex Oliveira vs Tim Means
    ("kaggle_ufc_1994_2026", "6fe9729cee57c680"): ("2017-05-13", "nc"),  # Eddie Alvarez vs Dustin Poirier
    ("kaggle_ufc_1994_2026", "8ae79d7967681db8"): ("2019-09-14", "nc"),  # Todd Duffee vs Jeff Hughes
    ("kaggle_ufc_1994_2026", "62acea88e628c3ca"): ("2019-09-21", "nc"),  # Yair Rodriguez vs Jeremy Stephens
    ("kaggle_ufc_1994_2026", "2c13b938e0f8190b"): ("2021-03-13", "nc"),  # Leon Edwards vs Belal Muhammad
    ("kaggle_ufc_1994_2026", "dc48627a5f2daba9"): ("2021-03-13", "nc"),  # Eryk Anders vs Darren Stewart
    ("kaggle_ufc_1994_2026", "9cdfcd164b48f55e"): ("2021-06-05", "nc"),  # Alan Patrick vs Mason Jones
    ("kaggle_ufc_1994_2026", "4622ec182e7fed6b"): ("2021-06-26", "nc"),  # Andre Fili vs Daniel Pineda
    ("kaggle_ufc_1994_2026", "39dccca8e8083072"): ("2022-07-02", "nc"),  # Pedro Munhoz vs Sean O'Malley
    ("kaggle_ufc_1994_2026", "96eaf07b34538b8b"): ("2023-06-10", "nc"),  # Nassourdine Imavov vs Chris Curtis
    ("kaggle_ufc_1994_2026", "2874ea5d2f783e23"): ("2023-06-24", "nc"),  # Austen Lane vs Justin Tafa
    ("kaggle_ufc_1994_2026", "0d1af8c6a5793185"): ("2023-10-21", "nc"),  # Javid Basharat vs Victor Henry
    ("kaggle_ufc_1994_2026", "415ea2520b7ba720"): ("2024-02-03", "nc"),  # Aliaskhab Khizriev vs Makhmud Muradov
    ("kaggle_ufc_1994_2026", "6cd542650d886c22"): ("2024-02-10", "nc"),  # Daniel Marcos vs Aoriqileng
    ("kaggle_ufc_1994_2026", "a7fd9da657bbce8e"): ("2024-03-16", "nc"),  # Bryan Battle vs Ange Loosa
    ("kaggle_ufc_1994_2026", "46fa8e79fe8a9539"): ("2024-07-13", "nc"),  # Abdul Razak Alhassan vs Cody Brundage
    ("kaggle_ufc_1994_2026", "d822ebc7dbc6c259"): ("2025-09-13", "nc"),  # Zach Reese vs Sedriques Dumas
    ("cito", "7e8749cbf32ef1f8"): ("2026-05-30", "nc"),  # Sumudaerji vs Alex Perez
}


def result_type(fight):
    result = fight.get("reviewed_result") or fight
    explicit = result.get("outcome")
    method = (result.get("result_method") or "").casefold()
    if explicit == "draw" or ("draw" in method and "nc" not in method and "/" not in method):
        return "draw", None
    if explicit in ("no_contest", "nc") or method in ("no contest", "overturned"):
        return "nc", None
    if method.startswith("decision"):
        return "draw", None
    if fight["source"] == "kaggle_ufc_1994_2026":
        reviewed = REVIEWED_RESULT_TYPES.get(fight["source_bout_id"])
        if reviewed and reviewed[0] == fight["event_date"]:
            return reviewed[1], reviewed[2]
    second = SECOND_SOURCE_RESULT_TYPES.get((fight["source"], fight["source_bout_id"]))
    if second and second[0] == fight["event_date"]:
        return second[1], None
    return "other", None
