#!/bin/zsh
# After a fight weekend: official results, graded picks, the next card and the latest odds, in one go.
# Needs the Cito key in .env. Ratings and fight stats still come from the reviewed full refresh.
set -euo pipefail
cd "$(cd -- "$(dirname -- "$0")" && pwd)"
print "Updating UPSET: results, picks, next card, odds..."
.venv/bin/python -m upset.data.quick_update "$@"
# Cito's Free plan forgets a card after 30 days, so keep its full stats now.
.venv/bin/python -m upset.data.save_card_stats || print "Card stats were not saved. Run this again within 30 days of the card."
print "\nRestart UPSET to see the changes (close its window, then open Start UPSET.command)."
