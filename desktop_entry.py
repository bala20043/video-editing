"""Desktop entrypoint for running the FrameLab FastAPI backend locally or via PyInstaller."""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

# Ensure repo root is on sys.path when executed directly
_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def main() -> None:
    import uvicorn
    from app.main import app as fastapi_app

    host = os.environ.get("FRAMELAB_HOST", "127.0.0.1")
    port = int(os.environ.get("FRAMELAB_PORT", "8000"))

    # Optional PyInstaller / desktop overrides already respected by app/config.py:
    # FRAMELAB_DATA_ROOT, FRAMELAB_DB_PATH, FRAMELAB_FFMPEG_PATH, FRAMELAB_FFPROBE_PATH, FRAMELAB_FRONTEND_DIST
    config = uvicorn.Config(fastapi_app, host=host, port=port, log_level="info", access_log=False)
    server = uvicorn.Server(config)

    def _handle_stop(_signum, _frame):
        server.should_exit = True

    signal.signal(signal.SIGINT, _handle_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_stop)

    server.run()


if __name__ == "__main__":
    main()

