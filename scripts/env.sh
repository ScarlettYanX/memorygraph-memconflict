#!/usr/bin/env bash
set -euo pipefail
PROJECT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
: "${MG_PYTHON:=python3}"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$PROJECT/src/adapters:$PROJECT/src/pipeline:$PROJECT/src/retrieval:$PROJECT/vendor/official_scoring:$PROJECT/vendor/memorygraph/src"
