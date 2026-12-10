"""Vercel Serverless ASGI entrypoint for the Lumen FastAPI backend."""

from __future__ import annotations

import sys
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parent / "packages" / "engine"
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))

from apps.api.main import app  # noqa: E402

__all__ = ["app"]
