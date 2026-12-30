#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
"${GLB_PYTHON:-python3.12}" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
test_data=$(mktemp -d)
trap 'rm -rf -- "$test_data"' EXIT
MONITOR_DATA="$test_data" .venv/bin/python -m unittest discover -s tests
.venv/bin/python -c 'import gunicorn, cv2, vision_runtime, onnxruntime'
