#!/bin/sh
set -eu
mkdir -p "$LIDAR_DATA_ROOT/temp/lidar_1d" "$LIDAR_DATA_ROOT/log" "$NUMBA_CACHE_DIR" "$MPLCONFIGDIR"
if [ ! -e "$LIDAR_DATA_ROOT/temp/lidar_1d/default_result" ]; then cp -a /opt/lidar/temp/lidar_1d/default_result "$LIDAR_DATA_ROOT/temp/lidar_1d/default_result"; fi
if [ ! -e "$LIDAR_DATA_ROOT/temp/lidar_1d/data" ]; then cp -a /opt/lidar/temp/lidar_1d/data "$LIDAR_DATA_ROOT/temp/lidar_1d/data"; fi
if [ ! -e "$LIDAR_DATA_ROOT/temp/lidar_1d/outputs_high_altitude/cache" ]; then mkdir -p "$LIDAR_DATA_ROOT/temp/lidar_1d/outputs_high_altitude"; cp -a /opt/lidar/temp/lidar_1d/outputs_high_altitude/cache "$LIDAR_DATA_ROOT/temp/lidar_1d/outputs_high_altitude/cache"; fi
exec python /opt/lidar/app/demo_ui.py
