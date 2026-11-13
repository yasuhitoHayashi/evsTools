#!/bin/bash
set -euo pipefail
LAB="$(cd "$(dirname "$0")" && pwd)"
/usr/bin/python3 -I -B "$LAB/scripts/prepare_openeb.py"
/usr/bin/python3 -I -B "$LAB/environment/restore_environment.py"
source "$LAB/environment/runtime.sh"
python -m pip install --no-index --no-deps --require-hashes --find-links "$LAB/environment/wheels" \
  -r "$LAB/environment/python-requirements.lock.txt"
"$LAB/openeb-build.sh"
"$LAB/bothview-html-run.sh" --check
