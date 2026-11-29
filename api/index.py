"""Vercel Serverless Function entry point for BEN FastAPI application."""

import os
import sys
from pathlib import Path

# Signal Vercel environment before importing settings/DB so /tmp/data is used
os.environ.setdefault("VERCEL", "1")

# Add project root directory to sys.path so 'ben' imports reliably
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ben.app import app  # noqa: E402
