#!/bin/sh
set -eu
LIDAR_MIE_PYTHON="${LIDAR_MIE_PYTHON:-/opt/venv/bin/python}"
if [ ! -x "$LIDAR_MIE_PYTHON" ]; then
    echo "UI Python executable is missing or not executable: $LIDAR_MIE_PYTHON" >&2
    exit 1
fi
if ! "$LIDAR_MIE_PYTHON" -c 'import numpy' >/dev/null 2>&1; then
    echo "UI Python is missing the NumPy dependency required by the wind worker: $LIDAR_MIE_PYTHON" >&2
    exit 1
fi
mkdir -p "$LIDAR_DATA_ROOT/temp/lidar_1d" "$LIDAR_DATA_ROOT/log" "$NUMBA_CACHE_DIR" "$MPLCONFIGDIR"
for path in data default_result; do
    if [ ! -e "$LIDAR_DATA_ROOT/temp/lidar_1d/$path" ]; then
        cp -a "/opt/lidar/temp/lidar_1d/$path" "$LIDAR_DATA_ROOT/temp/lidar_1d/$path"
    fi
done
if [ ! -e "$LIDAR_DATA_ROOT/temp/lidar_1d/outputs_high_altitude/cache" ]; then mkdir -p "$LIDAR_DATA_ROOT/temp/lidar_1d/outputs_high_altitude"; cp -a /opt/lidar/temp/lidar_1d/outputs_high_altitude/cache "$LIDAR_DATA_ROOT/temp/lidar_1d/outputs_high_altitude/cache"; fi
if [ ! -e "$LIDAR_DATA_ROOT/temp/lidar_1d/param_overrides.json" ] && [ -e /opt/lidar/temp/lidar_1d/param_overrides.json ]; then
    cp -a /opt/lidar/temp/lidar_1d/param_overrides.json "$LIDAR_DATA_ROOT/temp/lidar_1d/param_overrides.json"
fi
exec "$LIDAR_MIE_PYTHON" /opt/lidar/app/demo_ui.py
