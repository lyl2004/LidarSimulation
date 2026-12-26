import os
import urllib.request


def healthy(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return response.status == 200
    except Exception:
        return False


ui_port = os.environ.get("LIDAR_PORT", "8000")
iitm_port = os.environ.get("IITM_PORT", "2700")
if healthy(f"http://127.0.0.1:{ui_port}/health") and healthy(f"http://127.0.0.1:{iitm_port}/health"):
    raise SystemExit(0)
raise SystemExit(1)
