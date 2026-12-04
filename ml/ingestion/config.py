"""Settings, read from the project's root .env so the pipeline and the app share one file."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ML_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = ML_DIR.parent


@dataclass(frozen=True)
class Settings:
    api_url: str
    admin_key: str
    state_dir: Path
    lookback_days: int


def load_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env")
    port = os.getenv("PORT", "3000")
    return Settings(
        api_url=os.getenv("INGESTION_API_URL", f"http://localhost:{port}"),
        admin_key=os.getenv("ADMIN_API_KEY", ""),
        state_dir=Path(os.getenv("INGESTION_STATE_DIR", ML_DIR / ".state")),
        lookback_days=int(os.getenv("INGESTION_LOOKBACK_DAYS", "30")),
    )
