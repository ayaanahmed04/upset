#!/bin/zsh
# Fills in fight stats missing from recent cards. Keys are read from .env. It only adds new folders under data/,
# so the site stays as it is until the numbers are reviewed. Safe to open again: it carries on where it stopped.
set -uo pipefail
cd "$(cd -- "$(dirname -- "$0")" && pwd)"
print "Getting missing fight stats. Leave this window open.\n"
.venv/bin/python -m upset.data.save_card_stats || print "Cito step skipped."
print ""
.venv/bin/python -m upset.data.ufcalendar_fill
print "\nYou can close this window."
