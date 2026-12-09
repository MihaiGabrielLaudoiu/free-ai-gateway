#!/bin/bash
# Idempotent bootstrap for the OmniRoute companion stack.
# Generates secrets (.env chmod 600), starts the container, creates a client
# API key, and configures providers + free-tier combos. Never prints secrets.
set -euo pipefail
cd "$(dirname "$0")/.."

rand() { openssl rand -hex 32; }
setkv() { # setkv KEY VALUE: only if empty/absent
  local k=$1 v=$2
  if grep -q "^$k=." .env; then return; fi
  if grep -q "^$k=" .env; then sed -i "s|^$k=.*|$k=$v|" .env; else echo "$k=$v" >> .env; fi
}

[[ -f .env ]] || cp .env.example .env
chmod 600 .env
mkdir -p data && chmod 700 data
for k in INITIAL_PASSWORD JWT_SECRET API_KEY_SECRET STORAGE_ENCRYPTION_KEY; do setkv $k "$(rand)"; done

docker compose up -d
echo "waiting for health..."
for i in $(seq 1 40); do
  [[ $(docker inspect -f '{{.State.Health.Status}}' omniroute) == healthy ]] && break
  sleep 3
done

set -a; source .env; set +a
export BASE=${OMNIROUTE_URL:-http://127.0.0.1:${OMNIROUTE_PORT:-8081}}
JAR=$(mktemp); export JAR; trap 'rm -f $JAR' EXIT
curl -sf -c $JAR -H 'Content-Type: application/json' \
  -d "$(jq -n --arg p "$INITIAL_PASSWORD" '{password:$p}')" $BASE/api/auth/login >/dev/null

if [[ -z ${OMNIROUTE_CLIENT_KEY:-} ]]; then
  key=$(curl -sf -b $JAR -H 'Content-Type: application/json' -d '{"name":"clients"}' $BASE/api/keys | jq -r '.key')
  [[ -n $key && $key != null ]] || { echo "could not create API key" >&2; exit 1; }
  if grep -q '^OMNIROUTE_CLIENT_KEY=' .env; then
    sed -i "s|^OMNIROUTE_CLIENT_KEY=.*|OMNIROUTE_CLIENT_KEY=$key|" .env
  else
    echo "OMNIROUTE_CLIENT_KEY=$key" >> .env
  fi
fi

# Optional provider keys, read from local env files listed in PROVIDER_ENV_FILES
# (colon-separated). Keys are never printed.
KEYFILES=()
if [[ -n ${PROVIDER_ENV_FILES:-} ]]; then
  IFS=':' read -r -a KEYFILES <<<"$PROVIDER_ENV_FILES"
fi
pick_key() { # pick_key VAR [probe-url probe-model]
  local var=$1 f val code
  for f in "${KEYFILES[@]}"; do
    val=$(grep "^$var=" "$f" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '"') || true
    [[ -n $val ]] || continue
    if [[ -n ${2:-} ]]; then
      code=$(curl -s -m 30 -o /dev/null -w '%{http_code}' "$2" -H "Authorization: Bearer $val" -H 'Content-Type: application/json' \
        -d "{\"model\":\"$3\",\"max_tokens\":8,\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}")
      [[ $code == 200 ]] || continue
    fi
    printf '%s' "$val"; return
  done
}
conns=$(curl -sf -b $JAR $BASE/api/providers)
for pair in groq:GROQ_API_KEY gemini:GEMINI_API_KEY nvidia:NVIDIA_API_KEY openrouter:OPENROUTER_API_KEY; do
  prov=${pair%%:*}; var=${pair##*:}
  if [[ $prov == nvidia ]]; then
    val=$(pick_key $var https://integrate.api.nvidia.com/v1/chat/completions nvidia/nemotron-3-ultra-550b-a55b)
  else
    val=$(pick_key $var)
  fi
  [[ -n $val ]] || { echo "provider $prov: no valid key" >&2; continue; }
  id=$(jq -r --arg p $prov '.connections[] | select(.provider==$p) | .id' <<<"$conns" | head -1)
  if [[ -n $id ]]; then
    code=$(curl -s -o /dev/null -w '%{http_code}' -X PUT -b $JAR -H 'Content-Type: application/json' \
      -d "$(jq -n --arg k "$val" '{apiKey:$k,isActive:true}')" $BASE/api/providers/$id)
  else
    code=$(curl -s -o /dev/null -w '%{http_code}' -b $JAR -H 'Content-Type: application/json' \
      -d "$(jq -n --arg p $prov --arg k "$val" '{provider:$p,name:$p,apiKey:$k}')" $BASE/api/providers)
  fi
  echo "provider $prov -> HTTP $code"
done

"$(dirname "$0")/combos.sh"
