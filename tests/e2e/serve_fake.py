"""Run the app against the fake gateway: python -m tests.e2e.serve_fake [port] [delay]"""

from __future__ import annotations

import sys

import httpx
import uvicorn

from app.config import Settings
from app.main import create_app
from tests.e2e.fake_gateway import make_handler

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    delay = float(sys.argv[2]) if len(sys.argv) > 2 else 0.02
    settings = Settings(api_key="fake", base_url="https://gateway.test")
    app = create_app(settings, transport=httpx.MockTransport(make_handler(delay)))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
