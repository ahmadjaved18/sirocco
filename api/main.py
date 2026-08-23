"""Sirocco forecast API.

A read-only JSON layer over the forecasts the pipelines produce. It computes
nothing itself: the feature, training and inference pipelines write to Postgres,
and this serves what they wrote. That is what keeps it fast enough to run on a
free tier — every response is a single indexed query, never a model call.

Run locally:

    pip install -r api/requirements.txt
    uvicorn api.main:app --reload

Interactive docs are then at http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

app = FastAPI(
    title="Sirocco Forecast API",
    description=(
        "Hyperlocal compound heat + air-quality risk forecasts, produced by an "
        "automated machine-learning pipeline. Read-only."
    ),
    version="1.0.0",
)

# The forecasts are public data, so any origin may read them.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """One pooled engine for the process, built on first use."""
    url = os.getenv("SUPABASE_DB_URL", "").strip()
    if not url:
        raise RuntimeError("SUPABASE_DB_URL is not set.")
    return create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=2)


def query(sql: str, **params) -> list[dict]:
    with get_engine().connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()
    return [dict(r) for r in rows]


@app.get("/", summary="Service description")
def root() -> dict:
    return {
        "service": "Sirocco Forecast API",
        "description": "Compound heat + air-quality risk forecasts, updated hourly.",
        "docs": "/docs",
        "endpoints": [
            "/health",
            "/cities",
            "/current/{city_id}",
            "/forecast/{city_id}",
            "/alerts",
            "/models",
        ],
    }


@app.get("/health", summary="Liveness and data freshness")
def health() -> dict:
    """Confirms the database is reachable and reports how fresh the data is."""
    try:
        rows = query(
            """
            SELECT max(event_time) AS latest_observation,
                   (SELECT max(base_time) FROM predictions) AS latest_forecast,
                   (SELECT count(DISTINCT city_id) FROM aqi_features_latest) AS cities
            FROM aqi_features
            """
        )
    except Exception as exc:  # noqa: BLE001 — surfaced as a 503, not a crash
        raise HTTPException(503, f"Database unavailable: {type(exc).__name__}") from exc
    return {"status": "ok", **rows[0]}


@app.get("/cities", summary="Cities covered, with current AQI")
def cities() -> list[dict]:
    return query(
        """
        SELECT city_id, event_time AS observed_at, aqi, pm25, temp_c
        FROM aqi_features_latest
        ORDER BY aqi DESC
        """
    )


@app.get("/current/{city_id}", summary="Latest measured conditions for a city")
def current(city_id: str) -> dict:
    rows = query(
        """
        SELECT city_id, event_time AS observed_at, aqi,
               pm25, pm10, o3, no2, so2, co,
               temp_c, humidity, wind_speed, pressure
        FROM aqi_features_latest WHERE city_id = :c
        """,
        c=city_id,
    )
    if not rows:
        raise HTTPException(404, f"Unknown city '{city_id}'. See /cities.")
    return rows[0]


@app.get("/forecast/{city_id}", summary="3-day forecast, with the drivers behind it")
def forecast(city_id: str) -> dict:
    horizons = query(
        """
        SELECT horizon_h, forecast_time, predicted_aqi, category, model_name
        FROM predictions WHERE city_id = :c ORDER BY horizon_h
        """,
        c=city_id,
    )
    if not horizons:
        raise HTTPException(404, f"No forecast for '{city_id}'. See /cities.")

    drivers = query(
        """
        SELECT label, contribution, direction
        FROM forecast_drivers WHERE city_id = :c
        ORDER BY abs(contribution) DESC LIMIT 5
        """,
        c=city_id,
    )
    now = query(
        "SELECT aqi, event_time FROM aqi_features_latest WHERE city_id = :c", c=city_id
    )
    return {
        "city_id": city_id,
        "current_aqi": now[0]["aqi"] if now else None,
        "observed_at": now[0]["event_time"] if now else None,
        "forecast": horizons,
        # Why the model predicted this, from SHAP.
        "drivers": drivers,
    }


@app.get("/alerts", summary="Cities forecast to reach unhealthy air")
def alerts() -> list[dict]:
    return query(
        """
        SELECT city_id, severity, peak_aqi, category, peak_time,
               starts_in_h, affects, advice
        FROM alerts ORDER BY peak_aqi DESC
        """
    )


@app.get("/models", summary="Model accuracy, and which model is serving")
def models() -> dict:
    served = query(
        "SELECT horizon_h, model_name, rmse, mae, r2, updated_at "
        "FROM model_artifacts ORDER BY horizon_h"
    )
    scores = query(
        """
        SELECT model_name, horizon_h, rmse, mae, r2, trained_at
        FROM model_registry
        WHERE run_id IN (
            (SELECT run_id FROM model_registry WHERE model_name <> 'lstm'
             ORDER BY trained_at DESC LIMIT 1),
            (SELECT run_id FROM model_registry WHERE model_name = 'lstm'
             ORDER BY trained_at DESC LIMIT 1)
        )
        ORDER BY horizon_h, rmse
        """
    )
    return {
        "serving": served,
        "benchmark": scores,
        "note": (
            "The serving model is the smallest whose RMSE is within 2% of the "
            "best, because the hourly job downloads it on every run."
        ),
    }
