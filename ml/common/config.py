"""Central configuration.

Every secret (API key, connection string) is read here from the `.env` file and
nowhere else. That keeps secrets out of the code and gives us one place to look
when something is misconfigured.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# `.env` lives at the project root, which is two levels up from this file
# (ml/common/config.py -> ml/common -> ml -> project root).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    """Typed view of our environment. Frozen so it can't be mutated by accident."""

    # Required — the FortyGuard Temperature API is the project's spine
    fortyguard_api_key: str
    fortyguard_base_url: str = "https://api.fortyguard.com"

    # Phase 1+ — optional until we create the Supabase project
    supabase_url: str | None = None
    supabase_anon_key: str | None = None
    supabase_service_key: str | None = None
    supabase_db_url: str | None = None  # Postgres connection string (Feast/psycopg)


def _require(name: str) -> str:
    """Fetch an env var, failing loudly with a helpful message if it's missing."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(
            f"Missing required environment variable '{name}'. "
            f"Copy .env.example to .env and fill it in."
        )
    return value


def get_settings() -> Settings:
    return Settings(
        fortyguard_api_key=_require("FORTYGUARD_API_KEY"),
        fortyguard_base_url=os.getenv("FORTYGUARD_BASE_URL")
        or "https://api.fortyguard.com",
        supabase_url=os.getenv("SUPABASE_URL") or None,
        supabase_anon_key=os.getenv("SUPABASE_ANON_KEY") or None,
        supabase_service_key=os.getenv("SUPABASE_SERVICE_KEY") or None,
        supabase_db_url=os.getenv("SUPABASE_DB_URL") or None,
    )
