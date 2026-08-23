"""Model registry — where trained models and their scorecards live.

Two parts, mirroring how real registries work:
  - the *artifact* (the fitted model) is saved to disk under models/ (and later
    uploaded to Supabase Storage so serverless jobs can load it), and
  - the *metadata* (which model, which horizon, its RMSE/MAE/R², whether it's
    the current best) is written to a Supabase `model_registry` table, giving us
    a full, queryable history of every training run.
"""
from __future__ import annotations

import gzip
import pickle
from pathlib import Path

import joblib
import pandas as pd
from sqlalchemy import text

from ml.common.config import PROJECT_ROOT
from ml.storage.supabase_store import get_engine

MODELS_DIR = PROJECT_ROOT / "models"
REGISTRY_TABLE = "model_registry"      # every run's scorecards (history)
ARTIFACTS_TABLE = "model_artifacts"    # the current active model per horizon (bytes)


def save_artifact(model, name: str) -> Path:
    """Persist a fitted model to models/<name>.pkl and return the path."""
    MODELS_DIR.mkdir(exist_ok=True)
    path = MODELS_DIR / f"{name}.pkl"
    joblib.dump(model, path)
    return path


def register_run(records: list[dict], engine=None) -> int:
    """Append one training run's metrics (one row per model/horizon) to Supabase."""
    engine = engine or get_engine()
    frame = pd.DataFrame(records)
    frame.to_sql(REGISTRY_TABLE, engine, if_exists="append", index=False)
    return len(frame)


def save_active_model(model, horizon_h: int, model_name: str, metrics: dict, engine=None) -> None:
    """Store the current best model *as bytes* in Postgres, one row per horizon.

    This is what makes automation serverless: a GitHub Actions runner (with no
    local files) trains and stores the model here, and a later inference run —
    on a *different* runner — loads it straight from the database. No shared
    disk, no object storage, no cloud SDK.
    """
    engine = engine or get_engine()
    # gzip keeps tree ensembles to a sane size in Postgres (and over the wire).
    blob = gzip.compress(pickle.dumps(model), compresslevel=6)
    with engine.begin() as conn:
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS {ARTIFACTS_TABLE} (
                    horizon_h  integer PRIMARY KEY,
                    model_name text        NOT NULL,
                    artifact   bytea       NOT NULL,
                    rmse double precision, mae double precision, r2 double precision,
                    updated_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
        )
        conn.execute(
            text(
                f"""
                INSERT INTO {ARTIFACTS_TABLE}
                    (horizon_h, model_name, artifact, rmse, mae, r2, updated_at)
                VALUES (:h, :name, :blob, :rmse, :mae, :r2, now())
                ON CONFLICT (horizon_h) DO UPDATE SET
                    model_name = EXCLUDED.model_name,
                    artifact   = EXCLUDED.artifact,
                    rmse = EXCLUDED.rmse, mae = EXCLUDED.mae, r2 = EXCLUDED.r2,
                    updated_at = now()
                """
            ),
            {
                "h": horizon_h,
                "name": model_name,
                "blob": blob,
                "rmse": metrics["rmse"],
                "mae": metrics["mae"],
                "r2": metrics["r2"],
            },
        )


def load_active_model(horizon_h: int, engine=None) -> tuple[object, str]:
    """Load the active model (and its name) for a horizon, straight from Postgres."""
    engine = engine or get_engine()
    with engine.begin() as conn:
        row = conn.execute(
            text(
                f"SELECT artifact, model_name FROM {ARTIFACTS_TABLE} WHERE horizon_h = :h"
            ),
            {"h": horizon_h},
        ).fetchone()
    if row is None:
        raise RuntimeError(
            f"No active model for +{horizon_h}h — run the training pipeline first."
        )
    raw = bytes(row[0])
    # Artifacts written before compression was introduced are plain pickles;
    # gzip always starts with the magic bytes 1f 8b.
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return pickle.loads(raw), row[1]


def get_best_models(engine=None) -> pd.DataFrame:
    """The current best model per horizon (most recent training run's winners).

    `DISTINCT ON (horizon_h) ... ORDER BY horizon_h, trained_at DESC` keeps, for
    each horizon, the winner from the latest run. This is how the inference
    pipeline discovers which model artifact to load.
    """
    engine = engine or get_engine()
    query = text(
        f"""
        SELECT DISTINCT ON (horizon_h)
               horizon_h, model_name, artifact_path, rmse, mae, r2, trained_at
        FROM {REGISTRY_TABLE}
        WHERE is_best = true
        ORDER BY horizon_h, trained_at DESC
        """
    )
    return pd.read_sql(query, engine)
