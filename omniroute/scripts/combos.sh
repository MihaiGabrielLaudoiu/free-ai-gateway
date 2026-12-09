#!/bin/bash
# Crea/actualiza los combos gratis. Requiere $BASE y la cookie $JAR (la exporta bootstrap.sh).
set -euo pipefail
: "${BASE:?}" "${JAR:?}"

declare -A COMBOS=(
  [free-main]="gemini/gemini-2.5-flash groq/openai/gpt-oss-120b nvidia/nvidia/nemotron-3-ultra-550b-a55b openrouter/openrouter/free"
  [free-vision]="nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b gemini/gemini-2.5-flash"
  [free-fast]="gemini/gemini-2.5-flash-lite groq/openai/gpt-oss-20b nvidia/poolside/laguna-xs-2.1"
)
existing=$(curl -sf -b $JAR $BASE/api/combos)
for name in "${!COMBOS[@]}"; do
  body=$(jq -n --arg n $name --arg m "${COMBOS[$name]}" '{name:$n,strategy:"priority",models:($m|split(" "))}')
  id=$(jq -r --arg n $name '.combos[]? | select(.name==$n) | .id' <<<"$existing")
  if [[ -n $id ]]; then
    code=$(curl -s -o /dev/null -w '%{http_code}' -X PUT -b $JAR -H 'Content-Type: application/json' -d "$body" $BASE/api/combos/$id)
  else
    code=$(curl -s -o /dev/null -w '%{http_code}' -b $JAR -H 'Content-Type: application/json' -d "$body" $BASE/api/combos)
  fi
  echo "combo $name -> HTTP $code"
done
