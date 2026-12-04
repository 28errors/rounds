"""Run the api locally without Docker: sqlite file, fake redis, uvicorn on 8000.

Start this, then `npm run dev` in web/. Test helpers are on, so the scan screen
shows a button that submits a real checkpoint token.
"""

import os
import secrets
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "api"
DB = API / "dev-ui.db"
REDIS_PORT = 6390
API_PORT = 8000


def main() -> int:
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(DB) + suffix).unlink(missing_ok=True)

    os.environ.update(
        {
            "DATABASE_URL": "sqlite:///./dev-ui.db",
            "REDIS_URL": f"redis://127.0.0.1:{REDIS_PORT}/0",
            "CORS_ORIGINS": "http://localhost:5173,http://localhost:8080",
            "COOKIE_SECURE": "false",
            "DEV_SCAN_HELPERS": "1",
            "JWT_SECRET": "dev-" + secrets.token_urlsafe(24),
            "WORKER_TOKEN": "dev-" + secrets.token_urlsafe(24),
        }
    )

    from fakeredis import TcpFakeServer

    server = TcpFakeServer(("127.0.0.1", REDIS_PORT), server_type="redis")
    threading.Thread(target=server.serve_forever, daemon=True).start()

    os.chdir(API)
    sys.path.insert(0, str(API))
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "seed_data.py")], check=False
    )
    if result.returncode != 0:
        return result.returncode

    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=API_PORT, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
