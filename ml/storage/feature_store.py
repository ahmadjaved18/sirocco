"""Supabase-native feature store access layer.

We evaluated managed feature stores and chose a Postgres-backed store on
Supabase (Hopsworks went paid; Feast pulls heavy compiled deps that this
machine's Smart App Control blocks). This module gives our Supabase table the
two things a feature store exists to provide:

  - OFFLINE retrieval : historical feature rows, for training and evaluation.
  - ONLINE retrieval  : the single latest feature row per city, for real-time
                        inference (what the dashboard/alerts will read).

Point-in-time correctness comes for free from how features are built: every
feature in `ml.features.engineering` uses only current/past readings, so a row
stamped `event_time = T` never peeks at the future. Building a supervised
training set is therefore just pairing a row's features with the AQI observed
at T + horizon (done in the training pipeline).
"""
from __future__ import annotations

from collections.abc import Sequence

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from ml.storage.supabase_store import FEATURES_TABLE, get_engine

LATEST_VIEW = "aqi_features_latest"


def read_features(
    city_ids: Sequence[str] | None = None,
    start: str | None = None,
    end: str | None = None,
    stride: int = 1,
    engine: Engine | None = None,
) -> pd.DataFrame:
    """OFFLINE retrieval: historical feature rows, optionally filtered.

    city_ids: restrict to these cities (default: all).
    start/end: ISO timestamps to bound event_time (inclusive).
    stride:   keep every Nth hour per city, filtered in SQL so it actually
              reduces data transferred (filtering afterwards would not).

    WARNING — never stride data you are about to train on. Targets are built by
    shifting N *rows* to mean N *hours* (`ml.training.dataset.add_targets`), so
    striding silently relabels a +24h target as +48h. Use `start`/`end` to
    shorten the window instead; stride is for sampling only (e.g. SHAP
    backgrounds), where row spacing carries no meaning.
    """
    engine = engine or get_engine()

    clauses: list[str] = []
    params: dict[str, object] = {}
    if city_ids:
        clauses.append("city_id = ANY(:city_ids)")
        params["city_ids"] = list(city_ids)
    if start:
        clauses.append("event_time >= :start")
        params["start"] = start
    if end:
        clauses.append("event_time <= :end")
        params["end"] = end

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    if stride > 1:
        query = text(
            f"""
            SELECT * FROM (
                SELECT *, row_number() OVER (
                    PARTITION BY city_id ORDER BY event_time
                ) AS _rn
                FROM {FEATURES_TABLE} {where}
            ) t
            WHERE mod(_rn, :stride) = 0
            ORDER BY city_id, event_time
            """
        )
        params["stride"] = stride
        frame = pd.read_sql(query, engine, params=params)
        return frame.drop(columns=["_rn"])

    query = text(
        f"SELECT * FROM {FEATURES_TABLE} {where} ORDER BY city_id, event_time"
    )
    return pd.read_sql(query, engine, params=params)


def refresh_latest_view(engine: Engine | None = None) -> None:
    """Create/replace the ONLINE view: the newest row per city.

    `DISTINCT ON (city_id) ... ORDER BY city_id, event_time DESC` is Postgres'
    idiomatic "latest row per group". The inference pipeline reads from here.
    """
    engine = engine or get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                f"""
                CREATE OR REPLACE VIEW {LATEST_VIEW} AS
                SELECT DISTINCT ON (city_id) *
                FROM {FEATURES_TABLE}
                ORDER BY city_id, event_time DESC
                """
            )
        )


def get_latest_features(
    city_ids: Sequence[str] | None = None,
    engine: Engine | None = None,
) -> pd.DataFrame:
    """ONLINE retrieval: the latest feature row per city (for live inference)."""
    engine = engine or get_engine()
    if city_ids:
        query = text(
            f"SELECT * FROM {LATEST_VIEW} WHERE city_id = ANY(:ids) ORDER BY city_id"
        )
        return pd.read_sql(query, engine, params={"ids": list(city_ids)})
    return pd.read_sql(text(f"SELECT * FROM {LATEST_VIEW} ORDER BY city_id"), engine)
