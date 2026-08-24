"""Central configuration.

Every secret is read here from `.env` and nowhere else, so there is one place to
look when something is misconfigured.

Sirocco needs exactly one credential: `FORTYGUARD_API_KEY`. Every other data
source it uses — EPA AirData for measured pollution, CDC/ATSDR SVI for social
vulnerability, Census TIGER for tract boundaries — is served publicly with no
key and no signup. There is deliberately no database configuration: risk
surfaces are precomputed and read-only, so they ship as static files rather
than through a backend that could fail on demo day.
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

    # Optional — only needed if the live demo should show conditions newer than
    # EPA's bulk archive, which publishes with a lag of several months.
    aqs_api_email: str | None = None
    aqs_api_key: str | None = None
    airnow_api_key: str | None = None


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
        aqs_api_email=os.getenv("AQS_API_EMAIL") or None,
        aqs_api_key=os.getenv("AQS_API_KEY") or None,
        airnow_api_key=os.getenv("AIRNOW_API_KEY") or None,
    )
