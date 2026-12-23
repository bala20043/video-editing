"""Frozen backend entry point used by the Windows desktop package."""

from __future__ import annotations

import argparse

import uvicorn

from app.main import app


def main() -> None:
    parser = argparse.ArgumentParser(prog="FrameLabBackend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    options = parser.parse_args()
    server = uvicorn.Server(
        uvicorn.Config(app, host=options.host, port=options.port, access_log=False, log_level="info")
    )
    app.state.desktop_server = server
    server.run()


if __name__ == "__main__":
    main()
