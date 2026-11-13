#!/bin/bash
set -euo pipefail
LAB="$(cd "$(dirname "$0")" && pwd)"
cd "$LAB/bothView_HTML"
exec "$LAB/openeb-run.sh" python launcher.py "$@"
