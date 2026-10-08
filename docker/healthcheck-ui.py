import os
import urllib.request
url = f"http://127.0.0.1:{os.environ.get('LIDAR_PORT', '8000')}/health"
try:
    with urllib.request.urlopen(url, timeout=5) as response:
        raise SystemExit(0 if response.status == 200 else 1)
except Exception:
    raise SystemExit(1)
