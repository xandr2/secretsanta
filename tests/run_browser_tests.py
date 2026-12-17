#!/usr/bin/env python3
"""Run the browser suite against a temporary local app with no live integrations."""

import os
import socket
import subprocess
import sys
import threading
import time

import httpx
import uvicorn


def run_browser_tests() -> int:
    # Set these before Uvicorn imports the app and loads settings.
    os.environ.update(
        {
            "COOKIE_DOMAIN": "",
            "COOKIE_SAME_SITE": "lax",
            "COOKIE_SECURE": "false",
            "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
            "GOOGLE_CLIENT_ID": "",
            "GOOGLE_CLIENT_SECRET": "",
            "SECRET_KEY": "isolated-browser-test-only",
            "TELEGRAM_BOT_TOKEN": "",
        }
    )
    server = uvicorn.Server(uvicorn.Config("app.main:app", log_level="warning"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        base_url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            for _ in range(50):
                try:
                    if httpx.get(f"{base_url}/health", timeout=0.2).status_code == 200:
                        break
                except httpx.RequestError:
                    if not thread.is_alive():
                        break
                time.sleep(0.1)
            else:
                raise RuntimeError("Browser test server failed its health check")
            if not server.started:
                raise RuntimeError("Browser test server stopped during startup")
            return subprocess.run(
                [sys.executable, "-m", "pytest", "-m", "browser", *sys.argv[1:]],
                env={**os.environ, "TEST_BASE_URL": base_url},
                check=False,
            ).returncode
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    sys.exit(run_browser_tests())
