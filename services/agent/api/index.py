"""Vercel serverless entrypoint.

Vercel's Python runtime serves an ASGI callable named `app` from this module.
The real application lives in `app/main.py`; this file only puts the package on
the path and re-exports it, so nothing about the service is deployment-specific.

Render (see render.yaml) remains the better target for this workload — a
long-lived container keeps the vector index warm and has no function timeout —
but this makes the demo deployable to Vercel alongside the frontend.
"""

from __future__ import annotations

import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.main import app  # noqa: E402

__all__ = ["app"]
