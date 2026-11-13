#!/bin/bash
set -euo pipefail
LAB="$(cd "$(dirname "$0")" && pwd)"
source "$LAB/environment/runtime.sh"
"$LOCAL/env/bin/cmake" -S "$LAB/openeb" -B "$LOCAL/build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="$LOCAL/install" \
  -DCMAKE_PREFIX_PATH="$LOCAL/env" \
  '-DCMAKE_IGNORE_PREFIX_PATH=/opt/homebrew;/usr/local' \
  -DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF \
  -DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF \
  -DCMAKE_MAKE_PROGRAM="$LOCAL/env/bin/ninja" \
  -DPython3_EXECUTABLE="$LOCAL/env/bin/python" \
  -DPython3_ROOT_DIR="$LOCAL/env" \
  -DCMAKE_C_COMPILER=/usr/bin/clang \
  -DCMAKE_CXX_COMPILER=/usr/bin/clang++ \
  -DCOMPILE_PYTHON3_BINDINGS=ON -DBUILD_SAMPLES=ON -DBUILD_TESTING=OFF
"$LOCAL/env/bin/cmake" --build "$LOCAL/build" --parallel "${OPENEB_JOBS:-4}"
