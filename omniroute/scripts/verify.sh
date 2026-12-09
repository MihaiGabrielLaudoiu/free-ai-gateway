#!/bin/bash
# Verify OmniRoute combos with real calls: ping, forced tool-calling and vision.
# Usage: OMNIROUTE_URL=http://127.0.0.1:8081 OMNIROUTE_CLIENT_KEY=... ./verify.sh [combo...]
set -uo pipefail
URL=${OMNIROUTE_URL:-http://127.0.0.1:${OMNIROUTE_PORT:-8081}}
KEY=${OMNIROUTE_CLIENT_KEY:?missing OMNIROUTE_CLIENT_KEY}
COMBOS=("$@"); [[ ${#COMBOS[@]} -gt 0 ]] || COMBOS=(free-main free-vision free-fast)
# 8x8 red PNG
IMG='iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAEklEQVR4nGP4z8CAFWEXHbQSACj/P8Fu7N9hAAAAAElFTkSuQmCC'

call() { curl -s -m 90 -w '\n%{http_code}' $URL/v1/chat/completions -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' -d "$1"; }
report() { # name, response, jq-expr for success
  local body=${2%$'\n'*} code=${2##*$'\n'}
  if [[ $code == 200 ]] && jq -e "$3" >/dev/null 2>&1 <<<"$body"; then
    echo "  OK   $1 ($(jq -r '.model // "?"' <<<"$body"))"
  else
    echo "  FAIL $1 HTTP $code $(jq -r '.error.message // .error // empty' <<<"$body" 2>/dev/null | head -c 160)"
  fi
}
for c in "${COMBOS[@]}"; do
  echo "== $c"
  report ping "$(call "$(jq -n --arg m $c '{model:$m,max_tokens:256,messages:[{role:"user",content:"Reply only: pong"}]}')")" '.choices[0].message.content|length>0'
  report tools "$(call "$(jq -n --arg m $c '{model:$m,max_tokens:200,messages:[{role:"user",content:"What is the weather in Madrid?"}],tools:[{type:"function",function:{name:"get_weather",description:"Get weather",parameters:{type:"object",properties:{city:{type:"string"}},required:["city"]}}}],tool_choice:{type:"function",function:{name:"get_weather"}}}')")" '.choices[0].message.tool_calls[0].function.name=="get_weather"'
  report vision "$(call "$(jq -n --arg m $c --arg i "data:image/png;base64,$IMG" '{model:$m,max_tokens:512,messages:[{role:"user",content:[{type:"text",text:"What color is this image? One word."},{type:"image_url",image_url:{url:$i}}]}]}')")" '.choices[0].message.content|length>0'
done
