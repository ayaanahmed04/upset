"""Save Cito's full stats for recent UFC cards before they age out of the plan.

    .venv/bin/python -m upset.data.save_card_stats

Cito's Free plan only returns the last 30 days. UFC 334 and November 21, 2026 aged out before anyone saved their
strikes and takedowns, so "Update UPSET.command" now runs this every time. It asks for three responses per card
(event, bouts, stats) and keeps them unchanged in data/raw/cito_cards/<card>/.

The first numbers after a card get corrected. On December 28, 11 of 12 December 5 fights differed from the copy taken
three days after the card (Adesanya: 99 significant strikes, later 114). So a card saved in its first 10 days is
fetched once more when it is older than that, and the early copy is kept beside it. It changes nothing on the site.
"""

import argparse
import json
import os
import time
from datetime import date, timedelta
from pathlib import Path

from upset.data.collect_cito_card import collect_card

WINDOW_DAYS = 30
SETTLED_DAYS = 10
ROOT = Path("data/raw/cito_cards")
MAPPINGS = Path("data/mappings")


def recent_cards(mappings, today):
    """Completed cards still inside the window, oldest first because those expire first."""
    first = (today - timedelta(days=WINDOW_DAYS)).isoformat()
    events = [json.loads(p.read_text())["events"][0] for p in Path(mappings).glob("*_official_results.json")]
    return sorted((e["date"], e["slug"]) for e in events if first <= e["date"] <= today.isoformat())


def complete(folder):
    """Every finished bout needs a total for both fighters, and rounds."""
    data = json.loads((folder / "stats.json").read_text())["response"]["data"]
    done = {str(b["id"]) for b in data["bouts"] if b.get("status") == "completed" and not b.get("isCancelled")}
    totals = [str(r["boutId"]) for r in data["boutStats"]]
    return bool(done) and all(totals.count(b) == 2 for b in done) and done <= {str(r["boutId"]) for r in data["roundStats"]}


def is_early(folder, day, today):
    """Saved before the numbers settled, and old enough now to ask for the corrected ones."""
    seen = date.fromisoformat(json.loads((folder / "stats.json").read_text())["observed_at_utc"][:10])
    settled = date.fromisoformat(day) + timedelta(days=SETTLED_DAYS)
    return seen < settled <= today


def set_aside(folder, why="incomplete"):
    """Keep a save, but out of the way so the next run asks again."""
    n = 1
    while (target := folder.with_name(f"{folder.name}.{why}-{n}")).exists():
        n += 1
    folder.rename(target)


def save(cards, root, key, get, *, today=None, delay=7.0, sleep=time.sleep, log=print):
    report, asked = [], False
    for day, slug in cards:
        folder = Path(root) / slug
        if (folder / "manifest.json").exists():
            if not is_early(folder, day, today or date.today()):
                report.append((slug, "already saved"))
                continue
            set_aside(folder, "early")
        if asked:
            sleep(delay)
        asked = True
        log(f"Cito: {slug} ({day})...")
        try:
            collect_card(slug, folder, key, get, delay=delay, sleep=sleep)
        except (OSError, ValueError) as error:
            reason = str(error).replace(key, "[key]")
            report.append((slug, "too old for the Free plan" if "HISTORY_WINDOW" in reason else "not saved: " + reason))
            continue
        if complete(folder):
            report.append((slug, "saved"))
        else:
            set_aside(folder)
            report.append((slug, "stats not finished yet, will retry next time"))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    import requests
    from dotenv import load_dotenv
    load_dotenv(Path(".env"))
    key = os.getenv("CITO_API_KEY")
    if not key:
        raise SystemExit("CITO_API_KEY is missing from .env, so no Cito stats were saved.")
    report = save(recent_cards(MAPPINGS, date.today()), args.root, key, requests.get)
    print("\nCito stats:" + "".join(f"\n  {slug}: {what}" for slug, what in report) if report else "Cito stats: no recent cards.")


if __name__ == "__main__":
    main()
