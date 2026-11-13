#!/bin/bash
set -euo pipefail
LAB="$(cd "$(dirname "$0")" && pwd)"
"$LAB/bothview-html-run.sh" --check
"$LAB/openeb-run.sh" python "$LAB/environment/check_isolation.py"
"$LAB/openeb-run.sh" python "$LAB/environment/check_events.py"
cd "$LAB/bothView_HTML"
exec "$LAB/openeb-run.sh" python -m unittest discover -s tests
