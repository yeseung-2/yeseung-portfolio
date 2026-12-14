#!/usr/bin/env python3
"""Bind the API to loopback only."""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _load_env_file() -> None:
    """Copy backend/.env into the process environment without printing values."""
    path = BACKEND_ROOT / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        os.environ[key] = value.strip().strip('"').strip("'")


_load_env_file()

import uvicorn

# Uvicorn would otherwise replace the peer with X-Forwarded-For from loopback.
# ``app.rate_limit`` reads that header only from TRUSTED_PROXY_IPS.
if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, factory=False, proxy_headers=False)
