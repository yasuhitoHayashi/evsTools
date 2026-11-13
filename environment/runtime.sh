#!/bin/bash
# Sourced by evsTools entry points; settings affect only their child processes.
EVSTOOLS_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCAL="$EVSTOOLS_ROOT/.openeb-local"
if [ ! -x "$LOCAL/env/bin/python" ]; then
    echo "専用環境がありません。setup-evstools.sh を実行してください。" >&2
    exit 1
fi
unset PYTHONHOME PYTHONUSERBASE PYTHONSTARTUP PYTHONPATH VIRTUAL_ENV
unset DYLD_LIBRARY_PATH DYLD_FALLBACK_LIBRARY_PATH DYLD_INSERT_LIBRARIES
unset CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH LIBRARY_PATH
unset CFLAGS CXXFLAGS CPPFLAGS LDFLAGS PKG_CONFIG_PATH
unset CMAKE_TOOLCHAIN_FILE CMAKE_PROJECT_TOP_LEVEL_INCLUDES
unset METAVISION_SDK_DIR GENICAM_GENTL32_PATH
export EVSTOOLS_ROOT
export CONDA_PREFIX="$LOCAL/env"
export CONDA_DEFAULT_ENV=evsTools
export OPENEB_ROOT="$EVSTOOLS_ROOT/openeb"
export PATH="$LOCAL/build/bin:$LOCAL/env/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
export PYTHONPATH="$LOCAL/build/py3:$OPENEB_ROOT/sdk/modules/base/python/pypkg:$OPENEB_ROOT/sdk/modules/core/python/pypkg:$OPENEB_ROOT/sdk/modules/stream/python/pypkg:$OPENEB_ROOT/sdk/modules/ui/python/pypkg"
export XDG_CACHE_HOME="$LOCAL/cache"
export MPLCONFIGDIR="$LOCAL/cache/matplotlib"
export PIP_CACHE_DIR="$LOCAL/cache/pip"
export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_CONFIG_FILE=/dev/null
export MV_HAL_PLUGIN_PATH="$LOCAL/build/lib/metavision/hal/plugins"
export HDF5_PLUGIN_PATH="$LOCAL/build/lib/hdf5/plugin"
export PKG_CONFIG_LIBDIR="$LOCAL/env/lib/pkgconfig:$LOCAL/env/share/pkgconfig"
# The installed vendor SDK is the one deliberate non-OS runtime dependency.
export VIMBA_X_HOME=/Library/Frameworks
export GENICAM_GENTL64_PATH="/Library/Application Support/Allied Vision/Vimba X/cti"
