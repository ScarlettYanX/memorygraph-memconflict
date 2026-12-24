#!/usr/bin/env bash
source "$(dirname "$0")/env.sh"
run="$(realpath "$1")"; shift
"$MG_PYTHON" -B -c 'import json,sys; assert json.load(open(sys.argv[1]))["config"]["probe"]' "$run/config.snapshot.yaml"
exec bash "$PROJECT/scripts/run_resume_blocked.sh" "$run" "$@"
