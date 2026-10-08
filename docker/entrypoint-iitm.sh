#!/bin/sh
set -eu
mkdir -p "$LIDAR_DATA_ROOT/log" "$LIDAR_DATA_ROOT/outputs/iitm"
exec julia --threads="${JULIA_NUM_THREADS:-auto}" --project=/opt/lidar/src/julia /opt/lidar/src/julia/iitm_server.jl --port "${IITM_PORT:-2700}" --root "$LIDAR_DATA_ROOT"
