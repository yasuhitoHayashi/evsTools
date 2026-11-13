#!/bin/bash
set -euo pipefail
LAB="$(cd "$(dirname "$0")" && pwd)"
exec "$LAB/bothview-html-run.sh" "$@"
