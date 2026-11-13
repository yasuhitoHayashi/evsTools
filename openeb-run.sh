#!/bin/bash
set -euo pipefail
LAB="$(cd "$(dirname "$0")" && pwd)"
source "$LAB/environment/runtime.sh"
if [ "$#" -eq 0 ]; then
    set -- metavision_viewer
fi
exec "$@"
