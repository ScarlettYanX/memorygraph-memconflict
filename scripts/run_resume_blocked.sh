#!/usr/bin/env bash
source "$(dirname "$0")/env.sh"
run="$(realpath "$1")"; shift
case "$run" in "$PROJECT"/runs/*) ;; *) echo "Select a run under $PROJECT/runs" >&2; exit 2;; esac
test -f "$run/config.snapshot.yaml"
cd "$run"
exec 9>logs/launcher.lock
flock -n 9
curl -fsS --max-time 5 http://127.0.0.1:18668/v1/models >/dev/null
"$MG_PYTHON" -Bu "$PROJECT/src/pipeline/model_gateway.py" >>logs/gateway.log 2>&1 9>&- &
gateway=$!
trap 'kill "$gateway" 2>/dev/null || true' EXIT
for i in {1..40}; do
  kill -0 "$gateway"
  if curl -fsS --max-time 1 http://127.0.0.1:18669/health >/dev/null 2>&1; then
    "$MG_PYTHON" -Bu -m resume "$@"
    exit
  fi
  sleep .25
done
exit 2
