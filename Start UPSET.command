#!/bin/zsh
# Start one verified local release. Snapshots are paired with their exact database.
set -euo pipefail
task_root="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "$task_root"
task_port="${UPSET_PORT:-8768}"
task_bind_host="${UPSET_BIND_HOST:-127.0.0.1}"
task_rating_version="${UPSET_RATING_VERSION:-v5}"
task_roster="data/roster/roster.json"
task_historical=()
task_professional=()
task_event_names=()
task_release="${UPSET_DATA_RELEASE:-nov10-coverage}"
case "$task_release" in
  nov10-coverage|nov10-records|nov10-history|nov10-backfill)
    task_review_version="v2"
    task_history_version="v1"
    if [[ "$task_release" == "nov10-coverage" ]]; then
      task_review_version="v3"
      task_history_version="v2"
    fi
    task_rating_suffix="2026_11_10_reviewed_$task_review_version"
    task_rating_top_suffix="$task_rating_suffix"
    task_striking="data/processed/experimental_striking_preview_$task_rating_suffix"
    task_archive="data/processed/cito_current_$task_rating_suffix"
    task_database="data/processed/research_$task_rating_suffix/upset.sqlite"
    task_roster="data/roster/roster_2026_12_30_v1.json"
    if [[ "$task_release" != "nov10-backfill" ]]; then
      task_historical=(--historical-results "data/processed/ufc1_results_2026_11_10_$task_history_version")
    fi
    if [[ "$task_release" == "nov10-coverage" ]]; then
      task_event_names=(--event-names "data/processed/event_names_2026_11_10_v1"
        --fighter-aliases "data/processed/fighter_aliases_2026_11_10_v1"
        --provider-audit "data/processed/provider_audit_2026_11_10_v3"
        --market-odds "data/processed/market_odds_2026_11_10_v3"
        --market-archive "data/raw/ufc_market_odds_2026_11_10_v1/kaggle-odds.zip"
        --skill-profiles "data/published/skills/skills_2026_11_12.json"
        --round-profiles "data/published/rounds/rounds_2026_11_14_v3"
        --insights "data/published/insights/insights_2026_11_16_v1")
      if [[ "${UPSET_PROFILE_POWER:-1}" == "1" ]]; then
        task_event_names+=(--power-finishes "data/processed/power_finishes_2026_11_19_v2")
      fi
    fi
    if [[ "$task_release" == "nov10-coverage" || "$task_release" == "nov10-records" ]]; then
      task_professional=(--professional-records "data/roster/pro_records_2026_11_10_$task_history_version.json")
    fi
    ;;
  nov10)
    task_rating_suffix="2026_11_10_reviewed_v1"
    task_rating_top_suffix="$task_rating_suffix"
    task_striking="data/processed/experimental_striking_preview_2026_11_10_reviewed_v1"
    task_archive="data/processed/cito_current_2026_11_10_reviewed_v1"
    task_database="data/processed/research_2026_11_10_reviewed_v1/upset.sqlite"
    ;;
  nov08)
    task_rating_suffix="2026_11_08_reviewed_v1"
    task_rating_top_suffix="$task_rating_suffix"
    task_striking="data/processed/experimental_striking_preview_2026_11_08_reviewed_v1"
    task_archive="data/processed/cito_current_2026_11_08_reviewed_v1"
    task_database="data/processed/research_2026_11_08_reviewed_v1/upset.sqlite"
    ;;
  nov06)
    task_rating_suffix="2026_11_05_backfill_v1"
    task_rating_top_suffix="2026_11_06_backfill_v2"
    task_striking="data/processed/experimental_striking_preview_2026_11_06_backfill_v1"
    task_archive="data/processed/cito_current_2026_11_05_backfill_v1"
    task_database="data/processed/research_2026_11_05_backfill_v1/upset.sqlite"
    ;;
  *) print 'UPSET_DATA_RELEASE must be nov10-coverage, nov10-records, nov10-history, nov10-backfill, nov10, nov08 or nov06.'; exit 1 ;;
esac

if [[ "$task_port" != <1-65535> ]]; then
  print 'UPSET_PORT must be a port from 1 to 65535.'
  exit 1
fi
if /usr/sbin/lsof -nP -iTCP:"$task_port" -sTCP:LISTEN >/dev/null 2>&1; then
  print "Port $task_port is already in use. If UPSET is running, open http://127.0.0.1:$task_port"
  print 'Stop that server before starting a second one.'
  exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
  print 'The UPSET Python environment is missing. See docs/OVERALL_RATING_2026_11_05.md.'
  exit 1
fi
case "$task_rating_version" in
  v5) task_rating="data/processed/overall_rating_v5_1_$task_rating_top_suffix" ;;
  v4) task_rating="data/processed/overall_rating_v4_$task_rating_top_suffix" ;;
  v3) task_rating="data/processed/overall_rating_v3_$task_rating_top_suffix" ;;
  v2) task_rating="data/processed/overall_rating_v2_$task_rating_suffix" ;;
  v1) task_rating="data/processed/overall_rating_$task_rating_suffix" ;;
  *) print 'UPSET_RATING_VERSION must be v5, v4, v3, v2 or v1.'; exit 1 ;;
esac
for task_file in "$task_rating/manifest.json" "$task_striking/manifest.json" "$task_database" "$task_archive/review.json" "$task_roster"; do
  if [[ ! -f "$task_file" ]]; then
    print "Verified UPSET release file is missing: $task_file"
    print 'See docs/RECOVERY_2026_11_06.md for the matching saved snapshots.'
    exit 1
  fi
done
# Update UPSET.command records the newest official-results folder and odds archive here.
if [[ "$task_release" == "nov10-coverage" && -f data/published/current.json ]]; then
  task_current_results="$(.venv/bin/python -c 'import json;print(json.load(open("data/published/current.json")).get("historical_results",""))')"
  task_current_odds="$(.venv/bin/python -c 'import json;print(json.load(open("data/published/current.json")).get("market_archive",""))')"
  [[ -n "$task_current_results" && -d "$task_current_results" ]] && task_historical=(--historical-results "$task_current_results")
  task_current_rating="$(.venv/bin/python -c 'import json;print(json.load(open("data/published/current.json")).get("rating_snapshot",""))')"
  if [[ "$task_rating_version" == "v5" && -n "$task_current_rating" && -d "$task_current_rating" ]]; then
    task_rating="$task_current_rating"
  fi
  task_current_insights="$(.venv/bin/python -c 'import json;print(json.load(open("data/published/current.json")).get("insights",""))')"
  if [[ -n "$task_current_insights" && -d "$task_current_insights" ]]; then
    task_swapped=()
    for task_arg in "${task_event_names[@]}"; do
      if [[ "$task_arg" == "data/published/insights/insights_2026_11_16_v1" ]]; then
        task_swapped+=("$task_current_insights")
      else
        task_swapped+=("$task_arg")
      fi
    done
    task_event_names=("${task_swapped[@]}")
  fi
  for task_feature in round_profiles skill_profiles; do
    task_current_feature="$(.venv/bin/python -c 'import json,sys;print(json.load(open("data/published/current.json")).get(sys.argv[1],""))' "$task_feature")"
    [[ -n "$task_current_feature" ]] || continue
    case "$task_feature" in
      round_profiles) task_old_feature="data/published/rounds/rounds_2026_11_14_v3" ;;
      skill_profiles) task_old_feature="data/published/skills/skills_2026_11_12.json" ;;
    esac
    task_swapped=()
    for task_arg in "${task_event_names[@]}"; do
      if [[ "$task_arg" == "$task_old_feature" ]]; then
        task_swapped+=("$task_current_feature")
      else
        task_swapped+=("$task_arg")
      fi
    done
    task_event_names=("${task_swapped[@]}")
  done
  if [[ -n "$task_current_odds" && -f "$task_current_odds" ]]; then
    task_swapped=()
    for task_arg in "${task_event_names[@]}"; do
      if [[ "$task_arg" == "data/raw/ufc_market_odds_2026_11_10_v1/kaggle-odds.zip" ]]; then
        task_swapped+=("$task_current_odds")
      else
        task_swapped+=("$task_arg")
      fi
    done
    task_event_names=("${task_swapped[@]}")
  fi
fi
task_forecast=()
if [[ "$task_release" == "nov10-coverage" && "$task_rating_version" == "v5" ]]; then
  task_adjustment="${UPSET_FORECAST_FOLDER:-data/processed/forecast_adjustment_2026_11_19_v1}"
  task_forecast=(--forecast-adjustment "$task_adjustment")
  if [[ "$task_adjustment" == "data/processed/forecast_adjustment_2026_11_19_v1" && "${UPSET_ROUND_MODEL:-1}" == "1" && -d data/processed/round_matchup_2026_11_19_v1 ]]; then
    task_forecast+=(--round-matchup data/processed/round_matchup_2026_11_19_v1)
  fi
  # Forecast 6.0 sits on top of 5.3. Set UPSET_FORECAST_VERSION=5.3 to go back.
  if [[ -z "${UPSET_FORECAST_FOLDER:-}" && "${UPSET_FORECAST_VERSION:-6.0}" == "6.0" && -f data/published/current.json ]]; then
    task_v6="$(.venv/bin/python -c 'import json;print(json.load(open("data/published/current.json")).get("forecast_v6",""))')"
    if [[ -n "$task_v6" && -d "$task_v6" ]]; then
      task_forecast+=(--forecast-v6 "$task_v6")
    fi
  fi
fi
if [[ -n "${UPSET_PORTRAIT_SOURCE:-}" ]]; then
  .venv/bin/python scripts/import_fighter_portraits.py --archive "$UPSET_PORTRAIT_SOURCE" \
    --database "$task_database" --registry "$task_archive/fighter_registry.json" --roster "$task_roster"
fi
# Light copies of any new portraits, so pages load quickly. The site still works without them.
.venv/bin/python scripts/make_web_portraits.py || print "Could not make the light portraits; using the full ones."
print "Starting local UPSET with Experimental $task_rating_version. Leave this window running."
exec /usr/bin/caffeinate -i .venv/bin/python -m upset.research_app \
  --database "$task_database" --design broadcast --roster "$task_roster" \
  --coverage-review "$task_archive" --rating-snapshot "$task_rating" \
  --striking-preview "$task_striking" "${task_historical[@]}" "${task_professional[@]}" "${task_event_names[@]}" "${task_forecast[@]}" --host "$task_bind_host" --port "$task_port"
