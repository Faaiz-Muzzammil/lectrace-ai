"""ASGI entry point: `uvicorn lectrace.main:app`, or `python -m lectrace`."""

from __future__ import annotations

import logging

from .api import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("chromadb").setLevel(logging.WARNING)

app = create_app()
