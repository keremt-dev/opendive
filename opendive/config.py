"""Settings from environment variables / .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Settings:
    base_url: str
    api_key: str
    model: str
    max_steps: int
    max_elements: int
    mouse_ms: int
    settle_ms: int
    pixel_settle: bool
    paste_min: int
    hotkey: str
    log_dir: Path


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    env = os.getenv
    return Settings(
        base_url=env("OPENDIVE_BASE_URL", "http://127.0.0.1:8317/v1"),
        api_key=env("OPENDIVE_API_KEY", ""),
        model=env("OPENDIVE_MODEL", "claude-sonnet-5-5"),
        max_steps=int(env("OPENDIVE_MAX_STEPS", "40")),
        max_elements=int(env("OPENDIVE_MAX_ELEMENTS", "250")),
        mouse_ms=int(env("OPENDIVE_MOUSE_MS", "80")),
        settle_ms=int(env("OPENDIVE_SETTLE_MS", "1500")),
        pixel_settle=env("OPENDIVE_PIXEL_SETTLE", "1").strip().lower() not in ("0", "false", "no", ""),
        paste_min=int(env("OPENDIVE_PASTE_MIN", "12")),
        hotkey=env("OPENDIVE_HOTKEY", "<ctrl>+<alt>+<space>"),
        log_dir=Path(env("OPENDIVE_LOG_DIR", str(ROOT / "logs"))),
    )
