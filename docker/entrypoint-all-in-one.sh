#!/bin/sh
set -eu

LIDAR_MIE_PYTHON="${LIDAR_MIE_PYTHON:-/opt/venv/bin/python}"
LIDAR_DATA_ROOT="${LIDAR_DATA_ROOT:-/var/lib/lidar}"
IITM_PORT="${IITM_PORT:-2700}"

if [ ! -x "$LIDAR_MIE_PYTHON" ]; then
    echo "UI Python executable is missing or not executable: $LIDAR_MIE_PYTHON" >&2
    exit 1
fi
if ! "$LIDAR_MIE_PYTHON" -c 'import numpy' >/dev/null 2>&1; then
    echo "UI Python is missing NumPy: $LIDAR_MIE_PYTHON" >&2
    exit 1
fi

mkdir -p "$LIDAR_DATA_ROOT/temp/lidar_1d" "$LIDAR_DATA_ROOT/log" \
    "$NUMBA_CACHE_DIR" "$MPLCONFIGDIR" "$LIDAR_DATA_ROOT/outputs/iitm"
for path in data default_result cache_store; do
    if [ ! -e "$LIDAR_DATA_ROOT/temp/lidar_1d/$path" ]; then
        cp -a "/opt/lidar/temp/lidar_1d/$path" "$LIDAR_DATA_ROOT/temp/lidar_1d/$path"
    fi
done
"$LIDAR_MIE_PYTHON" - "$LIDAR_DATA_ROOT" <<'PY'
import json
import sys
from pathlib import Path

cache_root = Path(sys.argv[1]) / 'temp/lidar_1d/cache_store'
for index in (cache_root / 'index').glob('*_index.json'):
    data = json.loads(index.read_text(encoding='utf-8'))
    changed = False
    for record in data.get('records', []):
        old_path = record.get('artifact_path', '')
        normalized = old_path.replace('\\', '/')
        if '/cache_store/' in normalized:
            new_path = str(cache_root / normalized.split('/cache_store/', 1)[1])
            if old_path != new_path:
                record['artifact_path'] = new_path
                changed = True
    if changed:
        index.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
PY
if [ ! -e "$LIDAR_DATA_ROOT/temp/lidar_1d/outputs_high_altitude/cache" ]; then
    mkdir -p "$LIDAR_DATA_ROOT/temp/lidar_1d/outputs_high_altitude"
    cp -a /opt/lidar/temp/lidar_1d/outputs_high_altitude/cache \
        "$LIDAR_DATA_ROOT/temp/lidar_1d/outputs_high_altitude/cache"
fi
if [ ! -e "$LIDAR_DATA_ROOT/temp/lidar_1d/param_overrides.json" ] && \
   [ -e /opt/lidar/temp/lidar_1d/param_overrides.json ]; then
    cp -a /opt/lidar/temp/lidar_1d/param_overrides.json \
        "$LIDAR_DATA_ROOT/temp/lidar_1d/param_overrides.json"
fi

iitm_pid=""
ui_pid=""
cleanup() {
    status=$?
    trap - INT TERM EXIT
    if [ -n "$ui_pid" ]; then kill "$ui_pid" 2>/dev/null || true; fi
    if [ -n "$iitm_pid" ]; then kill "$iitm_pid" 2>/dev/null || true; fi
    if [ -n "$ui_pid" ]; then wait "$ui_pid" 2>/dev/null || true; fi
    if [ -n "$iitm_pid" ]; then wait "$iitm_pid" 2>/dev/null || true; fi
    exit "$status"
}
trap cleanup INT TERM EXIT

julia --threads="${JULIA_NUM_THREADS:-auto}" \
    --project=/opt/lidar/src/julia \
    /opt/lidar/src/julia/iitm_server.jl \
    --port "$IITM_PORT" \
    --root "$LIDAR_DATA_ROOT" \
    >"$LIDAR_DATA_ROOT/log/iitm_server.log" 2>&1 &
iitm_pid=$!

i=0
while [ "$i" -lt 180 ]; do
    if ! kill -0 "$iitm_pid" 2>/dev/null; then
        cat "$LIDAR_DATA_ROOT/log/iitm_server.log" >&2 || true
        echo "IITM Julia service exited before becoming healthy" >&2
        exit 1
    fi
    if "$LIDAR_MIE_PYTHON" - "$IITM_PORT" <<'PY'
import sys
import urllib.request

try:
    with urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/health", timeout=2) as response:
        raise SystemExit(0 if response.status == 200 else 1)
except Exception:
    raise SystemExit(1)
PY
    then
        break
    fi
    i=$((i + 1))
    sleep 1
done
if [ "$i" -ge 180 ]; then
    cat "$LIDAR_DATA_ROOT/log/iitm_server.log" >&2 || true
    echo "Timed out waiting for IITM Julia service" >&2
    exit 1
fi

"$LIDAR_MIE_PYTHON" /opt/lidar/app/demo_ui.py &
ui_pid=$!
wait "$ui_pid"
