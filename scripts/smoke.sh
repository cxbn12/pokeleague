#!/usr/bin/env bash
# Smoke test of a running stack, through nginx as a user would reach it.
#   docker compose up -d && scripts/smoke.sh            (default http://localhost:8080)
#   BASE=http://localhost:9090 scripts/smoke.sh
# Needs curl and python3 (for JSON checks). Exits non-zero on the first failure.
set -euo pipefail
BASE="${BASE:-http://localhost:8080}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TEAM="$(cat "$ROOT/season1-team.json")"
pass=0

check() {  # check "<name>" <python expression over d> <curl args...>
  local name="$1" expr="$2"; shift 2
  local body
  body="$(curl -fsS --max-time 60 "$@")" || { echo "FAIL  $name (HTTP error)"; exit 1; }
  if BODY="$body" python3 -c "import json,os,sys; d=json.loads(os.environ['BODY']); sys.exit(0 if ($expr) else 1)"; then
    echo "ok    $name"; pass=$((pass + 1))
  else
    echo "FAIL  $name"; echo "$body" | head -c 400; echo; exit 1
  fi
}

echo "smoke test against $BASE"
for i in $(seq 1 60); do curl -fsS --max-time 2 "$BASE/api/health" >/dev/null 2>&1 && break; sleep 1; done

curl -fsS "$BASE/" | grep -q '<div id="root">' && { echo "ok    app page"; pass=$((pass + 1)); } || { echo "FAIL  app page"; exit 1; }
curl -fsS "$BASE/pokemon/garchomp" | grep -q '<div id="root">' && { echo "ok    deep link"; pass=$((pass + 1)); } || { echo "FAIL  deep link"; exit 1; }
check "health" "d['status'] == 'ok' and 's1' in d['seasons']" "$BASE/api/health"
check "search: faster eligible Ground types" \
  "d['total'] > 0 and all('ground' in p['types'] and p['stats']['spe'] >= 90 and p['eligible'] for p in d['items'])" \
  "$BASE/api/pokemon?type=ground&min_speed=90&eligible=true"
check "related: like Garchomp but faster" \
  "d['items'] and all(p['stats']['spe'] > 102 for p in d['items'])" "$BASE/api/pokemon/garchomp/related?but=faster"
check "validate: S1 team is legal" "d['legal']" \
  -X POST -H 'content-type: application/json' -d "{\"team\": $TEAM}" "$BASE/api/teams/validate"
check "validate: S1 team breaks the s2-cap0 cap" "not d['legal'] and 'BST_CAP' in [v['code'] for v in d['violations']]" \
  -X POST -H 'content-type: application/json' -d "{\"team\": $TEAM, \"season_id\": \"s2-cap0\"}" "$BASE/api/teams/validate"
check "recommend: S1 default" "d['status'] == 'ok' and d['validation']['legal'] and len(d['team']['team']) == 6" \
  -X POST -H 'content-type: application/json' -d '{}' "$BASE/api/recommend"
check "recommend: s2-cap0 in 5 s, nobody over 550" \
  "d['status'] == 'ok' and d['validation']['legal'] and d['validation']['cap_counts'][0]['count'] == 0" \
  -X POST -H 'content-type: application/json' -d '{"season_id": "s2-cap0", "budget_s": 5}' "$BASE/api/recommend"
check "battle with explanation" "d['summary'] and d['events'][-1]['kind'] == 'WIN'" \
  -X POST -H 'content-type: application/json' -d "{\"team\": $TEAM, \"opponent_id\": \"holdout/gen-bulky-2\"}" "$BASE/api/battles"

job="$(curl -fsS -X POST -H 'content-type: application/json' -d "{\"team\": $TEAM, \"games\": 10}" "$BASE/api/league-runs")"
id="$(BODY="$job" python3 -c "import json,os; print(json.loads(os.environ['BODY'])['job_id'])")"
for i in $(seq 1 60); do
  status="$(curl -fsS "$BASE/api/league-runs/$id" | python3 -c "import json,sys; print(json.load(sys.stdin)['status'])")"
  [[ "$status" == done || "$status" == failed ]] && break; sleep 0.5
done
check "league run finishes" "d['status'] == 'done' and len(d['result']['per_opponent']) == 6" "$BASE/api/league-runs/$id"

echo "all $pass checks passed"
