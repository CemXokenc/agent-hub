"""Filesystem locations. No settings here, so importing this never requires a .env value."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
