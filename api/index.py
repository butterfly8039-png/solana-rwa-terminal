"""Vercel ASGI entry point. Vercel's Python runtime serves the module-level ``app``."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rwa_terminal.app import app  # noqa: E402

__all__ = ["app"]
